import {
  ApiError,
  changeAdminPassword,
  fetchAuthSession,
  loginWithPassword,
  logoutSession,
} from '@lunia/api-client'
import { isMockMode } from '@/config/runtimeMode'
import { MOCK_AUTH_DEFAULTS } from '@/mocks/authData'
import type { AuthApi } from '@/services/api'
import type {
  AuthSession,
  ChangePasswordPayload,
  ChangePasswordResult,
  LoginPayload,
  LoginResult,
} from '@/types/auth'

/** Real M1 Backend Auth Service: single admin password + server Session + HttpOnly Cookie. */
export class RealAuthService implements AuthApi {
  async restoreSession(): Promise<AuthSession> {
    const res = await fetchAuthSession()
    return { authenticated: Boolean(res.authenticated) }
  }

  async login(payload: LoginPayload): Promise<LoginResult> {
    const password = payload.password ?? ''
    if (!password) {
      return { ok: false, field: 'password', message: '请输入管理密码' }
    }

    try {
      const session = await loginWithPassword({
        password,
        remember: Boolean(payload.remember),
      })
      return {
        ok: Boolean(session.authenticated),
        session: { authenticated: Boolean(session.authenticated) },
      }
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 401 || err.code === 'invalid_password') {
          return { ok: false, code: err.code, field: 'password', message: err.message || '管理密码错误' }
        }
        if (err.status === 429 || err.code === 'rate_limited') {
          return {
            ok: false,
            code: err.code,
            field: 'form',
            message: err.message || '尝试次数过多，请稍后重试',
          }
        }
        if (err.status === 403 || err.code === 'forbidden') {
          return {
            ok: false,
            code: err.code,
            field: 'form',
            message: err.message || '当前访问来源不受信任，请使用本地管理地址访问',
          }
        }
        return { ok: false, code: err.code, field: 'form', message: err.message }
      }
      return { ok: false, field: 'form', message: '无法连接管理服务，请确认后端已启动' }
    }
  }

  async logout(): Promise<void> {
    await logoutSession()
  }

  async changePassword(payload: ChangePasswordPayload): Promise<ChangePasswordResult> {
    if (!payload.currentPassword) {
      return { ok: false, field: 'currentPassword', message: '请输入当前管理密码' }
    }
    if (!payload.newPassword) {
      return { ok: false, field: 'newPassword', message: '请输入新管理密码' }
    }
    if (payload.newPassword.length < 8) {
      return { ok: false, field: 'newPassword', message: '新密码长度至少为 8 位' }
    }

    try {
      await changeAdminPassword({
        current_password: payload.currentPassword,
        new_password: payload.newPassword,
      })
      return { ok: true }
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.code === 'invalid_password') {
          return {
            ok: false,
            code: err.code,
            field: 'currentPassword',
            message: err.message || '当前管理密码错误',
          }
        }
        if (err.status === 401 || err.code === 'unauthorized') {
          return {
            ok: false,
            code: 'unauthorized',
            field: 'form',
            message: err.message || '登录状态已失效，请重新登录',
          }
        }
        if (err.status === 429 || err.code === 'rate_limited') {
          return {
            ok: false,
            code: err.code,
            field: 'form',
            message: err.message || '请求过于频繁，请稍后重试',
          }
        }
        return { ok: false, code: err.code, field: 'form', message: err.message }
      }
      return { ok: false, field: 'form', message: '无法连接管理服务，请确认后端已启动' }
    }
  }
}

/** Dev-only offline mock auth (NEVER used in official mode; stores nothing sensitive in storage). */
export class MockAuthService implements AuthApi {
  private activePassword: string = MOCK_AUTH_DEFAULTS.validPassword
  private authenticated = true

  private delay(ms: number) {
    return new Promise((resolve) => setTimeout(resolve, ms))
  }

  async restoreSession(): Promise<AuthSession> {
    return { authenticated: this.authenticated }
  }

  async login(payload: LoginPayload): Promise<LoginResult> {
    await this.delay(180)
    const password = payload.password ?? ''
    if (!password) {
      return { ok: false, field: 'password', message: '请输入管理密码' }
    }
    if (password !== this.activePassword) {
      return { ok: false, code: 'invalid_password', field: 'password', message: '管理密码错误' }
    }
    this.authenticated = true
    return { ok: true, session: { authenticated: true } }
  }

  async logout(): Promise<void> {
    await this.delay(80)
    this.authenticated = false
  }

  async changePassword(payload: ChangePasswordPayload): Promise<ChangePasswordResult> {
    await this.delay(160)
    if (!payload.currentPassword) {
      return { ok: false, field: 'currentPassword', message: '请输入当前管理密码' }
    }
    if (!payload.newPassword || payload.newPassword.length < 8) {
      return { ok: false, field: 'newPassword', message: '新密码长度至少为 8 位' }
    }
    if (payload.currentPassword !== this.activePassword) {
      return { ok: false, code: 'invalid_password', field: 'currentPassword', message: '当前管理密码错误' }
    }
    this.activePassword = payload.newPassword
    this.authenticated = false
    return { ok: true }
  }
}

export const authService: AuthApi = isMockMode ? new MockAuthService() : new RealAuthService()
