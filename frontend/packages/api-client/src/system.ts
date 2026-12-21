import { requestJson } from './http'

/** Exact schema from GET /api/v1/system/health (M0). */
export interface SystemHealth {
  status: 'ok'
}

/** Exact schema from GET /api/v1/system/capabilities (M0–M3). */
export interface BackendCapabilities {
  auth: boolean
  runtime_status: boolean
  runtime_control: boolean
  config_read: boolean
  config_write: boolean
  provider_test: boolean
  prompts: boolean
  secrets: boolean
  studio: boolean
  injection_edit: boolean
  logs: boolean
  turn_trace: boolean
  plugins: boolean
  workflow_execution: boolean
  lab: boolean
  benchmark: boolean
}

export function createEmptyCapabilities(): BackendCapabilities {
  return {
    auth: false,
    runtime_status: false,
    runtime_control: false,
    config_read: false,
    config_write: false,
    provider_test: false,
    prompts: false,
    secrets: false,
    studio: false,
    injection_edit: false,
    logs: false,
    turn_trace: false,
    plugins: false,
    workflow_execution: false,
    lab: false,
    benchmark: false,
  }
}

export function fetchSystemHealth(): Promise<SystemHealth> {
  return requestJson<SystemHealth>('/system/health', {
    method: 'GET',
    skipUnauthorizedHandler: true,
  })
}

export function fetchSystemCapabilities(): Promise<BackendCapabilities> {
  return requestJson<BackendCapabilities>('/system/capabilities', {
    method: 'GET',
    skipUnauthorizedHandler: true,
  })
}
