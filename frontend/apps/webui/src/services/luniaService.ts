import { parse as parseYaml, stringify as stringifyYaml, YAMLParseError } from 'yaml'
import { isMockMode } from '@/config/runtimeMode'
import { extractMarkdownHeadings } from '@/lib/promptImport'
import { isValidIanaTimezone } from '@/lib/timezone'
import { cloneDeep, estimateTokens, formatClock, formatShortClock } from '@/lib/utils'
import {
  createInitialSnapshot,
  INITIAL_CONFIG,
  INITIAL_EVENTS,
  INITIAL_INJECTIONS,
  INITIAL_LOGS,
  INITIAL_PROMPTS,
  INITIAL_TRACES,
  SAMPLE_HISTORY,
} from '@/mocks/bootstrapData'
import type { BootstrapPayload, LuniaApi } from '@/services/api'
import type {
  ActivityEvent,
  ActorPolicyMode,
  AssembledMessage,
  AssembledPromptPreview,
  AssembledPromptSegment,
  ConfigDomainSection,
  LogEntry,
  LuniaConfig,
  PromptDocument,
  PromptInjectionItem,
  ProviderConfig,
  TurnTrace,
  ValidationIssue,
  ValidationResult,
} from '@/types/lunia'

const QQ_ID_PATTERN = /^[1-9][0-9]*$/
const VALID_POLICY_MODES = new Set<ActorPolicyMode>(['blocked', 'listen', 'interact'])

function configToRawObject(config: LuniaConfig) {
  const napcat: Record<string, unknown> = {
    adapter_id: config.napcat.adapterId,
    url: config.napcat.url,
  }
  if (config.napcat.accountId.trim()) {
    napcat.account_id = config.napcat.accountId.trim()
  }
  if (config.napcat.eventFilter !== null) {
    napcat.event_filter = {
      groups: config.napcat.eventFilter.groups === null ? null : [...config.napcat.eventFilter.groups],
      private: config.napcat.eventFilter.private === null ? null : [...config.napcat.eventFilter.private],
    }
  }
  if (isMockMode && config.napcat.tokenEnv) {
    napcat.token_env = config.napcat.tokenEnv
  }

  const actor: Record<string, unknown> = {
    id: config.actor.id,
    name: config.actor.name,
    chat_model: config.actor.chatModel,
    response: {
      private_allowlist: config.actor.response.privateAllowlist,
      group_trigger: config.actor.response.groupTrigger,
    },
    policy: {
      groups: { ...config.actor.policy.groups },
      private: { ...config.actor.policy.private },
      ignore_prefixes: [...config.actor.policy.ignorePrefixes],
      ignore_patterns: [...config.actor.policy.ignorePatterns],
    },
    context: {
      token_budget: config.actor.context.tokenBudget,
      trim_turns: config.actor.context.trimTurns,
      time_gap_minutes: config.actor.context.timeGapMinutes,
      timezone: config.actor.context.timezone,
    },
  }
  if (isMockMode && config.actor.toolModel) {
    actor.tool_model = config.actor.toolModel
  }

  return {
    napcat,
    llm: {
      providers: Object.fromEntries(
        config.llm.providers.map((p) => {
          const entry: Record<string, unknown> = {
            base_url: p.baseUrl,
            enabled: p.enabled !== false,
          }
          if (isMockMode && p.apiKeyEnv) {
            entry.api_key_env = p.apiKeyEnv
          }
          return [p.id, entry]
        }),
      ),
      models: Object.fromEntries(
        config.llm.models.map((m) => [
          m.alias,
          {
            provider: m.provider,
            model_id: m.modelId,
            ...(m.contextWindow !== undefined && m.contextWindow !== null
              ? { context_window: m.contextWindow }
              : {}),
            generation: {
              temperature: m.generation.temperature,
              max_tokens: m.generation.max_tokens,
              reasoning_effort: m.generation.reasoning_effort,
            },
          },
        ]),
      ),
    },
    application: {
      display_timezone: config.application.displayTimezone,
    },
    harness: {
      max_turns: config.harness.maxTurns,
    },
    actor,
  }
}

export class LuniaMockService implements LuniaApi {
  private delay(ms: number) {
    return new Promise((resolve) => setTimeout(resolve, ms))
  }

  async loadBootstrap(): Promise<BootstrapPayload> {
    await this.delay(40)
    const config = cloneDeep(INITIAL_CONFIG)
    return {
      config,
      configRevision: 'rev_0001_a84f',
      prompts: cloneDeep(INITIAL_PROMPTS),
      injections: cloneDeep(INITIAL_INJECTIONS),
      events: cloneDeep(INITIAL_EVENTS),
      logs: cloneDeep(INITIAL_LOGS),
      traces: cloneDeep(INITIAL_TRACES),
      snapshot: createInitialSnapshot(config),
    }
  }

