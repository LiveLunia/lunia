import { requestJson } from './http'

/** Exact backend M4 schemas from src/lunia/observations.py. */
export interface BackendLogItem {
  id: number
  timestamp: string
  level: string
  channel: string
  logger: string
  message: string
  turn_id: string | null
}

export type BackendLogFrame =
  | { type: 'history'; items: BackendLogItem[] }
  | { type: 'log'; data: BackendLogItem }

export interface BackendTokenUsage {
  input_tokens: number
  output_tokens: number
  total_tokens: number
}

export interface BackendRequestSummary {
  turn_id: string
  request_id: string
  conversation: string | null
  started_at: string
  model: string
  provider: string
  status: string
  duration_ms: number
  usage: BackendTokenUsage | null
  finish_reason: string | null
  error: string | null
}

export interface BackendRequestDetail extends BackendRequestSummary {
  context: string | null
  output: string | null
  truncated: boolean
}

export function fetchBackendTurns(): Promise<BackendRequestSummary[]> {
  return requestJson<BackendRequestSummary[]>('/turns', {
    method: 'GET',
  })
}

export function fetchBackendTurnDetail(turnId: string): Promise<BackendRequestDetail[]> {
  return requestJson<BackendRequestDetail[]>(`/turns/${encodeURIComponent(turnId)}`, {
    method: 'GET',
  })
}

export function resolveLogsWebSocketUrl(): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${protocol}//${window.location.host}/api/v1/ws/logs`
}
