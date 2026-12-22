export type RuntimeStatus = 'running' | 'stopped' | 'starting' | 'stopping' | 'restarting' | 'failed' | 'error'
export type LogLevel = 'DEBUG' | 'INFO' | 'WARN' | 'ERROR'
export type LogChannel = 'perception' | 'llm' | 'runtime' | 'error'
export type PromptModuleId = 'system' | 'personality' | 'perception' | 'xmlite' | 'injections'
export type ConfigDomainSection = 'providers' | 'models' | 'actor' | 'actor_context' | 'napcat' | 'application' | 'harness'
export type ActorSubSection = 'profile' | 'context' | PromptModuleId
export type ModelsSubSection = 'providers' | 'models'
export type PlatformSubSection = 'napcat'
export type SettingsSubSection = 'security' | 'application'
export type StudioSection = 'studio-graph' | 'studio-lab' | 'studio-benchmark'
export type WorkspaceSection = 'actor' | 'models' | 'platforms' | 'runtime' | 'settings' | 'plugins' | StudioSection
export type SecretSourceMode = 'local' | 'env'

export type SecretMutation =
  | { action: 'keep' }
  | { action: 'replace'; value: string }
  | { action: 'clear' }

export interface ProviderConfig {
  id: string
  name: string
  providerType?: 'openai_compatible'
  enabled?: boolean
  baseUrl: string
  keySource?: SecretSourceMode
  secretSource?: 'local' | 'environment' | 'none'
  apiKeyEnv: string
  apiKeyConfigured: boolean
  apiKeyMasked: string
  status: 'ok' | 'untested' | 'error'
  lastLatencyMs?: number
}

export interface ModelGenerationConfig {
  temperature: number | null
  max_tokens: number | null
  reasoning_effort: 'low' | 'medium' | 'high' | null
}

export interface ModelAliasConfig {
  alias: string
  provider: string
  modelId: string
  contextWindow?: number | null
  generation: ModelGenerationConfig
}

export interface ActorContextConfig {
  tokenBudget: number
  trimTurns: number
  timeGapMinutes: number
  timezone: string
}

export interface ApplicationConfig {
  displayTimezone: string
}

export type ActorPolicyMode = 'blocked' | 'listen' | 'interact'

export interface NapCatEventFilterConfig {
  groups: string[] | null
  private: string[] | null
}

export interface ActorPolicyConfig {
  groups: Record<string, ActorPolicyMode>
  private: Record<string, ActorPolicyMode>
  ignorePrefixes: string[]
  ignorePatterns: string[]
}

export interface LuniaConfig {
  napcat: {
    adapterId: string
    url: string
    accountId: string
    eventFilter: NapCatEventFilterConfig | null
    tokenSource?: SecretSourceMode
    secretSource?: 'local' | 'environment' | 'none'
    tokenEnv: string
    tokenConfigured: boolean
    tokenMasked: string
  }
  llm: {
    providers: ProviderConfig[]
    models: ModelAliasConfig[]
  }
  harness: {
    maxTurns: number
  }
  application: ApplicationConfig
  actor: {
    id: string
    name: string
    chatModel: string
    toolModel: string
    response: {
      privateAllowlist: string[]
      groupTrigger: string
    }
    policy: ActorPolicyConfig
    context: ActorContextConfig
  }
}

export interface ValidationIssue {
  path: string
  section: ConfigDomainSection | 'yaml'
  severity: 'error' | 'warning'
  message: string
  line?: number
}

export interface ValidationResult {
  valid: boolean
  issues: ValidationIssue[]
}

export interface PromptVersionSnapshot {
  id: string
  savedAt: string
  label: string
  content: string
  charCount: number
}

export interface PromptDocument {
  id: Exclude<PromptModuleId, 'injections'>
  title: string
  shortLabel: string
  filePath: string
  source?: 'inline' | 'file' | 'inactive'
  role: 'system' | 'user'
  positionLabel: string
  scopeNote: string
  description: string
  language: 'markdown' | 'xml'
  content: string
  savedContent: string
  updatedAt: string
  versions: PromptVersionSnapshot[]
}

