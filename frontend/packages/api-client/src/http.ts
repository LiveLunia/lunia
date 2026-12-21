/** Reserved same-origin paths for FastAPI integration. */
export const API_BASE_PATH = '/api/v1'
export const WS_BASE_PATH = '/api/v1/ws'
export const STUDIO_BASE_PATH = '/studio/'

export interface ApiErrorPayload {
  code?: string
  message?: string
  details?: unknown
  retryable?: boolean
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details?: unknown
  readonly retryable: boolean

  constructor(status: number, message: string, opts?: { code?: string; details?: unknown; retryable?: boolean }) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = opts?.code ?? `HTTP_${status}`
    this.details = opts?.details
    this.retryable = opts?.retryable ?? (status === 0 || status >= 500)
  }
}

type UnauthorizedHandler = (error: ApiError) => void
let unauthorizedHandler: UnauthorizedHandler | null = null

/** Register a global 401 handler (e.g. clear auth state and navigate to /login). */
export function setUnauthorizedHandler(fn: UnauthorizedHandler | null): void {
  unauthorizedHandler = fn
}

export function buildApiUrl(path: string, basePath = API_BASE_PATH): string {
  const normalizedBase = basePath.replace(/\/+$/, '')
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  return `${normalizedBase}${normalizedPath}`
}

export function buildWsUrl(path = '', basePath = WS_BASE_PATH, locationLike?: Pick<Location, 'protocol' | 'host'>): string {
  const loc = locationLike ?? (typeof window !== 'undefined' ? window.location : { protocol: 'http:', host: '127.0.0.1' })
  const wsProto = loc.protocol === 'https:' ? 'wss:' : 'ws:'
  const normalizedBase = basePath.replace(/\/+$/, '')
  const suffix = path ? (path.startsWith('/') ? path : `/${path}`) : ''
  return `${wsProto}//${loc.host}${normalizedBase}${suffix}`
}

export interface RequestJsonOptions extends Omit<RequestInit, 'body'> {
  basePath?: string
  body?: unknown
  /** Suppress global 401 session-expiry handler (e.g. during login or explicit password verification). */
  skipUnauthorizedHandler?: boolean
}

/** Same-origin JSON client backed by FastAPI HttpOnly Cookie sessions. */
export async function requestJson<T>(path: string, options: RequestJsonOptions = {}): Promise<T> {
  const { basePath = API_BASE_PATH, body, headers, skipUnauthorizedHandler = false, ...rest } = options
  let response: Response
  try {
    response = await fetch(buildApiUrl(path, basePath), {
      credentials: 'same-origin',
      ...rest,
      headers: {
        Accept: 'application/json',
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...headers,
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(0, '无法连接管理服务，请确认后端已启动', {
      code: 'network_error',
      retryable: true,
    })
  }

  if (!response.ok) {
    let payload: ApiErrorPayload | undefined
    try {
      payload = (await response.json()) as ApiErrorPayload
    } catch {
      payload = undefined
    }
    const err = new ApiError(response.status, payload?.message ?? `请求失败 (${response.status})`, {
      code: payload?.code,
      details: payload?.details,
      retryable: payload?.retryable,
    })
    if (response.status === 401 && !skipUnauthorizedHandler) {
      unauthorizedHandler?.(err)
    }
    throw err
  }

  if (response.status === 204) {
    return undefined as T
  }

  return (await response.json()) as T
}
