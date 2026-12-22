import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  ApiError,
  fetchBackendConfig,
  fetchBackendPrompts,
  fetchBackendTurnDetail,
  fetchBackendTurns,
  probeBackendProvider,
  resolveLogsWebSocketUrl,
  saveBackendConfig,
  saveBackendPrompt,
  updateBackendSecret,
  type BackendConfigSnapshot,
  type BackendEditableConfig,
  type BackendLogFrame,
  type BackendLogItem,
  type BackendPromptName,
  type BackendPromptsResponse,
  type BackendRequestDetail,
  type BackendRequestSummary,
  type SecretMutation,
} from '@lunia/api-client'
import { isMockMode } from '@/config/runtimeMode'
import { cloneDeep, formatClock, formatShortClock } from '@/lib/utils'
import { luniaService } from '@/services/luniaService'
import { useSystemStore } from '@/stores/systemStore'
import { useToastStore } from '@/stores/toastStore'
import type {
  ActivityEvent,
  ConfigDomainSection,
  LogChannel,
  LogEntry,
  LogLevel,
  LuniaConfig,
  ModelsSubSection,
  PlatformSubSection,
  PromptDocument,
  PromptInjectionItem,
  PromptModuleId,
  RuntimeSnapshot,
  SettingsSubSection,
  TurnTrace,
  ValidationResult,
} from '@/types/lunia'

const PROMPT_META: Record<
  BackendPromptName,
  {
    title: string
    shortLabel: string
    defaultFilePath: string
    positionLabel: string
    description: string
    language: 'markdown' | 'xml'
  }
> = {
  system: {
    title: '系统基础约束',
    shortLabel: 'System',
    defaultFilePath: 'data/prompts/system.md',
    positionLabel: '@start · #1',
    description: '定义角色运行时的底层主体边界与防越界原则。',
    language: 'markdown',
  },
  personality: {
    title: '角色核心人格',
    shortLabel: 'Personality',
    defaultFilePath: 'data/prompts/personality.md',
    positionLabel: '@start · #2',
    description: '角色的身份设定、语气节奏、情绪回应习惯与表达边界。',
    language: 'markdown',
  },
  perception: {
    title: '事件感知格式',
    shortLabel: 'Perception',
    defaultFilePath: 'data/prompts/perception.md',
    positionLabel: '@start · #3',
    description: '事件与时间头格式、图片占位符与按需媒体感知协议。',
    language: 'markdown',
  },
  xmlite: {
    title: 'XMLite 行动协议',
    shortLabel: 'XMLite',
    defaultFilePath: 'data/prompts/xmlite.md',
    positionLabel: '@start · #4',
    description: '约束模型输出合法 XMLite 标签以驱动发言与动作。',
    language: 'xml',
  },
}

const PROMPT_ORDER: BackendPromptName[] = ['system', 'personality', 'perception', 'xmlite']

function toIntOrNull(val: number | null | undefined): number | null {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return null
  return Math.trunc(Number(val))
}

function toFloatOrNull(val: number | null | undefined): number | null {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return null
  return Number(val)
}

/** Converts UI config draft into strict backend M3/DEC-006/DEC-009 Editable projection (extra="forbid", strict=True). */
export function toBackendEditable(config: LuniaConfig): BackendEditableConfig {
  const accountId = config.napcat.accountId.trim()
  return {
    napcat: {
      adapter_id: String(config.napcat.adapterId),
      url: String(config.napcat.url),
      account_id: accountId ? accountId : null,
      event_filter:
        config.napcat.eventFilter === null
          ? null
          : {
              groups:
                config.napcat.eventFilter.groups === null
                  ? null
                  : config.napcat.eventFilter.groups.map((v) => String(v)),
              private:
                config.napcat.eventFilter.private === null
                  ? null
                  : config.napcat.eventFilter.private.map((v) => String(v)),
            },
    },
    llm: {
      providers: Object.fromEntries(
        config.llm.providers.map((p) => [
          p.id.trim(),
          {
            base_url: String(p.baseUrl),
            enabled: Boolean(p.enabled !== false),
          },
        ]),
      ),
      models: Object.fromEntries(
        config.llm.models.map((m) => [
          m.alias.trim(),
          {
            provider: String(m.provider),
            model_id: String(m.modelId),
            generation: {
              temperature: toFloatOrNull(m.generation.temperature),
              max_tokens: toIntOrNull(m.generation.max_tokens),
              reasoning_effort: m.generation.reasoning_effort ? String(m.generation.reasoning_effort) : null,
            },
          },
        ]),
      ),
    },
    actor: {
      id: String(config.actor.id),
      name: String(config.actor.name),
      chat_model: String(config.actor.chatModel),
      response: {
        private_allowlist: config.actor.response.privateAllowlist.map((v) => String(v)),
        group_trigger: String(config.actor.response.groupTrigger),
      },
      policy: {
        groups: { ...config.actor.policy.groups },
        private: { ...config.actor.policy.private },
        ignore_prefixes: config.actor.policy.ignorePrefixes.map((v) => String(v)),
        ignore_patterns: config.actor.policy.ignorePatterns.map((v) => String(v)),
      },
    },
    harness: {
      max_turns: Math.max(1, Math.trunc(Number(config.harness.maxTurns) || 1)),
    },
  }
}

/** Maps backend Snapshot (config + masked secrets) into UI LuniaConfig. */
export function fromBackendConfigSnapshot(
  snap: BackendConfigSnapshot,
  prev?: LuniaConfig | null,
): LuniaConfig {
  const napSecret = snap.secrets.napcat
  const prevProviders = new Map((prev?.llm.providers ?? []).map((p) => [p.id, p]))
  const ef = snap.config.napcat.event_filter
  const pol = snap.config.actor.policy

  return {
    napcat: {
      adapterId: snap.config.napcat.adapter_id,
      url: snap.config.napcat.url,
      accountId: snap.config.napcat.account_id ?? '',
      eventFilter:
        ef === null || ef === undefined
          ? null
          : {
              groups: ef.groups === null ? null : [...ef.groups],
              private: ef.private === null ? null : [...ef.private],
            },
      tokenSource: napSecret?.source === 'environment' ? 'env' : 'local',
      secretSource: napSecret?.source ?? 'none',
      tokenEnv: '',
      tokenConfigured: Boolean(napSecret?.configured),
      tokenMasked: napSecret?.configured ? (napSecret.preview ?? '已配置') : '未配置',
    },
    llm: {
      providers: Object.entries(snap.config.llm.providers).map(([id, raw]) => {
        const sec = snap.secrets[`llm:${id}`]
        const prevItem = prevProviders.get(id)
        const sameTarget = prevItem && prevItem.baseUrl === raw.base_url
        return {
          id,
          name: id,
          providerType: 'openai_compatible',
          enabled: raw.enabled !== false,
          baseUrl: raw.base_url,
          keySource: sec?.source === 'environment' ? 'env' : 'local',
          secretSource: sec?.source ?? 'none',
          apiKeyEnv: '',
          apiKeyConfigured: Boolean(sec?.configured),
          apiKeyMasked: sec?.configured ? (sec.preview ?? '已配置') : '未配置',
          status: sameTarget ? prevItem.status : 'untested',
          lastLatencyMs: sameTarget ? prevItem.lastLatencyMs : undefined,
        }
      }),
      models: Object.entries(snap.config.llm.models).map(([alias, raw]) => {
        const effort = raw.generation?.reasoning_effort
        return {
          alias,
          provider: raw.provider,
          modelId: raw.model_id,
          generation: {
            temperature: raw.generation?.temperature ?? null,
            max_tokens: raw.generation?.max_tokens ?? null,
            reasoning_effort:
              effort === 'low' || effort === 'medium' || effort === 'high' ? effort : null,
          },
        }
      }),
    },
    harness: {
      maxTurns: snap.config.harness.max_turns,
    },
    actor: {
      id: snap.config.actor.id,
      name: snap.config.actor.name,
      chatModel: snap.config.actor.chat_model,
      toolModel: '',
      response: {
        privateAllowlist: [...snap.config.actor.response.private_allowlist],
        groupTrigger: snap.config.actor.response.group_trigger,
      },
      policy: {
        groups: { ...(pol?.groups ?? {}) },
        private: { ...(pol?.private ?? {}) },
        ignorePrefixes: [...(pol?.ignore_prefixes ?? [])],
        ignorePatterns: [...(pol?.ignore_patterns ?? [])],
      },
    },
  }
}

