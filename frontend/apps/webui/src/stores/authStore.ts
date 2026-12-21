import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { ApiError, setUnauthorizedHandler } from '@lunia/api-client'
import { isMockMode } from '@/config/runtimeMode'
import { authService } from '@/services/authService'
import { useToastStore } from '@/stores/toastStore'
import type {
  AuthSession,
  ChangePasswordPayload,
  ChangePasswordResult,
  LoginPayload,
  LoginResult,
} from '@/types/auth'

export type SessionVerifyOutcome = 'authenticated' | 'unauthenticated' | 'unreachable'

export const useAuthStore = defineStore('lunia-auth', () => {
  const toast = useToastStore()
  const session = ref<AuthSession>({ authenticated: isMockMode })
  const checked = ref(isMockMode)
  const submitting = ref(false)
  const changingPassword = ref(false)
  const sessionError = ref<string | null>(null)

  const isAuthenticated = computed(() => session.value.authenticated)

  let expireRedirectCallback: (() => void) | null = null

  function bindUnauthorizedRedirect(fn: () => void) {
    expireRedirectCallback = fn
    setUnauthorizedHandler(() => {
      handleSessionExpired()
    })
  }

  function handleSessionExpired(forceNotify = false) {
    const wasLoggedIn = session.value.authenticated
    session.value = { authenticated: false }
    checked.value = true
    if (wasLoggedIn || forceNotify) {
      toast.push({ title: '登录状态已失效', detail: '请重新输入管理密码', tone: 'warning' })
    }
    expireRedirectCallback?.()
  }

  async function verifySession(): Promise<SessionVerifyOutcome> {
    sessionError.value = null
    try {
      const res = await authService.restoreSession()
      checked.value = true
      if (res.authenticated) {
        session.value = { authenticated: true }
        return 'authenticated'
      }
      session.value = { authenticated: false }
      return 'unauthenticated'
    } catch (err) {
      checked.value = true
      if (err instanceof ApiError && err.status === 401) {
        session.value = { authenticated: false }
        return 'unauthenticated'
      }
      sessionError.value = err instanceof Error ? err.message : '无法校验登录状态'
      // Keep existing authenticated state on transient network failure so unsaved drafts stay intact
      return 'unreachable'
    }
  }

  async function restoreSession(force = false): Promise<boolean> {
    if (checked.value && !force) return session.value.authenticated
    const outcome = await verifySession()
    return outcome === 'authenticated'
  }

  async function login(payload: LoginPayload): Promise<LoginResult> {
    submitting.value = true
    sessionError.value = null
    try {
      const res = await authService.login(payload)
      if (res.ok && res.session?.authenticated) {
        session.value = { authenticated: true }
        checked.value = true
        toast.push({ title: '已登录', tone: 'success' })
      }
      return res
    } finally {
      submitting.value = false
    }
  }

  async function logout(showToast = true) {
    try {
      await authService.logout()
    } catch {
      // Clear local session state even if session was already revoked on server
    } finally {
      session.value = { authenticated: false }
      checked.value = true
      if (showToast) {
        toast.push({ title: '已退出登录', tone: 'neutral' })
      }
    }
  }

  async function changePassword(payload: ChangePasswordPayload): Promise<ChangePasswordResult> {
    changingPassword.value = true
    try {
      const res = await authService.changePassword(payload)
      if (res.ok) {
        session.value = { authenticated: false }
        checked.value = true
        toast.push({
          title: '管理密码已更新',
          detail: '所有已登录会话已撤销，请使用新密码重新登录',
          tone: 'success',
        })
      } else if (res.code === 'unauthorized') {
        handleSessionExpired()
      }
      return res
    } finally {
      changingPassword.value = false
    }
  }

  return {
    session,
    checked,
    submitting,
    changingPassword,
    sessionError,
    isAuthenticated,
    bindUnauthorizedRedirect,
    handleSessionExpired,
    verifySession,
    restoreSession,
    login,
    logout,
    changePassword,
  }
})
