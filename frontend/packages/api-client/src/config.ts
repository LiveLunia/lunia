import { requestJson } from './http'

/** Exact backend M3 OpenAPI schemas (strict=True, extra="forbid"). */
export interface BackendProvider {
  base_url: string
  enabled: boolean
}

export interface BackendGeneration {
  temperature: number | null
  max_tokens: number | null
  reasoning_effort: string | null
}

export interface BackendModel {
  provider: string
  model_id: string
  context_window?: number | null
  generation: BackendGeneration | null
}

export interface BackendLLM {
  providers: Record<string, BackendProvider>
  models: Record<string, BackendModel>
}

export interface BackendNapCatEventFilter {
  groups: string[] | null
  private: string[] | null
}

export interface BackendNapCat {
  adapter_id: string
  url: string
  account_id?: string | null
  event_filter?: BackendNapCatEventFilter | null
}

export interface BackendResponsePolicy {
  private_allowlist: string[]
  group_trigger: string
}

export type BackendActorPolicyMode = 'blocked' | 'listen' | 'interact'

export interface BackendActorPolicy {
  groups: Record<string, BackendActorPolicyMode>
  private: Record<string, BackendActorPolicyMode>
  ignore_prefixes: string[]
  ignore_patterns: string[]
}

export interface BackendActorContext {
  token_budget: number
  trim_turns: number
  time_gap_minutes: number
  timezone: string
}

export interface BackendActor {
  id: string
  name: string
  chat_model: string
  response: BackendResponsePolicy
  policy?: BackendActorPolicy
  context?: BackendActorContext
}

export interface BackendApplication {
  display_timezone: string
}

export interface BackendHarness {
  max_turns: number
}

export interface BackendEditableConfig {
  napcat: BackendNapCat
  llm: BackendLLM
  actor: BackendActor
  application?: BackendApplication
  harness?: BackendHarness
}

export type BackendSecretSource = 'local' | 'environment' | 'none'

export interface BackendSecretState {
  configured: boolean
  source: BackendSecretSource
  preview: string | null
}

export interface BackendConfigSnapshot {
  revision: string
  config: BackendEditableConfig
  secrets: Record<string, BackendSecretState>
  restart_required: boolean
  actor_id_locked?: boolean
  legacy_filter?: boolean
}

export type BackendPromptName = 'system' | 'personality' | 'perception' | 'xmlite'
export type BackendPromptSource = 'inline' | 'file' | 'inactive'

export interface BackendPromptItem {
  content: string
  source: BackendPromptSource
  /** Optional forward-compatible official template field when provided by backend. */
  default_content?: string | null
}

export interface BackendPromptsResponse {
  revision: string
  prompts: Record<BackendPromptName, BackendPromptItem>
  restart_required: boolean
}

export function fetchBackendConfig(): Promise<BackendConfigSnapshot> {
  return requestJson<BackendConfigSnapshot>('/config', {
    method: 'GET',
  })
}

export function validateBackendConfig(
  revision: string,
  config: BackendEditableConfig,
): Promise<void> {
  return requestJson<void>('/config/validate', {
    method: 'POST',
    body: { revision, config },
  })
}

export function saveBackendConfig(
  revision: string,
  config: BackendEditableConfig,
): Promise<BackendConfigSnapshot> {
  return requestJson<BackendConfigSnapshot>('/config', {
    method: 'PUT',
    body: { revision, config },
  })
}

export function updateBackendSecret(
  revision: string,
  provider: string | null,
  value: string | null,
): Promise<BackendConfigSnapshot> {
  return requestJson<BackendConfigSnapshot>('/config/secret', {
    method: 'PUT',
    body: { revision, provider, value },
  })
}

export function probeBackendProvider(revision: string, provider: string): Promise<void> {
  return requestJson<void>('/config/test', {
    method: 'POST',
    body: { revision, provider },
  })
}

export function fetchBackendPrompts(): Promise<BackendPromptsResponse> {
  return requestJson<BackendPromptsResponse>('/prompts', {
    method: 'GET',
  })
}

export function saveBackendPrompt(
  revision: string,
  name: BackendPromptName,
  content: string,
): Promise<BackendPromptsResponse> {
  return requestJson<BackendPromptsResponse>('/prompts', {
    method: 'PUT',
    body: { revision, name, content },
  })
}

export function restoreBackendPrompt(
  revision: string,
  name: BackendPromptName,
  confirm = true,
): Promise<BackendPromptsResponse> {
  return requestJson<BackendPromptsResponse>('/prompts/restore', {
    method: 'POST',
    body: { revision, name, confirm },
  })
}
