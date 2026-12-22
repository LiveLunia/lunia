import { requestJson } from './http'

/** Backend M2 runtime status payload aligned with docs/integration/backend-capabilities.md draft. */
export type BackendRuntimeStatusKind = 'stopped' | 'starting' | 'running' | 'stopping' | 'failed'

export interface BackendRuntimePlatform {
  name: string
  connected: boolean
}

export interface BackendRuntimeStatus {
  status: BackendRuntimeStatusKind
  runtime_id?: string | null
  actor: { name: string } | null
  uptime_seconds: number
  platforms: BackendRuntimePlatform[]
  active_chat_model: string | null
  error: string | null
}

export type RuntimeControlCommand = 'start' | 'stop' | 'abort' | 'restart'

export function fetchRuntimeStatus(): Promise<BackendRuntimeStatus> {
  return requestJson<BackendRuntimeStatus>('/runtime/status', { method: 'GET' })
}

export function sendRuntimeControl(command: RuntimeControlCommand): Promise<BackendRuntimeStatus> {
  return requestJson<BackendRuntimeStatus>(`/runtime/${command}`, {
    method: 'POST',
    body: {},
  })
}