function fromBackendPromptsResponse(
  res: BackendPromptsResponse,
  prevDocs: PromptDocument[],
  opts?: { preserveDirty?: boolean; savedId?: BackendPromptName },
): PromptDocument[] {
  const prevMap = new Map(prevDocs.map((d) => [d.id, d]))
  const nowLabel = formatShortClock().slice(0, 5)
  return PROMPT_ORDER.map((id) => {
    const meta = PROMPT_META[id]
    const item = res.prompts[id] ?? { content: '', source: 'file' as const }
    const prev = prevMap.get(id)
    const keepDirtyContent =
      Boolean(opts?.preserveDirty) &&
      id !== opts?.savedId &&
      Boolean(prev) &&
      prev!.content !== prev!.savedContent

    const filePath =
      item.source === 'inline'
        ? `config.yaml (旧内联 ${id})`
        : item.source === 'inactive'
          ? `${meta.defaultFilePath} (未生效)`
          : meta.defaultFilePath

    return {
      id,
      title: meta.title,
      shortLabel: meta.shortLabel,
      filePath,
      source: item.source,
      role: 'system',
      positionLabel: meta.positionLabel,
      scopeNote: '重启角色后生效',
      description: meta.description,
      language: meta.language,
      content: keepDirtyContent ? prev!.content : item.content,
      savedContent: item.content,
      updatedAt: id === opts?.savedId ? `已保存 ${nowLabel}` : (prev?.updatedAt ?? '已同步'),
      versions: prev?.versions ?? [],
    }
  })
}

function formatIsoClock(iso: string, includeMs = true): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number, len = 2) => String(n).padStart(len, '0')
  const base = `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  return includeMs ? `${base}.${pad(d.getMilliseconds(), 3)}` : base
}

export function mapBackendLogItem(item: BackendLogItem): LogEntry {
  const upper = item.level.toUpperCase()
  const level: LogLevel =
    upper === 'DEBUG'
      ? 'DEBUG'
      : upper === 'WARN' || upper === 'WARNING'
        ? 'WARN'
        : upper === 'ERROR' || upper === 'CRITICAL'
          ? 'ERROR'
          : 'INFO'
  const ch = item.channel.toLowerCase()
  const channel: LogChannel =
    ch === 'perception' || ch === 'llm' || ch === 'runtime' || ch === 'error'
      ? ch
      : level === 'ERROR'
        ? 'error'
        : 'runtime'
  return {
    id: `log-${item.id}`,
    timestamp: formatIsoClock(item.timestamp, true),
    level,
    channel,
    logger: item.logger,
    message: item.message,
    turnId: item.turn_id ?? undefined,
  }
}

const NON_ERROR_TRACE_STATUSES = new Set(['ok', 'complete', 'interrupted'])

function isBackendRequestError(r: BackendRequestDetail): boolean {
  return Boolean(r.error) || !NON_ERROR_TRACE_STATUSES.has(r.status.toLowerCase())
}

export function mapBackendRequestsToTrace(items: BackendRequestDetail[]): TurnTrace | null {
  if (items.length === 0) return null
  const first = items[0]
  const last = items[items.length - 1]
  const totalDuration = items.reduce((s, r) => s + r.duration_ms, 0)
  const inputTokens = items.reduce((s, r) => s + (r.usage?.input_tokens ?? 0), 0)
  const outputTokens = items.reduce((s, r) => s + (r.usage?.output_tokens ?? 0), 0)
  const totalTokens = items.reduce((s, r) => s + (r.usage?.total_tokens ?? 0), 0)
  const failedItem = items.find(isBackendRequestError)

  const outputParts = items
    .map((r, idx) => {
      const body = r.output ?? ''
      if (items.length === 1) return body
      return `--- [step ${idx + 1} · ${r.model}${r.truncated ? ' · truncated' : ''}] ---\n${body}`
    })
    .filter(Boolean)

  const messages = items.map((r, idx) => {
    const content =
      r.context !== null
        ? r.context
        : '（当前未记录请求上下文：后端日志隐私开关已隐藏或未采集）'
    return {
      index: idx,
      role: 'system' as const,
      positionTag: items.length > 1 ? `step #${idx + 1}` : 'request',
      sources: [r.provider, r.model, ...(r.truncated ? ['已截断'] : [])],
      content,
      charCount: content.length,
      estimatedTokens: r.usage?.input_tokens ?? 0,
    }
  })

  return {
    id: first.turn_id,
    turnId: first.turn_id,
    startedAt: formatIsoClock(first.started_at, false),
    conversation: first.conversation ?? '未知会话',
    triggerSummary: `${items.length} 次模型请求 · ${last.finish_reason ?? last.status}`,
    modelAlias: first.model,
    responseModel: last.model,
    provider: last.provider,
    status: failedItem ? 'error' : 'ok',
    durationMs: totalDuration,
    ttftMs: 0,
    usage: { inputTokens, outputTokens, totalTokens },
    finishReason: last.finish_reason ?? last.status,
    rawRequestPayload: {
      model: last.model,
      temperature: null,
      max_tokens: null,
      stream: true,
      messages,
    },
    llmOutputRaw: outputParts.join('\n\n'),
    steps: items.map((r, idx) => ({
      id: r.request_id,
      phase: 'llm',
      label: `请求 #${idx + 1} · ${r.model}`,
      summary: r.error
        ? r.error
        : `provider=${r.provider} · finish=${r.finish_reason ?? r.status}${r.usage ? ` · ${r.usage.total_tokens} tok` : ''}${r.truncated ? ' · 已截断' : ''}`,
      latencyMs: r.duration_ms,
      status: isBackendRequestError(r) ? 'error' : 'ok',
    })),
    error: failedItem
      ? {
          code: failedItem.status.toUpperCase(),
          type: 'LLMRequestError',
          provider: failedItem.provider,
          retryable: true,
          message: failedItem.error || `请求状态异常：${failedItem.status}`,
          hint: '可在配置中检查服务商地址、密钥与模型路由设置。',
        }
      : undefined,
  }
}

