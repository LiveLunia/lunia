import { requestJson } from './http'

/** Exact schema from GET /api/v1/auth/session & POST /api/v1/auth/login (M1). */
export interface AuthSessionResponse {
  authenticated: boolean
}

export interface PasswordLoginRequest {
  password: string
  remember?: boolean
}

export interface ChangePasswordRequest {
  current_password: string
  new_password: string
}

export function fetchAuthSession(): Promise<AuthSessionResponse> {
  return requestJson<AuthSessionResponse>('/auth/session', {
    method: 'GET',
    skipUnauthorizedHandler: true,
  })
}

export function loginWithPassword(payload: PasswordLoginRequest): Promise<AuthSessionResponse> {
  return requestJson<AuthSessionResponse>('/auth/login', {
    method: 'POST',
    body: {
      password: payload.password,
      remember: Boolean(payload.remember),
    },
    skipUnauthorizedHandler: true,
  })
}

export function logoutSession(): Promise<void> {
  return requestJson<void>('/auth/logout', {
    method: 'POST',
    body: {},
    skipUnauthorizedHandler: true,
  })
}

export function changeAdminPassword(payload: ChangePasswordRequest): Promise<void> {
  return requestJson<void>('/auth/password', {
    method: 'POST',
    body: {
      current_password: payload.current_password,
      new_password: payload.new_password,
    },
    skipUnauthorizedHandler: true,
  })
}
