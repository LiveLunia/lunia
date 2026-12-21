import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  ApiError,
  createEmptyCapabilities,
  fetchSystemCapabilities,
  fetchSystemHealth,
  type BackendCapabilities,
} from '@lunia/api-client'
import { isMockMode } from '@/config/runtimeMode'
import { formatShortClock } from '@/lib/utils'

export type ManagementStatus = 'checking' | 'connected' | 'unreachable'

function createMockCapabilities(): BackendCapabilities {
  return {
    auth: true,
    runtime_status: true,
    runtime_control: true,
    config_read: true,
    config_write: true,
    provider_test: true,
    prompts: true,
    secrets: true,
    studio: true,
    injection_edit: true,
    logs: true,
    turn_trace: true,
    plugins: true,
    workflow_execution: true,
    lab: true,
    benchmark: true,
  }
}

const RECOVERY_DELAYS_MS = [2000, 4000, 8000, 15000, 30000] as const

export const useSystemStore = defineStore('lunia-system', () => {
  const initialized = ref(false)
  const hasEverConnected = ref(isMockMode)
  const checking = ref(false)
  const managementStatus = ref<ManagementStatus>('checking')
  const managementError = ref<string | null>(null)
  const capabilities = ref<BackendCapabilities>(
    isMockMode ? createMockCapabilities() : createEmptyCapabilities(),
  )
  const lastCheckedAt = ref<string | null>(null)

  let inFlight: Promise<boolean> | null = null
  let recoveryTimer: number | null = null
  let recoveryAttempt = 0
  let recoveryHandler: (() => void | Promise<void>) | null = null

  const isConnected = computed(() => managementStatus.value === 'connected')

  function setRecoveryHandler(fn: (() => void | Promise<void>) | null) {
    recoveryHandler = fn
  }

  function stopRecovery() {
    if (recoveryTimer !== null) {
      window.clearTimeout(recoveryTimer)
      recoveryTimer = null
    }
  }

  function resetRecoveryBackoff() {
    recoveryAttempt = 0
  }

  function scheduleRecovery() {
    if (isMockMode || managementStatus.value === 'connected' || recoveryTimer !== null) return
    const delay = RECOVERY_DELAYS_MS[Math.min(recoveryAttempt, RECOVERY_DELAYS_MS.length - 1)]
    recoveryAttempt += 1
    recoveryTimer = window.setTimeout(() => {
      recoveryTimer = null
      if (managementStatus.value === 'connected') return
      if (recoveryHandler) {
        void recoveryHandler()
      } else {
        void probe()
      }
    }, delay)
  }

  function markUnreachable(message?: string) {
    if (isMockMode) return
    managementStatus.value = 'unreachable'
    managementError.value = message || '无法连接管理服务，请确认后端已启动'
    initialized.value = true
    if (!hasEverConnected.value) {
      capabilities.value = createEmptyCapabilities()
    }
    scheduleRecovery()
  }

  async function probe(): Promise<boolean> {
    if (isMockMode) {
      managementStatus.value = 'connected'
      managementError.value = null
      capabilities.value = createMockCapabilities()
      lastCheckedAt.value = formatShortClock().slice(0, 5)
      initialized.value = true
      hasEverConnected.value = true
      return true
    }

    if (inFlight) return inFlight

    stopRecovery()
    checking.value = true
    if (!initialized.value) managementStatus.value = 'checking'

    inFlight = (async () => {
      try {
        const [health, caps] = await Promise.all([
          fetchSystemHealth(),
          fetchSystemCapabilities(),
        ])
        if (health?.status !== 'ok') {
          throw new ApiError(502, '管理服务健康检查返回异常状态', { code: 'invalid_health' })
        }
        capabilities.value = caps
        managementStatus.value = 'connected'
        managementError.value = null
        lastCheckedAt.value = formatShortClock().slice(0, 5)
        initialized.value = true
        hasEverConnected.value = true
        recoveryAttempt = 0
        stopRecovery()
        return true
      } catch (err) {
        managementStatus.value = 'unreachable'
        if (!hasEverConnected.value) {
          capabilities.value = createEmptyCapabilities()
        }
        managementError.value =
          err instanceof Error ? err.message : '无法连接管理服务，请确认后端已启动'
        initialized.value = true
        scheduleRecovery()
        return false
      } finally {
        checking.value = false
        inFlight = null
      }
    })()

    return inFlight
  }

  async function triggerRecovery(resetBackoff = false): Promise<boolean> {
    if (isMockMode) return probe()
    if (resetBackoff) resetRecoveryBackoff()
    stopRecovery()
    if (recoveryHandler) {
      await recoveryHandler()
      return managementStatus.value === 'connected'
    }
    return probe()
  }

  async function init(): Promise<boolean> {
    if (initialized.value && managementStatus.value === 'connected') return true
    return probe()
  }

  return {
    initialized,
    hasEverConnected,
    checking,
    managementStatus,
    managementError,
    capabilities,
    lastCheckedAt,
    isConnected,
    init,
    probe,
    markUnreachable,
    stopRecovery,
    resetRecoveryBackoff,
    setRecoveryHandler,
    triggerRecovery,
  }
})