export interface PromptInjectionItem {
  id: string
  key: string
  role: 'system' | 'user' | 'assistant'
  position: 'start' | number
  mode: 'append' | 'replace'
  enabled: boolean
  content: string
}

export interface MarkdownHeading {
  level: 1 | 2 | 3
  text: string
  line: number
}

export interface AssembledPromptSegment {
  id: string
  source: string
  label: string
  promptId: PromptModuleId | null
  filePath?: string
  content: string
  charCount: number
  estimatedTokens: number
  headings: MarkdownHeading[]
}

export interface AssembledMessage {
  index: number
  role: 'system' | 'user' | 'assistant'
  positionTag: string
  sources: string[]
  content: string
  charCount: number
  estimatedTokens: number
  isHistory?: boolean
  segments?: AssembledPromptSegment[]
}

export interface AssembledPromptPreview {
  messages: AssembledMessage[]
  totalChars: number
  totalTokens: number
}

export interface ActivityEvent {
  id: string
  timestamp: string
  kind: 'chat.message' | 'chat.poke' | 'chat.recall' | 'actor.observation' | 'runtime.lifecycle'
  conversation: string
  actorName: string
  summary: string
  detail: string
  responded: boolean
  turnId?: string
}

export interface LogEntry {
  id: string
  seqId?: number
  timestamp: string
  rawTimestamp?: string
  level: LogLevel
  channel: LogChannel
  logger: string
  message: string
  detail?: string
  turnId?: string
  runtimeId?: string | null
}

export interface TracePhaseStep {
  id: string
  phase: 'perception' | 'assemble' | 'llm' | 'xmlite' | 'adapter'
  label: string
  summary: string
  latencyMs: number
  status: 'ok' | 'error'
  usageLabel?: string
  usageSource?: 'reported' | 'estimated' | 'unknown'
}

export interface TurnUsageSummary {
  kind: 'reported' | 'subtotal' | 'estimated' | 'unknown'
  reportedTokens: number | null
  estimatedTotalTokens: number | null
  complete: boolean
  recordsComplete: boolean
}

export interface TurnTrace {
  id: string
  turnId: string
  runtimeId?: string | null
  startedAt: string
  rawStartedAt?: string
  conversation: string
  triggerSummary: string
  modelAlias: string
  responseModel: string
  provider: string
  status: 'ok' | 'error'
  durationMs: number
  ttftMs: number
  usage: {
    inputTokens: number | null
    outputTokens: number | null
    totalTokens: number | null
  }
  turnUsage?: TurnUsageSummary
  finishReason: string
  rawRequestPayload: {
    model: string
    temperature: number | null
    max_tokens: number | null
    stream: boolean
    messages: AssembledMessage[]
  }
  llmOutputRaw: string
  steps: TracePhaseStep[]
  error?: {
    code: string
    type: string
    message: string
    provider: string
    retryable: boolean
    hint: string
  }
}

export interface RuntimeSnapshot {
  status: RuntimeStatus
  uptimeSeconds: number
  startedAt: string
  version: string
  pythonVersion: string
  actor: {
    id: string
    name: string
    activeFocus: string | null
    activeSessions: number
    stateSentence: string
  }
  platforms: Array<{
    id: string
    name: string
    connected: boolean
    endpoint: string
    latencyMs: number
  }>
  eventBusQueue: number
  eventBusMax: number
  droppedEvents: number
  turnsToday: number
  avgLatencyMs: number
}

export type PluginKind = 'workflow' | 'code'
export type PluginFilter = 'all' | 'workflow' | 'code' | 'disabled'
export type PluginRuntimeState = 'active' | 'idle' | 'disabled' | 'warning' | 'error'
export type PluginRoutingPolicy = '独占' | '并行' | '旁听' | '兜底'

export interface PluginDependency {
  name: string
  requirement: string
  satisfied: boolean
}