  configToYaml(config: LuniaConfig): string {
    const raw = configToRawObject(config)
    return `# Lunia 运行时配置 · config.yaml\n${stringifyYaml(raw, { indent: 2, lineWidth: 100 })}`
  }

  sectionToYaml(config: LuniaConfig, section: ConfigDomainSection): string {
    const raw = configToRawObject(config)
    switch (section) {
      case 'providers':
        return stringifyYaml({ providers: raw.llm.providers }, { indent: 2 })
      case 'models':
        return stringifyYaml({ models: raw.llm.models }, { indent: 2 })
      case 'actor':
        return stringifyYaml({ actor: raw.actor }, { indent: 2 })
      case 'actor_context':
        return stringifyYaml({ context: raw.actor.context }, { indent: 2 })
      case 'napcat':
        return stringifyYaml({ napcat: raw.napcat }, { indent: 2 })
      case 'application':
        return stringifyYaml({ application: raw.application }, { indent: 2 })
      case 'harness':
        return stringifyYaml({ harness: raw.harness }, { indent: 2 })
    }
  }

  providerToYaml(config: LuniaConfig, providerId: string): string {
    const raw = configToRawObject(config)
    const entry = raw.llm.providers[providerId]
    if (!entry) return ''
    return stringifyYaml({ [providerId]: entry }, { indent: 2 })
  }