export const useWorkspaceStore = defineStore('lunia-workspace', () => {
  const toast = useToastStore()
  const system = useSystemStore()

  const initialized = ref(false)
  const loadingConfig = ref(false)
  const configLoadError = ref<string | null>(null)
  const loadingPrompts = ref(false)
  const promptsLoadError = ref<string | null>(null)
  const revisionConflict = ref(false)
  const revisionConflictMessage = ref<string | null>(null)

  const snapshot = ref<RuntimeSnapshot | null>(null)
  const savedConfig = ref<LuniaConfig | null>(null)
  const draftConfig = ref<LuniaConfig | null>(null)
  const configRevision = ref(isMockMode ? 'rev_0001_a84f' : '')
  const actorIdLocked = ref(false)
  const legacyFilter = ref(false)
  const activeConfigSection = ref<ConfigDomainSection>('providers')
  const activeActorMode = ref<'profile' | 'prompts'>('prompts')
  const activeModelsTab = ref<ModelsSubSection>('providers')
  const activePlatformTab = ref<PlatformSubSection>('napcat')
  const activeSettingsTab = ref<SettingsSubSection>('security')
  const highlightedModelAlias = ref<string | null>(null)
  const highlightedProviderId = ref<string | null>(null)
  const configDiffOpen = ref(false)
  const localYamlDrafts = ref<Record<string, { open: boolean; text: string; error: string | null }>>({})
  /**
   * Transient, memory-only secret mutations (NEVER persisted, NEVER written into draftConfig/YAML/Diff).
   * Keyed by `provider:<id>` or `napcat:token`.
   */
  const secretMutations = ref<Record<string, SecretMutation>>({})
  const savingConfig = ref(false)
  const restartRequired = ref(false)
  const lastConfigSavedAt = ref<string | null>(null)

  const prompts = ref<PromptDocument[]>([])
  const officialPromptDefaults = ref<Partial<Record<BackendPromptName, string>>>({})
  const injections = ref<PromptInjectionItem[]>([])
  const savedInjections = ref<PromptInjectionItem[]>([])
  const activePromptId = ref<PromptModuleId>(isMockMode ? 'personality' : 'system')
  const promptDiffOpen = ref(false)
  const promptDefaultDialogOpen = ref(false)
  const promptImportTrigger = ref(0)
  const pendingPromptJump = ref<{
    promptId: Exclude<PromptModuleId, 'injections'>
    line: number
    seq: number
  } | null>(null)
  let promptJumpSeq = 0
  const savingPrompt = ref(false)
  const previewHasImages = ref(true)
  const previewObserving = ref(false)

  const events = ref<ActivityEvent[]>([])
  const logs = ref<LogEntry[]>([])
  const pausedBuffer = ref<LogEntry[]>([])
  const traces = ref<TurnTrace[]>([])
  const selectedTraceId = ref<string>(isMockMode ? 'trace-101' : '')

  const logStreamStatus = ref<'idle' | 'connecting' | 'connected' | 'disconnected' | 'unauthorized'>(
    isMockMode ? 'connected' : 'idle',
  )
  const turnSummaries = ref<BackendRequestSummary[]>([])
  const loadingTurns = ref(false)
  const loadingTurnDetail = ref(false)
  const turnDetailError = ref<string | null>(null)
  const turnDetailCache = ref<Record<string, TurnTrace>>({})

  const logChannel = ref<'all' | LogChannel>('all')
  const logLevels = ref<LogLevel[]>(['DEBUG', 'INFO', 'WARN', 'ERROR'])
  const logQuery = ref('')
  const logsPaused = ref(false)
  const autoScroll = ref(true)

  const runtimeBusy = ref(false)
  const commandOpen = ref(false)
  const shortcutsOpen = ref(false)

  let tickTimer: number | null = null
  let simTimer: number | null = null
  let logSocket: WebSocket | null = null
  let logReconnectTimer: number | null = null
  let logReconnectAttempts = 0
  let logIntentionalClose = false
  let turnsRefreshTimer: number | null = null
  let transportRecoveryHandler: (() => void | Promise<void>) | null = null

  function setTransportRecoveryHandler(fn: (() => void | Promise<void>) | null) {
    transportRecoveryHandler = fn
  }

  function getSecretMutation(key: string): SecretMutation {
    return secretMutations.value[key] ?? { action: 'keep' }
  }

  function setSecretReplace(key: string, value: string) {
    if (!value) {
      resetSecretMutation(key)
      return
    }
    secretMutations.value = { ...secretMutations.value, [key]: { action: 'replace', value } }
  }

  function setSecretClear(key: string) {
    secretMutations.value = { ...secretMutations.value, [key]: { action: 'clear' } }
  }

  function resetSecretMutation(key: string) {
    if (!(key in secretMutations.value)) return
    const next = { ...secretMutations.value }
    delete next[key]
    secretMutations.value = next
  }

  function clearAllTransientSecrets() {
    secretMutations.value = {}
  }

  function markRevisionConflict(message?: string) {
    revisionConflict.value = true
    revisionConflictMessage.value =
      message || '配置或提示词已在外部更新，请先重新加载最新内容后再保存。'
  }

  function clearRevisionConflict() {
    revisionConflict.value = false
    revisionConflictMessage.value = null
  }

  const hasPendingSecretMutations = computed(() =>
    Object.values(secretMutations.value).some((m) => m.action !== 'keep'),
  )

  function syncOfficialDefaultsFromResponse(res: BackendPromptsResponse) {
    const next: Partial<Record<BackendPromptName, string>> = {}
    for (const name of PROMPT_ORDER) {
      const def = res.prompts[name]?.default_content
      if (typeof def === 'string') {
        next[name] = def
      }
    }
    officialPromptDefaults.value = next
  }

  async function loadBackendConfigData(): Promise<boolean> {
    if (isMockMode || !system.capabilities.config_read) return false
    loadingConfig.value = true
    configLoadError.value = null
    try {
      const snap = await fetchBackendConfig()
      const mapped = fromBackendConfigSnapshot(snap, savedConfig.value)
      savedConfig.value = cloneDeep(mapped)
      draftConfig.value = cloneDeep(mapped)
      configRevision.value = snap.revision
      actorIdLocked.value = snap.actor_id_locked === true
      legacyFilter.value = snap.legacy_filter === true
      restartRequired.value = snap.restart_required
      localYamlDrafts.value = {}
      clearAllTransientSecrets()
      return true
    } catch (err) {
      configLoadError.value = err instanceof Error ? err.message : '读取配置失败'
      return false
    } finally {
      loadingConfig.value = false
    }
  }

  async function loadBackendPromptsData(): Promise<boolean> {
    if (isMockMode || !system.capabilities.prompts) return false
    loadingPrompts.value = true
    promptsLoadError.value = null
    try {
      const res = await fetchBackendPrompts()
      prompts.value = fromBackendPromptsResponse(res, prompts.value)
      syncOfficialDefaultsFromResponse(res)
      configRevision.value = res.revision
      restartRequired.value = res.restart_required
      if (activePromptId.value === 'injections') {
        activePromptId.value = 'system'
      }
      return true
    } catch (err) {
      promptsLoadError.value = err instanceof Error ? err.message : '读取提示词失败'
      return false
    } finally {
      loadingPrompts.value = false
    }
  }

  async function loadBackendTurns(): Promise<void> {
    if (isMockMode || !system.capabilities.turn_trace) return
    loadingTurns.value = true
    try {
      const summaries = await fetchBackendTurns()
      turnSummaries.value = summaries
      if (!selectedTraceId.value && summaries.length > 0) {
        selectedTraceId.value = summaries[0].turn_id
      }
    } catch {
      // Keep previous turns if transient error occurs; 401 handled globally
    } finally {
      loadingTurns.value = false
    }
  }

  async function loadBackendTurnDetail(turnId: string): Promise<void> {
    if (isMockMode || !system.capabilities.turn_trace || !turnId) return
    loadingTurnDetail.value = true
    turnDetailError.value = null
    try {
      const items = await fetchBackendTurnDetail(turnId)
      const mapped = mapBackendRequestsToTrace(items)
      if (mapped) {
        turnDetailCache.value = { ...turnDetailCache.value, [turnId]: mapped }
      }
    } catch (err) {
      turnDetailError.value = err instanceof Error ? err.message : '读取轮次详情失败'
    } finally {
      loadingTurnDetail.value = false
    }
  }

  function scheduleTurnsRefresh() {
    if (isMockMode || !system.capabilities.turn_trace) return
    if (turnsRefreshTimer !== null) return
    turnsRefreshTimer = window.setTimeout(() => {
      turnsRefreshTimer = null
      void loadBackendTurns()
    }, 600)
  }

  function disconnectLogStream() {
    logIntentionalClose = true
    if (logReconnectTimer !== null) {
      window.clearTimeout(logReconnectTimer)
      logReconnectTimer = null
    }
    if (turnsRefreshTimer !== null) {
      window.clearTimeout(turnsRefreshTimer)
      turnsRefreshTimer = null
    }
    if (logSocket) {
      const closing = logSocket
      logSocket = null
      closing.onopen = null
      closing.onmessage = null
      closing.onerror = null
      closing.onclose = null
      try {
        closing.close(1000)
      } catch {
        // Ignore already-closed WebSocket
      }
    }
    if (!isMockMode) logStreamStatus.value = 'idle'
  }

  function connectLogStream() {
    if (isMockMode || !system.capabilities.logs || typeof WebSocket === 'undefined') return
    if (
      logSocket &&
      (logSocket.readyState === WebSocket.OPEN || logSocket.readyState === WebSocket.CONNECTING)
    ) {
      return
    }
    if (logReconnectTimer !== null) {
      window.clearTimeout(logReconnectTimer)
      logReconnectTimer = null
    }
    logIntentionalClose = false
    logStreamStatus.value = 'connecting'

    const ws = new WebSocket(resolveLogsWebSocketUrl())
    logSocket = ws

    ws.onopen = () => {
      if (logSocket !== ws) return
      logStreamStatus.value = 'connected'
      logReconnectAttempts = 0
      if (!isMockMode && system.managementStatus !== 'connected') {
        if (transportRecoveryHandler) {
          void transportRecoveryHandler()
        } else {
          void system.probe()
        }
      }
    }

    ws.onmessage = (event) => {
      if (logSocket !== ws) return
      if (!isMockMode && system.managementStatus === 'unreachable') {
        if (transportRecoveryHandler) {
          void transportRecoveryHandler()
        } else {
          void system.probe()
        }
      }
      try {
        const frame = JSON.parse(String(event.data)) as BackendLogFrame
        if (frame.type === 'history') {
          logs.value = frame.items.map(mapBackendLogItem)
          pausedBuffer.value = []
          turnDetailCache.value = {}
          scheduleTurnsRefresh()
        } else if (frame.type === 'log') {
          appendLog(mapBackendLogItem(frame.data))
          if (frame.data.turn_id) {
            scheduleTurnsRefresh()
          }
        }
      } catch {
        // Ignore malformed frame safely
      }
    }

    ws.onerror = () => {
      // onclose handles state transition and backoff cleanly
    }

    ws.onclose = (ev) => {
      if (logSocket !== ws) return
      logSocket = null
      if (logIntentionalClose) {
        logStreamStatus.value = 'idle'
        return
      }
      if (ev.code === 1008) {
        logStreamStatus.value = 'unauthorized'
        if (transportRecoveryHandler) {
          void transportRecoveryHandler()
        }
        return
      }
      logStreamStatus.value = 'disconnected'
      // When management service is known unreachable, let systemStore's bounded recovery drive reconnection
      if (system.managementStatus === 'unreachable') return
      if (logReconnectTimer !== null) {
        window.clearTimeout(logReconnectTimer)
        logReconnectTimer = null
      }
      const delay = Math.min(30000, 1500 * Math.pow(2, logReconnectAttempts))
      logReconnectAttempts += 1
      logReconnectTimer = window.setTimeout(() => {
        logReconnectTimer = null
        if (logIntentionalClose || system.managementStatus === 'unreachable') return
        connectLogStream()
      }, delay)
    }
  }

  /** Resume live WS & turn stream after BFCache or transient disconnect without clobbering unsaved drafts. */
  async function resumeLiveStreams(): Promise<void> {
    if (isMockMode) return
    if (!initialized.value) {
      await init()
      return
    }
    const tasks: Promise<unknown>[] = []
    if (!draftConfig.value && system.capabilities.config_read) {
      tasks.push(loadBackendConfigData())
    }
    if (prompts.value.length === 0 && system.capabilities.prompts) {
      tasks.push(loadBackendPromptsData())
    }
    if (system.capabilities.turn_trace) {
      tasks.push(loadBackendTurns())
    }
    if (system.capabilities.logs) {
      logReconnectAttempts = 0
      connectLogStream()
    }
    if (tasks.length > 0) {
      await Promise.all(tasks)
    }
  }

  async function reloadFromBackend(): Promise<void> {
    if (isMockMode) return
    clearRevisionConflict()
    const tasks: Promise<unknown>[] = []
    if (system.capabilities.config_read) tasks.push(loadBackendConfigData())
    if (system.capabilities.prompts) tasks.push(loadBackendPromptsData())
    if (system.capabilities.turn_trace) tasks.push(loadBackendTurns())
    if (system.capabilities.logs) connectLogStream()
    await Promise.all(tasks)
  }

  async function init() {
    if (initialized.value) return
    if (!isMockMode) {
      // Official Mode: NEVER bootstrap fake mock data or start simulated timers.
      initialized.value = true
      await reloadFromBackend()
      return
    }
    const data = await luniaService.loadBootstrap()
    snapshot.value = data.snapshot
    savedConfig.value = cloneDeep(data.config)
    draftConfig.value = cloneDeep(data.config)
    configRevision.value = data.configRevision
    prompts.value = data.prompts
    injections.value = cloneDeep(data.injections)
    savedInjections.value = cloneDeep(data.injections)
    events.value = data.events
    logs.value = data.logs
    traces.value = data.traces
    selectedTraceId.value = data.traces[0]?.id ?? ''
    initialized.value = true
    startSimulation()
  }

  function resetSessionState() {
    stopSimulation()
    disconnectLogStream()
    clearAllTransientSecrets()
    clearRevisionConflict()
    if (isMockMode) return
    initialized.value = false
    savedConfig.value = null
    draftConfig.value = null
    configRevision.value = ''
    actorIdLocked.value = false
    legacyFilter.value = false
    configLoadError.value = null
    prompts.value = []
    officialPromptDefaults.value = {}
    promptsLoadError.value = null
    localYamlDrafts.value = {}
    restartRequired.value = false
    promptDiffOpen.value = false
    promptDefaultDialogOpen.value = false
    pendingPromptJump.value = null
    configDiffOpen.value = false
    logs.value = []
    pausedBuffer.value = []
    turnSummaries.value = []
    turnDetailCache.value = {}
    turnDetailError.value = null
    selectedTraceId.value = ''
  }

  function startSimulation() {
    stopSimulation()
    tickTimer = window.setInterval(() => {
      if (snapshot.value?.status === 'running') {
        snapshot.value.uptimeSeconds += 1
      }
    }, 1000)

    simTimer = window.setInterval(() => {
      if (!snapshot.value || snapshot.value.status !== 'running') return
      appendLog({
        id: `hb-${Date.now()}`,
        timestamp: formatClock(),
        level: 'DEBUG',
        channel: 'runtime',
        logger: 'lunia.core.eventbus',
        message: `EventBus 心跳 queue=${snapshot.value.eventBusQueue}/${snapshot.value.eventBusMax} · NapCat RTT ${9 + Math.floor(Math.random() * 5)}ms`,
      })
    }, 15000)
  }

  function stopSimulation() {
    if (tickTimer !== null) {
      window.clearInterval(tickTimer)
      tickTimer = null
    }
    if (simTimer !== null) {
      window.clearInterval(simTimer)
      simTimer = null
    }
  }

  function appendLog(entry: LogEntry) {
    if (logsPaused.value) {
      pausedBuffer.value.push(entry)
      return
    }
    logs.value.push(entry)
    if (logs.value.length > 260) logs.value.splice(0, logs.value.length - 260)
  }

  const savedYaml = computed(() =>
    savedConfig.value ? luniaService.configToYaml(savedConfig.value) : '',
  )

  const liveDraftYaml = computed(() =>
    draftConfig.value ? luniaService.configToYaml(draftConfig.value) : '',
  )

  const configValidation = computed<ValidationResult>(() => {
    if (!draftConfig.value) return { valid: true, issues: [] }
    return luniaService.validateConfig(draftConfig.value, liveDraftYaml.value)
  })

  const configDirty = computed(() => {
    if (!savedConfig.value || !draftConfig.value) return false
    return (
      savedYaml.value !== liveDraftYaml.value ||
      savedConfig.value.llm.models.length !== draftConfig.value.llm.models.length ||
      savedConfig.value.llm.providers.length !== draftConfig.value.llm.providers.length ||
      hasPendingSecretMutations.value
    )
  })

  const dirtyConfigSections = computed(() => {
    const set = new Set<ConfigDomainSection>()
    if (!savedConfig.value || !draftConfig.value) return set
    for (const sec of ['providers', 'models', 'actor', 'napcat', 'harness'] as const) {
      if (
        luniaService.sectionToYaml(savedConfig.value, sec) !==
        luniaService.sectionToYaml(draftConfig.value, sec)
      ) {
        set.add(sec)
      }
    }
    for (const [key, mut] of Object.entries(secretMutations.value)) {
      if (mut.action === 'keep') continue
      if (key === 'napcat:token') set.add('napcat')
      else if (key.startsWith('provider:')) set.add('providers')
    }
    return set
  })

  const activeChatModel = computed(() => {
    if (!savedConfig.value) return null
    return savedConfig.value.llm.models.find((m) => m.alias === savedConfig.value?.actor.chatModel) ?? null
  })

  const injectionsDirty = computed(
    () => JSON.stringify(injections.value) !== JSON.stringify(savedInjections.value),
  )

  const dirtyPromptIds = computed(() => {
    const set = new Set<PromptModuleId>()
    for (const doc of prompts.value) {
      if (doc.content !== doc.savedContent) set.add(doc.id)
    }
    if (isMockMode && injectionsDirty.value) set.add('injections')
    return set
  })

  const activePromptDoc = computed(() => {
    if (activePromptId.value === 'injections' && isMockMode) return null
    return prompts.value.find((p) => p.id === activePromptId.value) ?? prompts.value[0] ?? null
  })

  const activeOfficialPromptDefault = computed<string | null>(() => {
    const doc = activePromptDoc.value
    if (!doc) return null
    const val = officialPromptDefaults.value[doc.id]
    return typeof val === 'string' ? val : null
  })

  const hasActorDirty = computed(
    () => dirtyConfigSections.value.has('actor') || dirtyPromptIds.value.size > 0,
  )

  const hasModelsDirty = computed(
    () => dirtyConfigSections.value.has('providers') || dirtyConfigSections.value.has('models'),
  )

  const hasPlatformsDirty = computed(() => dirtyConfigSections.value.has('napcat'))

  const hasSettingsLimitsDirty = computed(() => dirtyConfigSections.value.has('harness'))

  const assembledPreview = computed(() =>
    luniaService.assemblePromptPreview(prompts.value, isMockMode ? injections.value : [], {
      hasImages: previewHasImages.value,
      observing: previewObserving.value,
    }),
  )

  const filteredLogs = computed(() => {
    const q = logQuery.value.trim().toLowerCase()
    return logs.value.filter((entry) => {
      if (logChannel.value !== 'all' && entry.channel !== logChannel.value) return false
      if (!logLevels.value.includes(entry.level)) return false
      if (!q) return true
      return (
        entry.message.toLowerCase().includes(q) ||
        entry.logger.toLowerCase().includes(q) ||
        (entry.detail?.toLowerCase().includes(q) ?? false) ||
        (entry.turnId?.toLowerCase().includes(q) ?? false)
      )
    })
  })

  const selectedTrace = computed(() => {
    if (!isMockMode) {
      const id = selectedTraceId.value || turnSummaries.value[0]?.turn_id || ''
      if (!id) return null
      if (turnDetailCache.value[id]) return turnDetailCache.value[id]
      const matching = turnSummaries.value.filter((t) => t.turn_id === id)
      if (matching.length === 0) return null
      return mapBackendRequestsToTrace(
        matching.map((m) => ({
          ...m,
          context: null,
          output: null,
          truncated: false,
        })),
      )
    }
    return traces.value.find((t) => t.id === selectedTraceId.value) ?? traces.value[0] ?? null
  })

  function applySectionYaml(section: ConfigDomainSection, snippet: string): { ok: boolean; error?: string } {
    if (!draftConfig.value) return { ok: false, error: '配置尚未加载' }
    const res = luniaService.applySectionYaml(draftConfig.value, section, snippet)
    if (!res.config) return { ok: false, error: res.error }
    draftConfig.value = res.config
    return { ok: true }
  }

  function applyProviderYaml(providerId: string, snippet: string): { ok: boolean; error?: string } {
    if (!draftConfig.value) return { ok: false, error: '配置尚未加载' }
    const res = luniaService.applyProviderYaml(draftConfig.value, providerId, snippet)
    if (!res.config) return { ok: false, error: res.error }
    draftConfig.value = res.config
    return { ok: true }
  }

  function getLocalYamlDraft(key: string) {
    return localYamlDrafts.value[key] ?? { open: false, text: '', error: null }
  }

  function openLocalYaml(key: string, initialText: string) {
    const existing = localYamlDrafts.value[key]
    if (existing?.open) {
      localYamlDrafts.value = {
        ...localYamlDrafts.value,
        [key]: { ...existing, open: false },
      }
      return
    }
    localYamlDrafts.value = {
      ...localYamlDrafts.value,
      [key]: {
        open: true,
        text: existing?.error ? existing.text : initialText,
        error: existing?.error ?? null,
      },
    }
  }

  function updateLocalYaml(
    key: string,
    text: string,
    applier: (snippet: string) => { ok: boolean; error?: string },
  ) {
    const res = applier(text)
    localYamlDrafts.value = {
      ...localYamlDrafts.value,
      [key]: {
        open: true,
        text,
        error: res.ok ? null : (res.error ?? 'YAML 语法无效'),
      },
    }
  }

  function revertLocalYaml(key: string, cleanText: string) {
    localYamlDrafts.value = {
      ...localYamlDrafts.value,
      [key]: {
        open: localYamlDrafts.value[key]?.open ?? false,
        text: cleanText,
        error: null,
      },
    }
  }

  const hasLocalYamlErrors = computed(() =>
    Object.values(localYamlDrafts.value).some((d) => d.open && Boolean(d.error)),
  )

  function resetConfigDraft() {
    if (!savedConfig.value) return
    draftConfig.value = cloneDeep(savedConfig.value)
    localYamlDrafts.value = {}
    clearAllTransientSecrets()
    toast.push({ title: '已撤销未保存的配置更改', tone: 'neutral' })
  }

  async function saveConfig() {
    if (!draftConfig.value || !savedConfig.value) return
    if (!isMockMode && !system.capabilities.config_write) {
      toast.push({ title: '配置保存接口暂未开放', detail: '等待后端 M3 配置接口上线', tone: 'warning' })
      return
    }

    savingConfig.value = true
    try {
      if (!isMockMode) {
        let latestSnap: BackendConfigSnapshot | null = null
        let rev = configRevision.value
        const configChanged = savedYaml.value !== liveDraftYaml.value

        if (configChanged) {
          latestSnap = await saveBackendConfig(rev, toBackendEditable(draftConfig.value))
          rev = latestSnap.revision
          configRevision.value = rev
        }

        // Apply pending secret updates sequentially using the latest shared revision
        const validProviderIds = new Set(draftConfig.value.llm.providers.map((p) => p.id.trim()))
        const entries = Object.entries(secretMutations.value).filter(([, m]) => m.action !== 'keep')
        for (const [key, mut] of entries) {
          if (mut.action === 'keep') continue
          let targetProvider: string | null = null
          if (key === 'napcat:token') {
            targetProvider = null
          } else if (key.startsWith('provider:')) {
            const pid = key.slice('provider:'.length)
            if (!validProviderIds.has(pid)) {
              resetSecretMutation(key)
              continue
            }
            targetProvider = pid
          } else {
            continue
          }

          latestSnap = await updateBackendSecret(
            rev,
            targetProvider,
            mut.action === 'replace' ? mut.value : null,
          )
          rev = latestSnap.revision
          configRevision.value = rev
          // Immediately clear applied raw secret from memory
          resetSecretMutation(key)
        }

        clearAllTransientSecrets()
        if (latestSnap) {
          const mapped = fromBackendConfigSnapshot(latestSnap, draftConfig.value)
          savedConfig.value = cloneDeep(mapped)
          draftConfig.value = cloneDeep(mapped)
          configRevision.value = latestSnap.revision
          actorIdLocked.value = latestSnap.actor_id_locked === true
          legacyFilter.value = latestSnap.legacy_filter === true
          restartRequired.value = latestSnap.restart_required
        }
        lastConfigSavedAt.value = formatShortClock()
        clearRevisionConflict()
        localYamlDrafts.value = {}
        toast.push({
          title: '配置已保存',
          detail: restartRequired.value ? '角色运行中，重启角色后新配置生效' : '配置已写入磁盘',
          tone: restartRequired.value ? 'warning' : 'success',
        })
        return
      }

      // Dev Mock Mode
      const needsRestart =
        draftConfig.value.napcat.url !== savedConfig.value.napcat.url ||
        hasPendingSecretMutations.value ||
        JSON.stringify(draftConfig.value.llm.providers.map((p) => [p.id, p.enabled ?? true, p.baseUrl, p.apiKeyEnv])) !==
          JSON.stringify(savedConfig.value.llm.providers.map((p) => [p.id, p.enabled ?? true, p.baseUrl, p.apiKeyEnv]))

      for (const provider of draftConfig.value.llm.providers) {
        const mut = getSecretMutation(`provider:${provider.id}`)
        if (mut.action === 'replace') {
          provider.apiKeyConfigured = true
          provider.secretSource = 'local'
          provider.apiKeyMasked =
            mut.value.length > 7
              ? `${mut.value.slice(0, 3)}••••${mut.value.slice(-4)}`
              : '••••••'
        } else if (mut.action === 'clear') {
          provider.apiKeyConfigured = false
          provider.secretSource = 'none'
          provider.apiKeyMasked = '未配置'
        }
      }
      const napMut = getSecretMutation('napcat:token')
      if (napMut.action === 'replace') {
        draftConfig.value.napcat.tokenConfigured = true
        draftConfig.value.napcat.secretSource = 'local'
        draftConfig.value.napcat.tokenMasked =
          napMut.value.length > 7
            ? `${napMut.value.slice(0, 3)}••••${napMut.value.slice(-4)}`
            : '••••••'
      } else if (napMut.action === 'clear') {
        draftConfig.value.napcat.tokenConfigured = false
        draftConfig.value.napcat.secretSource = 'none'
        draftConfig.value.napcat.tokenMasked = '未配置'
      }

      const res = await luniaService.saveConfig(draftConfig.value, configRevision.value)
      clearAllTransientSecrets()
      savedConfig.value = cloneDeep(draftConfig.value)
      configRevision.value = res.revision
      lastConfigSavedAt.value = res.savedAt
      if (snapshot.value) {
        snapshot.value.actor.name = savedConfig.value.actor.name
        snapshot.value.platforms[0].endpoint = savedConfig.value.napcat.url
      }
      if (needsRestart) {
        restartRequired.value = true
        toast.push({ title: '配置已保存', detail: '变动将在重启角色后生效', tone: 'warning' })
      } else {
        toast.push({ title: '配置已保存', detail: '模型路由与回应策略下一轮生效', tone: 'success' })
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        if (err.code === 'actor_id_locked') {
          toast.push({
            title: '角色 ID 已固定',
            detail: err.message || '角色标识首次保存后不可修改，仅可修改角色名称',
            tone: 'error',
          })
        } else {
          markRevisionConflict(err.message)
          toast.push({
            title: '配置存在修订冲突',
            detail: '磁盘或外部已修改配置，请先重新加载后再保存',
            tone: 'warning',
          })
        }
      } else {
        toast.push({ title: '保存失败', detail: err instanceof Error ? err.message : String(err), tone: 'error' })
      }
    } finally {
      savingConfig.value = false
    }
  }

  async function testProvider(providerId: string) {
    if (!isMockMode && !system.capabilities.provider_test) {
      toast.push({ title: '连接测试接口暂未开放', detail: '等待后端 M3 服务商探测接口上线', tone: 'warning' })
      return
    }
    const target = draftConfig.value?.llm.providers.find((p) => p.id === providerId)
    if (!target) return

    if (!isMockMode) {
      const savedProvider = savedConfig.value?.llm.providers.find((p) => p.id === providerId)
      const pendingSecret = getSecretMutation(`provider:${providerId}`).action !== 'keep'
      const providerModified =
        !savedProvider ||
        savedProvider.baseUrl !== target.baseUrl ||
        (savedProvider.enabled ?? true) !== (target.enabled ?? true) ||
        pendingSecret
      if (providerModified) {
        toast.push({
          title: '请先保存后再测试连接',
          detail: '后端仅探测已保存的服务商配置与密钥',
          tone: 'warning',
        })
        return
      }
      if (target.enabled === false) {
        toast.push({ title: '服务商已禁用', detail: '启用并保存后再测试连接', tone: 'warning' })
        return
      }

      const t0 = performance.now()
      try {
        await probeBackendProvider(configRevision.value, providerId)
        const latencyMs = Math.max(1, Math.round(performance.now() - t0))
        target.status = 'ok'
        target.lastLatencyMs = latencyMs
        if (savedProvider) {
          savedProvider.status = 'ok'
          savedProvider.lastLatencyMs = latencyMs
        }
        toast.push({
          title: `${target.id} 连接正常`,
          detail: `GET /models · ${latencyMs}ms`,
          tone: 'success',
        })
      } catch (err) {
        target.status = 'error'
        target.lastLatencyMs = undefined
        if (savedProvider) {
          savedProvider.status = 'error'
          savedProvider.lastLatencyMs = undefined
        }
        if (err instanceof ApiError && err.status === 409 && err.code === 'revision_conflict') {
          markRevisionConflict(err.message)
        }
        toast.push({
          title: `${target.id} 连通失败`,
          detail: err instanceof Error ? err.message : '连接探测失败',
          tone: 'error',
        })
      }
      return
    }

    const res = await luniaService.testProvider(target)
    target.status = res.ok ? 'ok' : 'error'
    target.lastLatencyMs = res.ok ? res.latencyMs : undefined
    const savedTarget = savedConfig.value?.llm.providers.find((p) => p.id === providerId)
    if (savedTarget) {
      savedTarget.status = target.status
      savedTarget.lastLatencyMs = target.lastLatencyMs
    }
    toast.push({
      title: res.ok ? `${target.name} 连接正常` : `${target.name} 连通失败`,
      detail: res.message,
      tone: res.ok ? 'success' : 'error',
    })
  }

  function updatePromptContent(id: PromptDocument['id'], content: string) {
    const doc = prompts.value.find((p) => p.id === id)
    if (doc) doc.content = content
  }

  async function savePromptDoc(id: PromptDocument['id']) {
    const doc = prompts.value.find((p) => p.id === id)
    if (!doc) return

    if (!isMockMode) {
      if (!system.capabilities.prompts) {
        toast.push({ title: '提示词保存接口暂未开放', tone: 'warning' })
        return
      }
      savingPrompt.value = true
      try {
        const res = await saveBackendPrompt(configRevision.value, id, doc.content)
        configRevision.value = res.revision
        restartRequired.value = res.restart_required
        prompts.value = fromBackendPromptsResponse(res, prompts.value, {
          preserveDirty: true,
          savedId: id,
        })
        syncOfficialDefaultsFromResponse(res)
        clearRevisionConflict()
        toast.push({
          title: `已保存 ${doc.shortLabel}`,
          detail: res.restart_required ? '角色运行中，重启角色后生效' : doc.filePath,
          tone: res.restart_required ? 'warning' : 'success',
        })
      } catch (err) {
        if (err instanceof ApiError && err.status === 409) {
          markRevisionConflict(err.message)
          toast.push({
            title: '提示词存在修订冲突',
            detail: '文件已在外部更新，请重新加载最新内容后再保存',
            tone: 'warning',
          })
        } else {
          toast.push({
            title: '保存失败',
            detail: err instanceof Error ? err.message : String(err),
            tone: 'error',
          })
        }
      } finally {
        savingPrompt.value = false
      }
      return
    }

    savingPrompt.value = true
    await new Promise((r) => setTimeout(r, 140))
    doc.savedContent = doc.content
    const now = formatShortClock()
    doc.updatedAt = `今天 ${now.slice(0, 5)}`
    doc.versions.unshift({
      id: `${doc.id}-${Date.now()}`,
      savedAt: `今天 ${now}`,
      label: `手动保存 (${doc.content.length} 字)`,
      content: doc.content,
      charCount: doc.content.length,
    })
    if (doc.versions.length > 8) doc.versions.pop()
    savingPrompt.value = false
    toast.push({ title: `已保存 ${doc.filePath}`, detail: '下一轮对话生效', tone: 'success' })
  }

  function revertPromptDoc(id: PromptDocument['id']) {
    const doc = prompts.value.find((p) => p.id === id)
    if (!doc) return
    doc.content = doc.savedContent
    toast.push({ title: `已撤销 ${doc.shortLabel} 的更改`, tone: 'neutral' })
  }

  function applyImportedPrompt(id: PromptDocument['id'], fileName: string, content: string): boolean {
    const doc = prompts.value.find((p) => p.id === id)
    if (!doc) return false
    if (doc.content === content) {
      toast.push({ title: '导入内容与当前草稿一致', detail: fileName, tone: 'neutral' })
      return false
    }
    doc.content = content
    promptDiffOpen.value = doc.content !== doc.savedContent
    toast.push({
      title: `已导入 ${fileName} 到编辑草稿`,
      detail: '尚未写入磁盘，请审阅差异后点击「保存」或「撤销」',
      tone: 'success',
    })
    return true
  }

  function applyOfficialPromptDefault(id: PromptDocument['id'], defaultContent: string): boolean {
    const doc = prompts.value.find((p) => p.id === id)
    if (!doc) return false
    if (doc.content === defaultContent) {
      toast.push({ title: '当前草稿已与官方默认一致', tone: 'neutral' })
      return false
    }
    doc.content = defaultContent
    promptDiffOpen.value = doc.content !== doc.savedContent
    toast.push({
      title: `已恢复 ${doc.shortLabel} 官方默认到草稿`,
      detail: '尚未写入磁盘，请确认后点击「保存」或「撤销」',
      tone: 'success',
    })
    return true
  }

  function requestPromptImport() {
    promptImportTrigger.value += 1
  }

  function requestPromptJump(promptId: Exclude<PromptModuleId, 'injections'>, line = 1) {
    activeActorMode.value = 'prompts'
    activePromptId.value = promptId
    promptDiffOpen.value = false
    promptJumpSeq += 1
    pendingPromptJump.value = { promptId, line: Math.max(1, Math.trunc(line)), seq: promptJumpSeq }
  }

  function selectActorProfile() {
    activeActorMode.value = 'profile'
    activeConfigSection.value = 'actor'
    configDiffOpen.value = false
  }

  function selectPromptModule(id: PromptModuleId) {
    activeActorMode.value = 'prompts'
    activePromptId.value = id
    if (id === 'injections') promptDiffOpen.value = false
  }

  function selectModelsTab(tab: ModelsSubSection) {
    activeModelsTab.value = tab
    activeConfigSection.value = tab
    configDiffOpen.value = false
  }

  function selectPlatformTab(tab: PlatformSubSection) {
    activePlatformTab.value = tab
    activeConfigSection.value = tab
    configDiffOpen.value = false
  }

  function selectSettingsTab(tab: SettingsSubSection) {
    activeSettingsTab.value = tab
    if (tab === 'limits') {
      activeConfigSection.value = 'harness'
    }
    configDiffOpen.value = false
  }

  function focusModelInCatalog(alias: string) {
    selectModelsTab('models')
    highlightedModelAlias.value = alias
    window.setTimeout(() => {
      if (highlightedModelAlias.value === alias) highlightedModelAlias.value = null
    }, 2200)
  }

  function focusProviderInCatalog(providerId: string) {
    selectModelsTab('providers')
    highlightedProviderId.value = providerId
    window.setTimeout(() => {
      if (highlightedProviderId.value === providerId) highlightedProviderId.value = null
    }, 2200)
  }

  function addModelForProvider(providerId?: string) {
    if (!draftConfig.value) return
    const targetProvider =
      providerId ||
      draftConfig.value.llm.providers.find((p) => p.enabled !== false)?.id ||
      draftConfig.value.llm.providers[0]?.id ||
      'deepseek'
    const existingAliases = new Set(draftConfig.value.llm.models.map((m) => m.alias))
    let idx = draftConfig.value.llm.models.length + 1
    while (existingAliases.has(`model_${idx}`)) idx += 1
    const alias = `model_${idx}`
    draftConfig.value.llm.models.push({
      alias,
      provider: targetProvider,
      modelId: '',
      generation: { temperature: null, max_tokens: null, reasoning_effort: null },
    })
    focusModelInCatalog(alias)
  }

  function restorePromptVersion(id: PromptDocument['id'], versionId: string) {
    const doc = prompts.value.find((p) => p.id === id)
    const ver = doc?.versions.find((v) => v.id === versionId)
    if (!doc || !ver) return
    doc.content = ver.content
    toast.push({ title: '已载入历史快照', detail: `${ver.label}（保存后生效）`, tone: 'neutral' })
  }

  function addInjection() {
    injections.value.push({
      id: `inj-${Date.now()}`,
      key: `custom_hint_${injections.value.length + 1}`,
      role: 'system',
      position: 0,
      mode: 'append',
      enabled: true,
      content: '在此输入动态注入内容…',
    })
  }

  function removeInjection(id: string) {
    injections.value = injections.value.filter((i) => i.id !== id)
  }

  function moveInjection(index: number, delta: -1 | 1) {
    const next = index + delta
    if (next < 0 || next >= injections.value.length) return
    const copy = [...injections.value]
    const [item] = copy.splice(index, 1)
    copy.splice(next, 0, item)
    injections.value = copy
  }

  async function saveInjections() {
    savingPrompt.value = true
    await new Promise((r) => setTimeout(r, 140))
    savedInjections.value = cloneDeep(injections.value)
    savingPrompt.value = false
    toast.push({ title: '注入序列已保存', tone: 'success' })
  }

  function revertInjections() {
    injections.value = cloneDeep(savedInjections.value)
    toast.push({ title: '已恢复动态注入序列', tone: 'neutral' })
  }

  async function controlRuntime(action: 'start' | 'stop' | 'restart' | 'error') {
    if (!snapshot.value || runtimeBusy.value) return
    runtimeBusy.value = true
    if (action === 'restart' || action === 'start') snapshot.value.status = 'restarting'
    await new Promise((r) => setTimeout(r, 360))
    const now = formatClock()

    if (action === 'stop') {
      snapshot.value.status = 'stopped'
      snapshot.value.uptimeSeconds = 0
      snapshot.value.platforms[0].connected = false
      snapshot.value.actor.stateSentence = '运行时已暂停，历史记录与配置保持完好。'
      appendLog({
        id: `rt-${Date.now()}`,
        timestamp: now,
        level: 'WARN',
        channel: 'runtime',
        logger: 'lunia.core.runtime',
        message: 'Runtime 已停止（EventBus 已排空）',
      })
      toast.push({ title: 'Runtime 已停止', tone: 'neutral' })
    } else if (action === 'error') {
      snapshot.value.status = 'error'
      snapshot.value.platforms[0].connected = false
      snapshot.value.actor.stateSentence = 'NapCat 连接中断，等待重连或手动重启。'
      appendLog({
        id: `rt-${Date.now()}`,
        timestamp: now,
        level: 'ERROR',
        channel: 'error',
        logger: 'lunia.adapters.napcat',
        message: 'NapCat WebSocket 心跳超时（ws://127.0.0.1:13799），连接异常中断',
      })
      toast.push({ title: 'Runtime 进入异常状态', detail: '可在状态面板一键重启恢复', tone: 'error' })
    } else {
      snapshot.value.status = 'running'
      snapshot.value.uptimeSeconds = 1
      snapshot.value.platforms[0].connected = true
      restartRequired.value = false
      snapshot.value.actor.stateSentence = `正在安静倾听 ${snapshot.value.actor.activeSessions} 个会话。`
      appendLog({
        id: `rt-${Date.now()}`,
        timestamp: now,
        level: 'INFO',
        channel: 'runtime',
        logger: 'lunia.core.runtime',
        message: action === 'restart' ? 'Runtime 已重启，配置生效' : 'Runtime 启动完成，NapCat 已连接',
      })
      toast.push({ title: action === 'restart' ? 'Runtime 已重启' : 'Runtime 已启动', tone: 'success' })
    }
    runtimeBusy.value = false
  }

  function triggerSimulatedTurn(showToast = true) {
    if (!isMockMode || !savedConfig.value || !snapshot.value) return
    const { event, trace, logs: newLogs } = luniaService.createSimulatedTurn(savedConfig.value)
    events.value.unshift(event)
    traces.value.unshift(trace)
    if (!selectedTraceId.value) selectedTraceId.value = trace.id
    for (const l of newLogs) appendLog(l)
    snapshot.value.turnsToday += 1
    snapshot.value.actor.activeFocus = event.conversation
    if (showToast) {
      toast.push({ title: '已记录新轮次', detail: `${event.conversation} · ${trace.durationMs}ms`, tone: 'success' })
    }
  }

  function triggerSimulatedError() {
    if (!isMockMode || !savedConfig.value) return
    const { event, trace, log } = luniaService.createSimulatedError(savedConfig.value)
    events.value.unshift(event)
    traces.value.unshift(trace)
    if (!selectedTraceId.value) selectedTraceId.value = trace.id
    appendLog(log)
    toast.push({ title: '模拟上游 429 异常', detail: trace.error?.message, tone: 'error' })
  }

  function toggleLogLevel(level: LogLevel) {
    if (logLevels.value.includes(level)) {
      logLevels.value = logLevels.value.filter((l) => l !== level)
    } else {
      logLevels.value = [...logLevels.value, level]
    }
  }

  function toggleLogsPaused() {
    logsPaused.value = !logsPaused.value
    if (!logsPaused.value && pausedBuffer.value.length > 0) {
      logs.value.push(...pausedBuffer.value)
      pausedBuffer.value = []
    }
  }

  function clearLogs() {
    logs.value = []
    pausedBuffer.value = []
    toast.push({ title: '已清空日志视图', tone: 'neutral' })
  }

  function jumpToTurnById(turnId: string) {
    if (!isMockMode) {
      selectedTraceId.value = turnId
      void loadBackendTurnDetail(turnId)
      return
    }
    const found = traces.value.find((t) => t.turnId === turnId || t.id === turnId)
    if (found) selectedTraceId.value = found.id
  }

  return {
    initialized,
    loadingConfig,
    configLoadError,
    loadingPrompts,
    promptsLoadError,
    revisionConflict,
    revisionConflictMessage,
    snapshot,
    savedConfig,
    draftConfig,
    configRevision,
    actorIdLocked,
    legacyFilter,
    savedYaml,
    liveDraftYaml,
    configValidation,
    configDirty,
    dirtyConfigSections,
    hasActorDirty,
    hasModelsDirty,
    hasPlatformsDirty,
    hasSettingsLimitsDirty,
    activeConfigSection,
    activeActorMode,
    activeModelsTab,
    activePlatformTab,
    activeSettingsTab,
    highlightedModelAlias,
    highlightedProviderId,
    configDiffOpen,
    localYamlDrafts,
    hasLocalYamlErrors,
    secretMutations,
    hasPendingSecretMutations,
    getSecretMutation,
    setSecretReplace,
    setSecretClear,
    resetSecretMutation,
    clearAllTransientSecrets,
    clearRevisionConflict,
    savingConfig,
    restartRequired,
    lastConfigSavedAt,
    activeChatModel,
    prompts,
    officialPromptDefaults,
    injections,
    injectionsDirty,
    dirtyPromptIds,
    activePromptId,
    activePromptDoc,
    activeOfficialPromptDefault,
    promptDiffOpen,
    promptDefaultDialogOpen,
    promptImportTrigger,
    pendingPromptJump,
    savingPrompt,
    previewHasImages,
    previewObserving,
    assembledPreview,
    events,
    logs,
    pausedBuffer,
    filteredLogs,
    logStreamStatus,
    traces,
    turnSummaries,
    loadingTurns,
    loadingTurnDetail,
    turnDetailError,
    selectedTraceId,
    selectedTrace,
    logChannel,
    logLevels,
    logQuery,
    logsPaused,
    autoScroll,
    runtimeBusy,
    commandOpen,
    shortcutsOpen,
    init,
    reloadFromBackend,
    loadBackendConfigData,
    loadBackendPromptsData,
    loadBackendTurns,
    loadBackendTurnDetail,
    connectLogStream,
    disconnectLogStream,
    resumeLiveStreams,
    setTransportRecoveryHandler,
    resetSessionState,
    stopSimulation,
    applySectionYaml,
    applyProviderYaml,
    getLocalYamlDraft,
    openLocalYaml,
    updateLocalYaml,
    revertLocalYaml,
    resetConfigDraft,
    saveConfig,
    testProvider,
    updatePromptContent,
    applyImportedPrompt,
    applyOfficialPromptDefault,
    requestPromptImport,
    requestPromptJump,
    selectActorProfile,
    selectPromptModule,
    selectModelsTab,
    selectPlatformTab,
    selectSettingsTab,
    focusModelInCatalog,
    focusProviderInCatalog,
    addModelForProvider,
    savePromptDoc,
    revertPromptDoc,
    restorePromptVersion,
    addInjection,
    removeInjection,
    moveInjection,
    saveInjections,
    revertInjections,
    controlRuntime,
    triggerSimulatedTurn,
    triggerSimulatedError,
    toggleLogLevel,
    toggleLogsPaused,
    clearLogs,
    jumpToTurnById,
  }
})
