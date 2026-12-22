import { requestJson } from './http'

/** Exact backend M4 / v0.2.1 schemas from src/lunia/observations.py. */
export interface BackendLogItem {
  id: number
  timestamp: string
  level: string
  channel: string
  logger: string
  message: string
  turn_id: string | null
  runtime_id?: string | null
}

export type BackendLogFrame =
  | {
      type: 'history'
      items: BackendLogItem[]
      stream_id?: string | null
      gap?: boolean
      cursor?: number
    }
  | { type: 'log'; data: BackendLogItem }

export interface BackendTokenUsage {
  input_tokens: number
  output_tokens: number
  total_tokens: number
}

export type BackendUsageSource = 'reported' | 'estimated' | 'unknown'
export type BackendTurnUsageKind = 'reported' | 'subtotal' | 'estimated' | 'unknown'

export interface BackendTurnUsage {
  kind: BackendTurnUsageKind
  reported_tokens: number | null
  estimated_total_tokens: number | null
  complete: boolean
  records_complete: boolean
}

export interface BackendRequestSummary {
  turn_id: string
  request_id: string
  runtime_id?: string | null
  step?: number
  conversation: string | null
  started_at: string
  model: string
  provider: string
  status: string
  duration_ms: number
  usage: BackendTokenUsage | null
  estimate?: BackendTokenUsage | null
  usage_source?: BackendUsageSource
  usage_complete?: boolean
  turn_usage?: BackendTurnUsage | null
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

export function fetchBackendTurnDetail(
  turnId: string,
  runtimeId?: string | null,
): Promise<BackendRequestDetail[]> {
  const qs = runtimeId ? `?runtime_id=${encodeURIComponent(runtimeId)}` : ''
  return requestJson<BackendRequestDetail[]>(`/turns/${encodeURIComponent(turnId)}${qs}`, {
    method: 'GET',
  })
}

export function resolveLogsWebSocketUrl(opts?: {
  after?: number | null
  streamId?: string | null
}): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const params = new URLSearchParams()
  if (typeof opts?.after === 'number' && opts.after > 0) {
    params.set('after', String(Math.trunc(opts.after)))
  }
  if (opts?.streamId) {
    params.set('stream_id', opts.streamId)
  }
  const query = params.toString()
  return `${protocol}//${window.location.host}/api/v1/ws/logs${query ? `?${query}` : ''}`
}