  applyProviderYaml(
    prev: LuniaConfig,
    providerId: string,
    snippetText: string,
  ): { config: LuniaConfig | null; error?: string } {
    try {
      const parsed = parseYaml(snippetText) as Record<string, any> | null
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        return { config: null, error: '服务商 YAML 必须为合法对象映射' }
      }
      const raw = configToRawObject(prev) as Record<string, any>
      const keys = Object.keys(parsed)
      if (keys.length === 1 && typeof parsed[keys[0]] === 'object' && parsed[keys[0]] !== null) {
        const nextId = keys[0]
        const nextEntry = parsed[nextId]
        const rebuilt: Record<string, any> = {}
        for (const [k, v] of Object.entries(raw.llm.providers)) {
          if (k === providerId) rebuilt[nextId] = nextEntry
          else rebuilt[k] = v
        }
        raw.llm.providers = rebuilt
      } else if ('base_url' in parsed || 'enabled' in parsed || 'api_key_env' in parsed) {
        const cur = raw.llm.providers[providerId] ?? {}
        raw.llm.providers[providerId] = {
          base_url: parsed.base_url ?? cur.base_url ?? '',
          enabled: typeof parsed.enabled === 'boolean' ? parsed.enabled : (cur.enabled ?? true),
          ...(isMockMode ? { api_key_env: parsed.api_key_env ?? cur.api_key_env ?? '' } : {}),
        }
      } else {
        return { config: null, error: '请包含 base_url 或 enabled 字段' }
      }
      const mergedYaml = stringifyYaml(raw, { indent: 2 })
      const res = this.parseYamlToConfig(mergedYaml, prev)
      if (!res.config) {
        return { config: null, error: res.validation.issues[0]?.message ?? '合并失败' }
      }
      return { config: res.config }
    } catch (err) {
      const msg =
        err instanceof YAMLParseError
          ? `第 ${err.linePos?.[0]?.line ?? 1} 行：${err.message.split('\n')[0]}`
          : String(err)
      return { config: null, error: msg }
    }
  }

  applySectionYaml(
    prev: LuniaConfig,
    section: ConfigDomainSection,
    snippetText: string,
  ): { config: LuniaConfig | null; error?: string } {
    try {
      const parsed = parseYaml(snippetText) as Record<string, any> | null
      if (!parsed || typeof parsed !== 'object') {
        return { config: null, error: '局部 YAML 必须为合法映射对象' }
      }
      const raw = configToRawObject(prev) as Record<string, any>
      if (section === 'providers') raw.llm.providers = parsed.providers ?? parsed
      else if (section === 'models') raw.llm.models = parsed.models ?? parsed
      else if (section === 'actor') raw.actor = parsed.actor ?? parsed
      else if (section === 'actor_context') raw.actor.context = parsed.context ?? parsed
      else if (section === 'napcat') raw.napcat = parsed.napcat ?? parsed
      else if (section === 'application') raw.application = parsed.application ?? parsed
      else if (section === 'harness') raw.harness = parsed.harness ?? parsed
      const mergedYaml = stringifyYaml(raw, { indent: 2 })
      const res = this.parseYamlToConfig(mergedYaml, prev)
      if (!res.config) {
        return { config: null, error: res.validation.issues[0]?.message ?? '合并失败' }
      }
      return { config: res.config }
    } catch (err) {
      const msg =
        err instanceof YAMLParseError
          ? `第 ${err.linePos?.[0]?.line ?? 1} 行：${err.message.split('\n')[0]}`
          : String(err)
      return { config: null, error: msg }
    }
  }

  formatYaml(yamlText: string): { formatted: string | null; error?: string } {
    try {
      const parsed = parseYaml(yamlText)
      if (!parsed || typeof parsed !== 'object') {
        return { formatted: null, error: '无法格式化：YAML 顶层必须为对象' }
      }
      return { formatted: `# Lunia 运行时配置 · config.yaml\n${stringifyYaml(parsed, { indent: 2, lineWidth: 100 })}` }
    } catch (err) {
      const msg = err instanceof YAMLParseError ? `第 ${err.linePos?.[0]?.line ?? 1} 行存在语法错误` : String(err)
      return { formatted: null, error: msg }
    }
  }

  findYamlLine(yamlText: string, path: string): number {
    const lines = yamlText.split('\n')
    const parts = path.split('.').filter(Boolean)
    const leaf = parts[parts.length - 1]
    const parent = parts.length > 1 ? parts[parts.length - 2] : null

    if (parent && leaf) {
      let inParent = false
      for (let i = 0; i < lines.length; i++) {
        if (new RegExp(`^\\s*${parent.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}:`).test(lines[i])) {
          inParent = true
          continue
        }
        if (inParent && new RegExp(`^\\s*${leaf.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}:`).test(lines[i])) {
          return i + 1
        }
      }
    }
    if (leaf) {
      for (let i = 0; i < lines.length; i++) {
        if (new RegExp(`^\\s*${leaf.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}:`).test(lines[i])) {
          return i + 1
        }
      }
    }
    return 1
  }

  validateConfig(config: LuniaConfig, yamlText?: string): ValidationResult {
    const issues: ValidationIssue[] = []
    const src = yamlText ?? this.configToYaml(config)
    const withLine = (issue: Omit<ValidationIssue, 'line'>): ValidationIssue => ({
      ...issue,
      line: this.findYamlLine(src, issue.path),
    })

    if (!config.napcat.adapterId.trim()) {
      issues.push(
        withLine({
          path: 'napcat.adapter_id',
          section: 'napcat',
          severity: 'error',
          message: '适配器标识不能为空',
        }),
      )
    }
    if (!config.napcat.url.trim() || !/^wss?:\/\//.test(config.napcat.url.trim())) {
      issues.push(
        withLine({
          path: 'napcat.url',
          section: 'napcat',
          severity: 'error',
          message: 'WebSocket 地址必须以 ws:// 或 wss:// 开头',
        }),
      )
    }
    if (config.napcat.accountId.trim() && !QQ_ID_PATTERN.test(config.napcat.accountId.trim())) {
      issues.push(
        withLine({
          path: 'napcat.account_id',
          section: 'napcat',
          severity: 'error',
          message: '预期登录 QQ 号必须为非零开头的纯数字',
        }),
      )
    }
    if (config.napcat.eventFilter !== null) {
      for (const kind of ['groups', 'private'] as const) {
        const list = config.napcat.eventFilter[kind]
        if (list === null) continue
        const invalidId = list.find((id) => !QQ_ID_PATTERN.test(id.trim()))
        if (invalidId !== undefined) {
          issues.push(
            withLine({
              path: `napcat.event_filter.${kind}`,
              section: 'napcat',
              severity: 'error',
              message: `${kind === 'groups' ? '群号' : 'QQ 号'} "${invalidId}" 格式无效（必须为非零开头纯数字）`,
            }),
          )
        }
      }
    }
    for (const pattern of config.actor.policy.ignorePatterns) {
      if (!pattern.trim()) {
        issues.push(
          withLine({
            path: 'actor.policy.ignore_patterns',
            section: 'actor',
            severity: 'error',
            message: '屏蔽正则表达式不能为空',
          }),
        )
        continue
      }
      try {
        new RegExp(pattern)
      } catch {
        issues.push(
          withLine({
            path: 'actor.policy.ignore_patterns',
            section: 'actor',
            severity: 'error',
            message: `正则表达式 "${pattern}" 语法无效`,
          }),
        )
      }
    }
    if (!Number.isInteger(config.harness.maxTurns) || config.harness.maxTurns < 1) {
      issues.push(
        withLine({
          path: 'harness.max_turns',
          section: 'harness',
          severity: 'error',
          message: 'max_turns 必须为大于等于 1 的整数',
        }),
      )
    }
    if (!Number.isInteger(config.actor.context.tokenBudget) || config.actor.context.tokenBudget < 1) {
      issues.push(
        withLine({
          path: 'actor.context.token_budget',
          section: 'actor_context',
          severity: 'error',
          message: 'Token 预算必须为正整数',
        }),
      )
    }
    if (!Number.isInteger(config.actor.context.trimTurns) || config.actor.context.trimTurns < 1) {
      issues.push(
        withLine({
          path: 'actor.context.trim_turns',
          section: 'actor_context',
          severity: 'error',
          message: '每次裁剪轮数必须为正整数',
        }),
      )
    }
    if (!Number.isInteger(config.actor.context.timeGapMinutes) || config.actor.context.timeGapMinutes < 1) {
      issues.push(
        withLine({
          path: 'actor.context.time_gap_minutes',
          section: 'actor_context',
          severity: 'error',
          message: '时间展示间隔必须为正整数（分钟）',
        }),
      )
    }
    if (!isValidIanaTimezone(config.actor.context.timezone)) {
      issues.push(
        withLine({
          path: 'actor.context.timezone',
          section: 'actor_context',
          severity: 'error',
          message: `无效的 IANA 时区名称 "${config.actor.context.timezone || ''}"（例如 UTC、Asia/Shanghai）`,
        }),
      )
    }
    if (!isValidIanaTimezone(config.application.displayTimezone)) {
      issues.push(
        withLine({
          path: 'application.display_timezone',
          section: 'application',
          severity: 'error',
          message: `无效的 IANA 时区名称 "${config.application.displayTimezone || ''}"（例如 UTC、Asia/Shanghai）`,
        }),
      )
    }
    if (!config.actor.name.trim()) {
      issues.push(
        withLine({
          path: 'actor.name',
          section: 'actor',
          severity: 'error',
          message: '角色名称不能为空',
        }),
      )
    }
    if (!config.actor.id.trim()) {
      issues.push(
        withLine({
          path: 'actor.id',
          section: 'actor',
          severity: 'error',
          message: '角色标识不能为空',
        }),
      )
    }
    const providerMap = new Map<string, ProviderConfig>()
    const duplicateProviders = new Set<string>()
    for (const p of config.llm.providers) {
      const pid = p.id.trim()
      if (!pid) {
        issues.push(
          withLine({
            path: 'llm.providers',
            section: 'providers',
            severity: 'error',
            message: '服务商标识不能为空',
          }),
        )
      } else if (providerMap.has(pid)) {
        duplicateProviders.add(pid)
      } else {
        providerMap.set(pid, p)
      }
      if (!p.baseUrl.trim() || !/^https?:\/\//.test(p.baseUrl.trim())) {
        issues.push(
          withLine({
            path: `llm.providers.${p.id}.base_url`,
            section: 'providers',
            severity: 'error',
            message: `服务商 "${p.id || '未命名'}" 的接口地址必须为有效 http(s) 地址`,
          }),
        )
      }
      if (p.enabled !== false && !p.apiKeyConfigured) {
        issues.push(
          withLine({
            path: `llm.providers.${p.id}.api_key_env`,
            section: 'providers',
            severity: 'warning',
            message: `服务商 "${p.id}" 尚未配置密钥，保存后需补齐方可启动角色`,
          }),
        )
      }
    }
    for (const dup of duplicateProviders) {
      issues.push(
        withLine({
          path: `llm.providers.${dup}`,
          section: 'providers',
          severity: 'error',
          message: `存在重复的服务商标识 "${dup}"`,
        }),
      )
    }

    const modelAliases = new Set<string>()
    for (const m of config.llm.models) {
      const alias = m.alias.trim()
      if (!alias) {
        issues.push(
          withLine({
            path: 'llm.models',
            section: 'models',
            severity: 'error',
            message: '模型别名不能为空',
          }),
        )
      } else if (modelAliases.has(alias)) {
        issues.push(
          withLine({
            path: `llm.models.${alias}`,
            section: 'models',
            severity: 'error',
            message: `存在重复的模型别名 "${alias}"`,
          }),
        )
      } else {
        modelAliases.add(alias)
      }

      const refProvider = providerMap.get(m.provider)
      if (!refProvider) {
        issues.push(
          withLine({
            path: `llm.models.${m.alias}.provider`,
            section: 'models',
            severity: 'error',
            message: `模型 "${m.alias}" 引用了不存在的服务商 "${m.provider}"`,
          }),
        )
      } else if (refProvider.enabled === false) {
        issues.push(
          withLine({
            path: `llm.models.${m.alias}.provider`,
            section: 'models',
            severity: 'error',
            message: `模型 "${m.alias}" 引用了已禁用的服务商 "${m.provider}"，禁用前请先切换引用`,
          }),
        )
      }
      if (!m.modelId.trim()) {
        issues.push(
          withLine({
            path: `llm.models.${m.alias}.model_id`,
            section: 'models',
            severity: 'error',
            message: `模型 "${m.alias}" 的 Model ID 不能为空`,
          }),
        )
      }
      if (m.generation.temperature !== null && (m.generation.temperature < 0 || m.generation.temperature > 2)) {
        issues.push(
          withLine({
            path: `llm.models.${m.alias}.generation.temperature`,
            section: 'models',
            severity: 'error',
            message: 'temperature 应在 0 ~ 2 之间',
          }),
        )
      }
      if (
        m.contextWindow !== undefined &&
        m.contextWindow !== null &&
        (!Number.isInteger(m.contextWindow) || m.contextWindow < 1)
      ) {
        issues.push(
          withLine({
            path: `llm.models.${m.alias}.context_window`,
            section: 'models',
            severity: 'error',
            message: 'context_window 必须为正整数或留空',
          }),
        )
      }
      if (
        m.generation.max_tokens !== null &&
        (!Number.isInteger(m.generation.max_tokens) || m.generation.max_tokens < 1)
      ) {
        issues.push(
          withLine({
            path: `llm.models.${m.alias}.generation.max_tokens`,
            section: 'models',
            severity: 'error',
            message: 'max_tokens 必须为大于等于 1 的整数',
          }),
        )
      }
    }
    if (!modelAliases.has(config.actor.chatModel)) {
      issues.push(
        withLine({
          path: 'actor.chat_model',
          section: 'actor',
          severity: 'error',
          message: `主对话模型 "${config.actor.chatModel}" 未在 llm.models 中声明`,
        }),
      )
    }
    return { valid: !issues.some((i) => i.severity === 'error'), issues }
  }

  parseYamlToConfig(yamlText: string, prev: LuniaConfig): { config: LuniaConfig | null; validation: ValidationResult } {
    try {
      const doc = parseYaml(yamlText) as Record<string, any>
      if (!doc || typeof doc !== 'object') {
        return {
          config: null,
          validation: {
            valid: false,
            issues: [{ path: 'root', section: 'yaml', severity: 'error', line: 1, message: 'YAML 顶层必须为映射对象' }],
          },
        }
      }
      const next = cloneDeep(prev)
      if (doc.napcat) {
        next.napcat.adapterId = String(doc.napcat.adapter_id ?? next.napcat.adapterId)
        next.napcat.url = String(doc.napcat.url ?? next.napcat.url)
        next.napcat.accountId = doc.napcat.account_id ? String(doc.napcat.account_id) : ''
        if ('event_filter' in doc.napcat) {
          const ef = doc.napcat.event_filter
          if (ef === null || ef === undefined) {
            next.napcat.eventFilter = null
          } else if (typeof ef === 'object') {
            next.napcat.eventFilter = {
              groups: Array.isArray(ef.groups) ? ef.groups.map(String) : null,
              private: Array.isArray(ef.private) ? ef.private.map(String) : null,
            }
          }
        }
        next.napcat.tokenEnv = String(doc.napcat.token_env ?? next.napcat.tokenEnv)
      }
      if (doc.llm?.providers && typeof doc.llm.providers === 'object') {
        next.llm.providers = Object.entries(doc.llm.providers).map(([id, raw]: [string, any]) => {
          const existing = prev.llm.providers.find((p) => p.id === id)
          return {
            id,
            name: existing?.name ?? id,
            providerType: 'openai_compatible',
            enabled: typeof raw?.enabled === 'boolean' ? raw.enabled : (existing?.enabled ?? true),
            baseUrl: String(raw?.base_url ?? ''),
            keySource: existing?.keySource,
            secretSource: existing?.secretSource ?? 'none',
            apiKeyEnv: String(raw?.api_key_env ?? existing?.apiKeyEnv ?? ''),
            apiKeyConfigured: existing?.apiKeyConfigured ?? false,
            apiKeyMasked: existing?.apiKeyMasked ?? '未配置',
            status: existing?.status ?? 'untested',
            lastLatencyMs: existing?.lastLatencyMs,
          }
        })
      }
      if (doc.llm?.models && typeof doc.llm.models === 'object') {
        next.llm.models = Object.entries(doc.llm.models).map(([alias, raw]: [string, any]) => ({
          alias,
          provider: String(raw?.provider ?? ''),
          modelId: String(raw?.model_id ?? ''),
          contextWindow:
            raw?.context_window === null || raw?.context_window === undefined || raw?.context_window === ''
              ? null
              : Number(raw.context_window),
          generation: {
            temperature: raw?.generation?.temperature ?? null,
            max_tokens: raw?.generation?.max_tokens ?? null,
            reasoning_effort: raw?.generation?.reasoning_effort ?? null,
          },
        }))
      }
      if (doc.application && typeof doc.application === 'object') {
        if (doc.application.display_timezone !== undefined) {
          next.application.displayTimezone = String(doc.application.display_timezone ?? 'UTC')
        }
      }
      if (doc.harness) {
        next.harness.maxTurns = Number(doc.harness.max_turns ?? next.harness.maxTurns)
      }
      if (doc.actor) {
        next.actor.id = String(doc.actor.id ?? next.actor.id)
        next.actor.name = String(doc.actor.name ?? next.actor.name)
        next.actor.chatModel = String(doc.actor.chat_model ?? next.actor.chatModel)
        next.actor.toolModel = String(doc.actor.tool_model ?? next.actor.toolModel)
        if (doc.actor.response) {
          next.actor.response.groupTrigger = String(doc.actor.response.group_trigger ?? '')
          if (Array.isArray(doc.actor.response.private_allowlist)) {
            next.actor.response.privateAllowlist = doc.actor.response.private_allowlist.map(String)
          }
        }
        if (doc.actor.policy && typeof doc.actor.policy === 'object') {
          const parseModeMap = (raw: unknown): Record<string, ActorPolicyMode> => {
            if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
            const out: Record<string, ActorPolicyMode> = {}
            for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
              const mode = String(v) as ActorPolicyMode
              if (k.trim() && VALID_POLICY_MODES.has(mode)) out[k] = mode
            }
            return out
          }
          next.actor.policy = {
            groups: parseModeMap(doc.actor.policy.groups),
            private: parseModeMap(doc.actor.policy.private),
            ignorePrefixes: Array.isArray(doc.actor.policy.ignore_prefixes)
              ? doc.actor.policy.ignore_prefixes.map(String).filter((s: string) => s.length > 0)
              : [],
            ignorePatterns: Array.isArray(doc.actor.policy.ignore_patterns)
              ? doc.actor.policy.ignore_patterns.map(String).filter((s: string) => s.length > 0)
              : [],
          }
        }
        if (doc.actor.context && typeof doc.actor.context === 'object') {
          next.actor.context = {
            tokenBudget: Number(doc.actor.context.token_budget ?? next.actor.context.tokenBudget),
            trimTurns: Number(doc.actor.context.trim_turns ?? next.actor.context.trimTurns),
            timeGapMinutes: Number(doc.actor.context.time_gap_minutes ?? next.actor.context.timeGapMinutes),
            timezone: String(doc.actor.context.timezone ?? next.actor.context.timezone),
          }
        }
      }
      return { config: next, validation: this.validateConfig(next, yamlText) }
    } catch (err) {
      const line = err instanceof YAMLParseError ? err.linePos?.[0]?.line ?? 1 : 1
      const cleanMsg = err instanceof YAMLParseError ? err.message.split('\n')[0] : String(err)
      return {
        config: null,
        validation: {
          valid: false,
          issues: [
            {
              path: `line:${line}`,
              section: 'yaml',
              severity: 'error',
              line,
              message: `YAML 语法错误（第 ${line} 行）：${cleanMsg}`,
            },
          ],
        },
      }
    }
  }

  assemblePromptPreview(
    prompts: PromptDocument[],
    injections: PromptInjectionItem[],
    opts: { hasImages: boolean; observing: boolean },
  ): AssembledPromptPreview {
    const startParts: string[] = []
    const startSources: string[] = []
    const startSegments: AssembledPromptSegment[] = []

    for (const id of ['system', 'personality', 'perception', 'xmlite'] as const) {
      const doc = prompts.find((p) => p.id === id)
      if (doc && doc.source !== 'inactive' && doc.content.trim()) {
        const trimmed = doc.content.trim()
        startParts.push(trimmed)
        startSources.push(doc.shortLabel)
        startSegments.push({
          id: `prompt:${doc.id}`,
          source: doc.shortLabel,
          label: doc.title,
          promptId: doc.id,
          filePath: doc.filePath,
          content: trimmed,
          charCount: trimmed.length,
          estimatedTokens: estimateTokens(trimmed),
          headings: doc.language === 'markdown' ? extractMarkdownHeadings(doc.content) : [],
        })
      }
    }
    // Faithful to src/lunia/actor/actor.py _build_injections runtime hints
    if (opts.hasImages && prompts.length > 0) {
      const text = '[本次可用：perceive]'
      startParts.push(text)
      startSources.push('perceive')
      startSegments.push({
        id: 'runtime:perceive',
        source: 'perceive',
        label: '运行时媒体感知提示',
        promptId: null,
        content: text,
        charCount: text.length,
        estimatedTokens: estimateTokens(text),
        headings: [],
      })
    }
    if (opts.observing && prompts.length > 0) {
      const text = '[本次可用：observation]'
      startParts.push(text)
      startSources.push('observation')
      startSegments.push({
        id: 'runtime:observation',
        source: 'observation',
        label: '运行时观察续接提示',
        promptId: null,
        content: text,
        charCount: text.length,
        estimatedTokens: estimateTokens(text),
        headings: [],
      })
    }

    const activeInjections = injections.filter((i) => i.enabled && i.content.trim())
    const startInjections = activeInjections.filter((i) => i.position === 'start')
    for (const inj of startInjections) {
      if (inj.mode === 'replace') {
        startParts.length = 0
        startSources.length = 0
        startSegments.length = 0
      }
      const trimmed = inj.content.trim()
      const src = `inj:${inj.key}`
      startParts.push(trimmed)
      startSources.push(src)
      startSegments.push({
        id: `inj:${inj.id}`,
        source: src,
        label: `动态注入 · ${inj.key}`,
        promptId: isMockMode ? 'injections' : null,
        content: trimmed,
        charCount: trimmed.length,
        estimatedTokens: estimateTokens(trimmed),
        headings: [],
      })
    }

    const messages: AssembledMessage[] = []
    const sysContent = startParts.join('\n\n')
    if (sysContent || isMockMode) {
      messages.push({
        index: 0,
        role: 'system',
        positionTag: '@start',
        sources: startSources,
        content: sysContent,
        charCount: sysContent.length,
        estimatedTokens: estimateTokens(sysContent),
        segments: startSegments,
      })
    }

    if (isMockMode) {
      for (const h of SAMPLE_HISTORY) {
        messages.push({ ...h })
      }
    }

    const depthInjections = activeInjections.filter((i) => typeof i.position === 'number')
    for (const inj of depthInjections) {
      const depth = Math.max(0, Number(inj.position))
      const insertIdx = Math.max(1, messages.length - depth)
      const content = inj.content.trim()
      messages.splice(insertIdx, 0, {
        index: insertIdx,
        role: inj.role,
        positionTag: `@tail-${depth}`,
        sources: [`inj:${inj.key}`],
        content,
        charCount: content.length,
        estimatedTokens: estimateTokens(content),
      })
    }

    messages.forEach((m, idx) => {
      m.index = idx
    })

    return {
      messages,
      totalChars: messages.reduce((s, m) => s + m.charCount, 0),
      totalTokens: messages.reduce((s, m) => s + m.estimatedTokens, 0),
    }
  }

  async testProvider(provider: ProviderConfig): Promise<{ ok: boolean; latencyMs: number; message: string }> {
    await this.delay(320)
    if (!provider.apiKeyConfigured) {
      return { ok: false, latencyMs: 0, message: `环境变量 ${provider.apiKeyEnv} 未配置，无法握手` }
    }
    const latency = provider.id === 'deepseek' ? 294 : 261
    return { ok: true, latencyMs: latency, message: `HTTP 200 · ${latency}ms` }
  }

  async saveConfig(config: LuniaConfig, currentRev: string) {
    await this.delay(200)
    const validation = this.validateConfig(config)
    if (!validation.valid) {
      throw new Error(validation.issues[0]?.message ?? '配置校验未通过')
    }
    const num = Number(currentRev.split('_')[1] ?? '1') + 1
    const nextRev = `rev_${String(num).padStart(4, '0')}_${Math.random().toString(16).slice(2, 6)}`
    return { revision: nextRev, savedAt: formatShortClock() }
  }

  createSimulatedTurn(config: LuniaConfig): { event: ActivityEvent; trace: TurnTrace; logs: LogEntry[] } {
    const scenarios = [
      {
        conversation: '私聊 · Tlipoca',
        actorName: 'Tlipoca',
        trigger: '询问今晚要不要一起听播客',
        inputText: '今晚风好大，准备泡杯乌龙茶听播客，小鸽子在干嘛呀',
        raw: `<intent>轻松接住对方惬意的晚间氛围，顺便问问听哪一集</intent>
<speech>在窗边看楼下的灯一盏一盏亮起来呀</speech>
<speech>热乌龙茶配播客太舒服了，今晚准备听哪一集？</speech>`,
        summary: '自然回复了 2 条私聊消息（乌龙茶与晚间播客）',
      },
      {
        conversation: '群聊 · 午夜电台',
        actorName: '阿星',
        trigger: '群聊触发词 “lunia”：推荐一首适合写代码的纯音乐',
        inputText: '@lunia 鸽子推荐一首适合深夜写代码的安静纯音乐吧',
        raw: `<intent>推荐一首轻柔不抢注意力的纯音乐，保持群聊简短</intent>
<speech>试试久石让的《Summer》钢琴独奏版，或者雨声白噪音配柔和 lo-fi，不会打断思路呀</speech>`,
        summary: '群聊命中触发词，简短回复 1 条音乐建议',
      },
    ]
    const pick = scenarios[Math.floor(Math.random() * scenarios.length)]
    const model = config.llm.models.find((m) => m.alias === config.actor.chatModel) ?? config.llm.models[0]
    const turnId = `turn_${Date.now().toString(16).slice(-6)}_${Math.random().toString(16).slice(2, 6)}`
    const nowShort = formatShortClock()
    const nowFull = formatClock()
    const ttft = 320 + Math.floor(Math.random() * 180)
    const duration = ttft + 640 + Math.floor(Math.random() * 480)

    const trace: TurnTrace = {
      id: `trace-${Date.now()}`,
      turnId,
      startedAt: nowShort,
      conversation: pick.conversation,
      triggerSummary: pick.trigger,
      modelAlias: model.alias,
      responseModel: model.modelId,
      provider: model.provider,
      status: 'ok',
      durationMs: duration,
      ttftMs: ttft,
      usage: { inputTokens: 840, outputTokens: 68, totalTokens: 908 },
      finishReason: 'stop',
      rawRequestPayload: {
        model: model.modelId,
        temperature: model.generation.temperature,
        max_tokens: model.generation.max_tokens,
        stream: true,
        messages: [
          {
            index: 0,
            role: 'system',
            positionTag: '@start',
            sources: ['System', 'Personality', 'Perception', 'XMLite'],
            content: '你正在运行于 Lunia 虚拟角色运行时中…',
            charCount: 810,
            estimatedTokens: 515,
          },
          {
            index: 1,
            role: 'user',
            positionTag: 'history',
            sources: ['history · live'],
            content: `—— ${nowShort} ——\n${pick.conversation}:\n  · ${pick.actorName}: ${pick.inputText}`,
            charCount: pick.inputText.length + 28,
            estimatedTokens: estimateTokens(pick.inputText) + 12,
            isHistory: true,
          },
        ],
      },
      llmOutputRaw: pick.raw,
      steps: [
        { id: `${turnId}-1`, phase: 'perception', label: '感知入库', summary: `收到 ${pick.actorName} 的消息并写入 HistoryStore`, latencyMs: 11, status: 'ok' },
        { id: `${turnId}-2`, phase: 'llm', label: 'LLM 流式调用', summary: `${model.modelId} 流式生成完成（TTFT ${ttft}ms）`, latencyMs: duration - 78, status: 'ok' },
        { id: `${turnId}-3`, phase: 'xmlite', label: 'XMLite 解析', summary: '成功提取语义标签，格式完整', latencyMs: 3, status: 'ok' },
        { id: `${turnId}-4`, phase: 'adapter', label: 'NapCat 发送', summary: `投递至 ${pick.conversation}`, latencyMs: 64, status: 'ok' },
      ],
    }

    const event: ActivityEvent = {
      id: `ev-${Date.now()}`,
      timestamp: nowShort,
      kind: 'chat.message',
      conversation: pick.conversation,
      actorName: pick.actorName,
      summary: pick.summary,
      detail: `由 ${model.modelId} 在 ${duration}ms 内完成响应。`,
      responded: true,
      turnId,
    }

    const logs: LogEntry[] = [
      { id: `l-${Date.now()}-1`, timestamp: nowFull, level: 'INFO', channel: 'perception', logger: 'lunia.actor.perception', message: `HISTORY appended kind=chat.message conversation="${pick.conversation}"`, turnId },
      { id: `l-${Date.now()}-2`, timestamp: nowFull, level: 'INFO', channel: 'llm', logger: 'lunia.llm.openai', message: `LLM COMPLETE provider=${model.provider} model=${model.modelId} tokens=908 elapsed=${(duration / 1000).toFixed(3)}s`, turnId },
    ]
    return { event, trace, logs }
  }

  createSimulatedError(config: LuniaConfig): { event: ActivityEvent; trace: TurnTrace; log: LogEntry } {
    const model = config.llm.models.find((m) => m.alias === config.actor.chatModel) ?? config.llm.models[0]
    const turnId = `turn_err_${Date.now().toString(16).slice(-5)}`
    const nowShort = formatShortClock()
    const nowFull = formatClock()

    const trace: TurnTrace = {
      id: `trace-err-${Date.now()}`,
      turnId,
      startedAt: nowShort,
      conversation: '私聊 · Mina',
      triggerSummary: '上游限流 429，请求安全中止',
      modelAlias: model.alias,
      responseModel: model.modelId,
      provider: model.provider,
      status: 'error',
      durationMs: 1420,
      ttftMs: 0,
      usage: { inputTokens: 0, outputTokens: 0, totalTokens: 0 },
      finishReason: 'error',
      rawRequestPayload: {
        model: model.modelId,
        temperature: model.generation.temperature,
        max_tokens: model.generation.max_tokens,
        stream: true,
        messages: [],
      },
      llmOutputRaw: '',
      steps: [
        { id: `${turnId}-1`, phase: 'perception', label: '感知入库', summary: '收到私聊消息并登记', latencyMs: 9, status: 'ok' },
        { id: `${turnId}-2`, phase: 'llm', label: 'LLM 流式调用', summary: '上游返回 HTTP 429 RateLimitError', latencyMs: 1411, status: 'error' },
      ],
      error: {
        code: 'LLM_RATE_LIMITED',
        type: 'RateLimitError',
        provider: model.provider,
        retryable: true,
        message: `429 Too Many Requests from provider=${model.provider} (retry-after: 8s)`,
        hint: '请稍后重试，或在配置中切换至 OpenRouter 备用路由。',
      },
    }

    const event: ActivityEvent = {
      id: `ev-err-${Date.now()}`,
      timestamp: nowShort,
      kind: 'chat.message',
      conversation: '私聊 · Mina',
      actorName: 'Mina',
      summary: '模型上游触发限流（HTTP 429），已保留原始消息未丢失',
      detail: '可在运行日志中查看错误上下文并切换备用模型。',
      responded: false,
      turnId,
    }

    const log: LogEntry = {
      id: `l-err-${Date.now()}`,
      timestamp: nowFull,
      level: 'ERROR',
      channel: 'error',
      logger: 'lunia.llm.openai',
      message: `上游限流失败 provider=${model.provider} status=429`,
      detail: '429 Too Many Requests (retry-after: 8s)',
      turnId,
    }

    return { event, trace, log }
  }
}

export const luniaService: LuniaApi = new LuniaMockService()
