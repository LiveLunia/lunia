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
  const runtimeId = ref<string | null>(isMockMode ? 'rt-mock-1' : null)
  const actorName = ref<string | null>(isMockMode ? '小鸽子' : null)
  const uptimeSeconds = ref<number>(isMockMode ? 7380 : 0)
  const platforms = ref<BackendRuntimePlatform[]>(
    isMockMode ? [{ name: 'QQ · NapCat', connected: true }] : [],
  )
  const activeChatModel = ref<string | null>(isMockMode ? 'deepseek-chat' : null)
  const error = ref<string | null>(null)
  const controlBusy = ref(false)
  const requestError = ref<string | null>(null)
  /** Active user-initiated control action awaiting real terminal runtime state. */
  const pendingAction = ref<RuntimeControlCommand | null>(null)
  /** Monotonic counter incremented when a real start/restart settles cleanly into `running`. */
  const settledRunningSeq = ref(0)

  let sawRestartTransition = false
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

  const pendingActionMessage = computed<string | null>(() => {
    if (status.value === 'stopping') {
      return pendingAction.value === 'restart'
        ? '正在排空旧进程并准备重启角色，再次点击可强制终止。'
        : '正在优雅停止角色进程，再次点击可强制终止。'
    }
    if (status.value === 'starting') {
      return pendingAction.value === 'restart'
        ? '角色子进程正在重新启动，等待平台连接与初始化就绪…'
        : '角色子进程正在启动，等待平台连接与初始化就绪…'
    }
    if (pendingAction.value === 'restart') return '已受理重启请求，等待角色子进程切换…'
    if (pendingAction.value === 'abort') return '正在强制终止角色进程…'
    return null
  })

  function clearPendingAction() {
    pendingAction.value = null
    sawRestartTransition = false
  }

  /**
   * Applies authoritative backend status and emits terminal feedback ONLY when
   * real backend state settles (never treats HTTP 200 acceptance as started).
   * Returns true if a terminal outcome toast was emitted during this transition.
   */
  function applyBackendStatus(data: BackendRuntimeStatus): boolean {
    const prevStatus = status.value
    const prevUptime = uptimeSeconds.value

    status.value = data.status
    runtimeId.value = data.runtime_id ?? null
    actorName.value = data.actor?.name ?? null
    uptimeSeconds.value = data.uptime_seconds
    platforms.value = data.platforms
    activeChatModel.value = data.active_chat_model
    error.value = data.error
    requestError.value = null

    const action = pendingAction.value
    if (action === 'start') {
      if (data.status === 'running') {
        clearPendingAction()
        settledRunningSeq.value += 1
        toast.push({
          title: '角色已启动',
          detail: data.actor?.name ? `${data.actor.name} 已进入运行状态` : undefined,
          tone: 'success',
        })
        return true
      }
      if (data.status === 'failed') {
        clearPendingAction()
        toast.push({
          title: '角色启动失败',
          detail: data.error || '请查看运行日志排查配置或连接问题',
          tone: 'error',
        })
        return true
      }
      if (data.status === 'stopped') {
        clearPendingAction()
        toast.push({
          title: '角色未保持运行',
          detail: data.error || '进程已退出，请检查运行日志',
          tone: 'warning',
        })
        return true
      }
      return false
    }

    if (action === 'restart') {
      if (data.status === 'stopping' || data.status === 'starting') {
        sawRestartTransition = true
        return false
      }
      if (
        data.status === 'running' &&
        (sawRestartTransition || prevStatus !== 'running' || data.uptime_seconds < prevUptime)
      ) {
        clearPendingAction()
        settledRunningSeq.value += 1
        toast.push({
          title: '角色已重启',
          detail: '最新配置与提示词已加载生效',
          tone: 'success',
        })
        return true
      }
      if (data.status === 'failed') {
        clearPendingAction()
        toast.push({
          title: '角色重启失败',
          detail: data.error || '请查看运行日志排查错误',
          tone: 'error',
        })
        return true
      }
      if (data.status === 'stopped' && sawRestartTransition) {
        clearPendingAction()
        toast.push({
          title: '重启未完成，角色已停止',
          detail: data.error || '请查看运行日志确认退出原因',
          tone: 'warning',
        })
        return true
      }
      return false
    }

    if (action === 'stop') {
      if (data.status === 'stopped') {
        clearPendingAction()
        toast.push({ title: '角色已停止', tone: 'neutral' })
        return true
      }
      if (data.status === 'failed') {
        clearPendingAction()
        toast.push({
          title: '停止过程中角色异常退出',
          detail: data.error || undefined,
          tone: 'error',
        })
        return true
      }
      return false
    }

    if (action === 'abort') {
      if (data.status === 'stopped') {
        clearPendingAction()
        toast.push({ title: '已强制终止角色进程', tone: 'warning' })
        return true
      }
      if (data.status === 'failed') {
        clearPendingAction()
        toast.push({
          title: '强制终止后状态异常',
          detail: data.error || undefined,
          tone: 'error',
        })
        return true
      }
      return false
    }

    // No explicit pending action: still surface passive lifecycle transitions cleanly
    if (prevStatus === 'starting' && data.status === 'running') {
      settledRunningSeq.value += 1
      toast.push({ title: '角色已启动', tone: 'success' })
      return true
    }
    if (prevStatus === 'running' && data.status === 'failed') {
      toast.push({
        title: '角色运行异常退出',
        detail: data.error || '请查看运行日志排查原因',
        tone: 'error',
      })
      return true
    }
    return false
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
    const intervalMs = isTransitional.value || pendingAction.value !== null ? 800 : 5000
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
      runtimeId.value = null
      actorName.value = null
      uptimeSeconds.value = 0
      platforms.value = []
      activeChatModel.value = null
      error.value = null
      requestError.value = null
      clearPendingAction()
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
      pendingAction.value = 'stop'
      status.value = 'stopping'
      toast.push({ title: '正在优雅停止角色', detail: '等待当前回复排空，再次点击可强制终止', tone: 'neutral' })
      mockGracefulTimer = window.setTimeout(() => {
        status.value = 'stopped'
        uptimeSeconds.value = 0
        platforms.value = [{ name: 'QQ · NapCat', connected: false }]
        clearPendingAction()
        toast.push({ title: '角色已停止', tone: 'neutral' })
      }, 2200)
      return
    }
    if (command === 'abort') {
      status.value = 'stopped'
      uptimeSeconds.value = 0
      platforms.value = [{ name: 'QQ · NapCat', connected: false }]
      clearPendingAction()
      toast.push({ title: '已强制终止角色进程', tone: 'warning' })
      return
    }
    if (command === 'start' || command === 'restart') {
      pendingAction.value = command
      status.value = 'starting'
      error.value = null
      toast.push({
        title: command === 'restart' ? '正在重启角色…' : '正在启动角色…',
        detail: '等待角色子进程初始化就绪',
        tone: 'neutral',
      })
      await new Promise((r) => setTimeout(r, 420))
      status.value = 'running'
      uptimeSeconds.value = 1
      platforms.value = [{ name: 'QQ · NapCat', connected: true }]
      clearPendingAction()
      settledRunningSeq.value += 1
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
      pendingAction.value = effectiveCmd
      sawRestartTransition = false
      const next = await sendRuntimeControl(effectiveCmd)
      const terminalEmitted = applyBackendStatus(next)
      if (system.managementStatus !== 'connected') {
        await system.probe()
      }
      pollingActive = true
      scheduleNextPoll(pollGeneration)

      if (!terminalEmitted) {
        const processMap: Record<RuntimeControlCommand, { title: string; detail: string; tone: 'neutral' | 'warning' }> = {
          start: {
            title: '正在启动角色…',
            detail: '管理服务已受理，正在等待角色子进程就绪',
            tone: 'neutral',
          },
          stop: {
            title: '正在优雅停止角色',
            detail: '等待当前回复排空，再次点击可强制终止',
            tone: 'neutral',
          },
          abort: {
            title: '正在强制终止角色进程…',
            detail: '已发送强停信号，等待子进程退出',
            tone: 'warning',
          },
          restart: {
            title: '正在重启角色…',
            detail: '管理服务已受理，等待旧进程排空并重新就绪',
            tone: 'neutral',
          },
        }
        toast.push(processMap[effectiveCmd])
      }
    } catch (err) {
      clearPendingAction()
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
    clearPendingAction()
    status.value = 'failed'
    error.value = 'NapCat WebSocket 连接断开（本地模拟异常）'
    platforms.value = [{ name: 'QQ · NapCat', connected: false }]
    toast.push({ title: '已模拟角色异常退出', tone: 'error' })
  }

  function reset() {
    stopPolling()
    clearPendingAction()
    if (isMockMode) return
    status.value = 'unavailable'
    runtimeId.value = null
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
    runtimeId,
    actorName,
    uptimeSeconds,
    platforms,
    activeChatModel,
    error,
    controlBusy,
    requestError,
    pendingAction,
    pendingActionMessage,
    settledRunningSeq,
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
