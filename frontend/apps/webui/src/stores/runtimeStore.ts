import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  ApiError,
  fetchRuntimeStatus,
  sendRuntimeControl,
  type BackendRuntimePlatform,
  type BackendRuntimeStatus,
  type BackendRuntimeStatusKind,
  type RuntimeControlCommand,
} from '@lunia/api-client'
import { isMockMode } from '@/config/runtimeMode'
import { useSystemStore } from '@/stores/systemStore'
import { useToastStore } from '@/stores/toastStore'

export type EffectiveRuntimeStatus = BackendRuntimeStatusKind | 'unavailable'

export const useRuntimeStore = defineStore('lunia-runtime', () => {
  const system = useSystemStore()
  const toast = useToastStore()

  const status = ref<EffectiveRuntimeStatus>(isMockMode ? 'running' : 'unavailable')
  const actorName = ref<string | null>(isMockMode ? '小鸽子' : null)
  const uptimeSeconds = ref<number>(isMockMode ? 7380 : 0)
  const platforms = ref<BackendRuntimePlatform[]>(
    isMockMode ? [{ name: 'QQ · NapCat', connected: true }] : [],
  )
  const activeChatModel = ref<string | null>(isMockMode ? 'deepseek-chat' : null)
  const error = ref<string | null>(null)
  const controlBusy = ref(false)
  const requestError = ref<string | null>(null)

  let pollTimer: number | null = null
  let mockTimer: number | null = null
  let mockGracefulTimer: number | null = null
  let pollingActive = false
  let pollGeneration = 0
  let inFlightRefresh: Promise<void> | null = null

  const canReadStatus = computed(() => isMockMode || system.capabilities.runtime_status)
  const canControl = computed(() => isMockMode || system.capabilities.runtime_control)
  const isStopping = computed(() => status.value === 'stopping')
  const isStarting = computed(() => status.value === 'starting')
  const isTransitional = computed(() => status.value === 'starting' || status.value === 'stopping')

  function applyBackendStatus(data: BackendRuntimeStatus) {
    status.value = data.status
    actorName.value = data.actor?.name ?? null
    uptimeSeconds.value = data.uptime_seconds
    platforms.value = data.platforms
    activeChatModel.value = data.active_chat_model
    error.value = data.error
    requestError.value = null
  }

  function stopPolling() {
    pollingActive = false
    pollGeneration += 1
    if (pollTimer !== null) {
      window.clearTimeout(pollTimer)
      pollTimer = null
    }
    if (mockTimer !== null) {
      window.clearInterval(mockTimer)
      mockTimer = null
    }
    if (mockGracefulTimer !== null) {
      window.clearTimeout(mockGracefulTimer)
      mockGracefulTimer = null
    }
  }

  function scheduleNextPoll(gen: number) {
    if (!pollingActive || gen !== pollGeneration) return

    if (isMockMode) {
      if (mockTimer === null) {
        mockTimer = window.setInterval(() => {
          if (status.value === 'running') uptimeSeconds.value += 1
        }, 1000)
      }
      return
    }

    if (!system.capabilities.runtime_status || system.managementStatus === 'unreachable') {
      if (pollTimer !== null) {
        window.clearTimeout(pollTimer)
        pollTimer = null
      }
      return
    }

    if (pollTimer !== null) {
      window.clearTimeout(pollTimer)
      pollTimer = null
    }
    const intervalMs = isTransitional.value ? 800 : 5000
    pollTimer = window.setTimeout(() => {
      pollTimer = null
      if (!pollingActive || gen !== pollGeneration) return
      void refresh()
    }, intervalMs)
  }

  async function refresh(): Promise<void> {
    if (isMockMode) {
      pollingActive = true
      scheduleNextPoll(pollGeneration)
      return
    }

    if (!system.capabilities.runtime_status) {
      status.value = 'unavailable'
      actorName.value = null
      uptimeSeconds.value = 0
      platforms.value = []
      activeChatModel.value = null
      error.value = null
      requestError.value = null
      stopPolling()
      return
    }

    if (inFlightRefresh) return inFlightRefresh

    pollingActive = true
    const gen = pollGeneration
    if (pollTimer !== null) {
      window.clearTimeout(pollTimer)
      pollTimer = null
    }

    inFlightRefresh = (async () => {
      try {
        const data = await fetchRuntimeStatus()
        if (gen !== pollGeneration) return
        applyBackendStatus(data)
        if (system.managementStatus !== 'connected') {
          await system.probe()
          if (gen !== pollGeneration) return
        }
        scheduleNextPoll(gen)
      } catch (err) {
        if (gen !== pollGeneration) return
        if (err instanceof ApiError && err.status === 0) {
          requestError.value = err.message
          // Pause steady runtime polling and hand off to bounded management recovery backoff
          stopPolling()
          system.markUnreachable(err.message)
          return
        }
        if (err instanceof ApiError && err.status === 401) {
          requestError.value = err.message
          stopPolling()
          return
        }
        requestError.value = err instanceof Error ? err.message : '读取角色状态失败'
        scheduleNextPoll(gen)
      } finally {
        inFlightRefresh = null
      }
    })()

    return inFlightRefresh
  }

  async function runMockControl(command: RuntimeControlCommand) {
    if (mockGracefulTimer !== null) {
      window.clearTimeout(mockGracefulTimer)
      mockGracefulTimer = null
    }
    if (command === 'stop') {
      status.value = 'stopping'
      toast.push({ title: '正在优雅停止角色', detail: '再次点击可强制终止进程', tone: 'neutral' })
      mockGracefulTimer = window.setTimeout(() => {
        status.value = 'stopped'
        uptimeSeconds.value = 0
        platforms.value = [{ name: 'QQ · NapCat', connected: false }]
        toast.push({ title: '角色已停止', tone: 'neutral' })
      }, 2200)
      return
    }
    if (command === 'abort') {
      status.value = 'stopped'
      uptimeSeconds.value = 0
      platforms.value = [{ name: 'QQ · NapCat', connected: false }]
      toast.push({ title: '已强制终止角色进程', tone: 'warning' })
      return
    }
    if (command === 'start' || command === 'restart') {
      status.value = 'starting'
      error.value = null
      await new Promise((r) => setTimeout(r, 420))
      status.value = 'running'
      uptimeSeconds.value = 1
      platforms.value = [{ name: 'QQ · NapCat', connected: true }]
      toast.push({ title: command === 'restart' ? '角色已重启' : '角色已启动', tone: 'success' })
    }
  }

  async function control(command: RuntimeControlCommand): Promise<void> {
    if (controlBusy.value && command !== 'abort') return
    if (!canControl.value) {
      toast.push({ title: '运行控制接口暂未开放', detail: '等待后端 M2 运行控制能力上线', tone: 'warning' })
      return
    }

    // Second stop while already stopping triggers forced termination (abort)
    const effectiveCmd: RuntimeControlCommand =
      command === 'stop' && status.value === 'stopping' ? 'abort' : command

    controlBusy.value = true
    requestError.value = null
    try {
      if (isMockMode) {
        await runMockControl(effectiveCmd)
        return
      }
      const next = await sendRuntimeControl(effectiveCmd)
      applyBackendStatus(next)
      if (system.managementStatus !== 'connected') {
        await system.probe()
      }
      pollingActive = true
      scheduleNextPoll(pollGeneration)
      const labelMap: Record<RuntimeControlCommand, string> = {
        start: '已发送启动指令',
        stop: '正在优雅停止角色（再次点击可强制终止）',
        abort: '已发送强制终止指令',
        restart: '已发送重启指令',
      }
      toast.push({
        title: labelMap[effectiveCmd],
        tone: effectiveCmd === 'abort' ? 'warning' : 'neutral',
      })
    } catch (err) {
      const msg = err instanceof Error ? err.message : '操作执行失败'
      requestError.value = msg
      if (err instanceof ApiError && err.status === 0) {
        stopPolling()
        system.markUnreachable(msg)
      }
      toast.push({ title: '角色控制失败', detail: msg, tone: 'error' })
    } finally {
      controlBusy.value = false
    }
  }

  function simulateFault() {
    if (!isMockMode) return
    status.value = 'failed'
    error.value = 'NapCat WebSocket 连接断开（本地模拟异常）'
    platforms.value = [{ name: 'QQ · NapCat', connected: false }]
    toast.push({ title: '已模拟角色异常退出', tone: 'error' })
  }

  function reset() {
    stopPolling()
    if (isMockMode) return
    status.value = 'unavailable'
    actorName.value = null
    uptimeSeconds.value = 0
    platforms.value = []
    activeChatModel.value = null
    error.value = null
    requestError.value = null
    controlBusy.value = false
  }

  return {
    status,
    actorName,
    uptimeSeconds,
    platforms,
    activeChatModel,
    error,
    controlBusy,
    requestError,
    canReadStatus,
    canControl,
    isStopping,
    isStarting,
    isTransitional,
    refresh,
    control,
    simulateFault,
    stopPolling,
    reset,
  }
})