export interface PluginItem {
  id: string
  name: string
  kind: PluginKind
  version: string
  latestVersion?: string
  author: string
  summary: string
  enabled: boolean
  state: PluginRuntimeState
  stateReason?: string
  sourcePath: string
  studioGraphId?: number
  studioGraphName?: string
  subscribedEvents: string[]
  priority?: number
  routingPolicy?: PluginRoutingPolicy
  capabilities: string[]
  dependencies: PluginDependency[]
  updatedAt: string
  callsToday: number
  avgLatencyMs: number
  configYaml: string
  configurable: boolean
}

export interface AuthSession {
  authenticated: boolean
}

export interface LoginPayload {
  password: string
  remember: boolean
}

export interface LoginResult {
  ok: boolean
  session?: AuthSession
  code?: string
  field?: 'password' | 'form'
  message?: string
}

export interface ChangePasswordPayload {
  currentPassword: string
  newPassword: string
}

export interface ChangePasswordResult {
  ok: boolean
  code?: string
  field?: 'currentPassword' | 'newPassword' | 'form'
  message?: string
}

export interface BootstrapPayload {
  config: LuniaConfig
  configRevision: string
  prompts: PromptDocument[]
  injections: PromptInjectionItem[]
  events: ActivityEvent[]
  logs: LogEntry[]
  traces: TurnTrace[]
  snapshot: RuntimeSnapshot
}

/** Transport-agnostic contract for Lunia Core Runtime API (swap mock -> FastAPI HTTP/WS). */
export interface LuniaApi {
  loadBootstrap(): Promise<BootstrapPayload>
  configToYaml(config: LuniaConfig): string
  sectionToYaml(config: LuniaConfig, section: ConfigDomainSection): string
  providerToYaml(config: LuniaConfig, providerId: string): string
  applySectionYaml(
    prev: LuniaConfig,
    section: ConfigDomainSection,
    snippetText: string,
  ): { config: LuniaConfig | null; error?: string }
  applyProviderYaml(
    prev: LuniaConfig,
    providerId: string,
    snippetText: string,
  ): { config: LuniaConfig | null; error?: string }
  formatYaml(yamlText: string): { formatted: string | null; error?: string }
  findYamlLine(yamlText: string, path: string): number
  validateConfig(config: LuniaConfig, yamlText?: string): ValidationResult
  parseYamlToConfig(yamlText: string, prev: LuniaConfig): { config: LuniaConfig | null; validation: ValidationResult }
  assemblePromptPreview(
    prompts: PromptDocument[],
    injections: PromptInjectionItem[],
    opts: { hasImages: boolean; observing: boolean },
  ): AssembledPromptPreview
  testProvider(provider: ProviderConfig): Promise<{ ok: boolean; latencyMs: number; message: string }>
  saveConfig(config: LuniaConfig, currentRev: string): Promise<{ revision: string; savedAt: string }>
  createSimulatedTurn(config: LuniaConfig): { event: ActivityEvent; trace: TurnTrace; logs: LogEntry[] }
  createSimulatedError(config: LuniaConfig): { event: ActivityEvent; trace: TurnTrace; log: LogEntry }
}

/** Transport-agnostic contract for Lunia Plugin & Workflow Extension API (non-frozen prototype contract). */
export interface PluginApi {
  listPlugins(): Promise<PluginItem[]>
  togglePlugin(id: string, enabled: boolean): Promise<{ ok: boolean; state: PluginItem['state'] }>
  savePluginConfig(id: string, configYaml: string): Promise<{ ok: boolean; error?: string }>
  updatePlugin(id: string, targetVersion: string): Promise<{ ok: boolean; version: string; updatedAt: string }>
  uninstallPlugin(id: string): Promise<{ ok: boolean }>
  reloadRuntime(): Promise<{ ok: boolean; reloadedCount: number }>
}

/** Transport-agnostic contract for Single-Password Admin Authentication (M1). */
export interface AuthApi {
  restoreSession(): Promise<AuthSession>
  login(payload: LoginPayload): Promise<LoginResult>
  logout(): Promise<void>
  changePassword(payload: ChangePasswordPayload): Promise<ChangePasswordResult>
}
