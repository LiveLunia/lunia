import { afterEach, describe, expect, it, vi } from 'vitest'
import { setUnauthorizedHandler } from '@lunia/api-client'
import { highlightJson, highlightXmlite } from '@/lib/syntaxHighlight'
import { computeLineDiff, estimateTokens, formatReadableLlmOutput } from '@/lib/utils'
import { MOCK_AUTH_DEFAULTS } from '@/mocks/authData'
import { MockAuthService, RealAuthService } from '@/services/authService'
import { luniaService } from '@/services/luniaService'
import { pluginService } from '@/services/pluginService'
import {
  fromBackendConfigSnapshot,
  mapBackendLogItem,
  mapBackendRequestsToTrace,
  toBackendEditable,
} from '@/stores/workspaceStore'

describe('LuniaMockService & bidirectional YAML config engine', () => {
  it('serializes and round-trips section YAML snippets with true bidirectional consistency', async () => {
    const boot = await luniaService.loadBootstrap()
    const snippet = luniaService.sectionToYaml(boot.config, 'providers')
    expect(snippet).toContain('deepseek:')
    expect(snippet).toContain('https://api.deepseek.com')

    const updatedSnippet = snippet.replace('https://api.deepseek.com', 'https://api.deepseek.com/v2')
    const merged = luniaService.applySectionYaml(boot.config, 'providers', updatedSnippet)
    expect(merged.error).toBeUndefined()
    expect(merged.config).not.toBeNull()
    expect(merged.config?.llm.providers.find((p) => p.id === 'deepseek')?.baseUrl).toBe(
      'https://api.deepseek.com/v2',
    )
    // Preserves non-YAML UI metadata (display name & masked key) across round-trips
    expect(merged.config?.llm.providers.find((p) => p.id === 'deepseek')?.apiKeyMasked).toBe(
      'sk-••••9f2a',
    )
  })

  it('rejects malformed YAML snippets with line-numbered parse feedback', async () => {
    const boot = await luniaService.loadBootstrap()
    const bad = luniaService.applySectionYaml(boot.config, 'providers', 'providers:\n  deepseek: [unclosed')
    expect(bad.config).toBeNull()
    expect(bad.error).toMatch(/第 \d+ 行/)
  })

  it('supports single-provider in-place YAML bidirectional sync without polluting config on error', async () => {
    const boot = await luniaService.loadBootstrap()
    const snippet = luniaService.providerToYaml(boot.config, 'deepseek')
    expect(snippet).toContain('deepseek:')
    expect(snippet).toContain('base_url: https://api.deepseek.com')
    expect(snippet).not.toContain('openrouter:')

    const updated = snippet.replace('https://api.deepseek.com', 'https://api.deepseek.com/v3')
    const ok = luniaService.applyProviderYaml(boot.config, 'deepseek', updated)
    expect(ok.error).toBeUndefined()
    expect(ok.config?.llm.providers.find((p) => p.id === 'deepseek')?.baseUrl).toBe(
      'https://api.deepseek.com/v3',
    )
    expect(ok.config?.llm.providers).toHaveLength(boot.config.llm.providers.length)

    // Invalid YAML does not mutate previous config and returns clear error
    const bad = luniaService.applyProviderYaml(boot.config, 'deepseek', 'deepseek:\n  base_url: [broken')
    expect(bad.config).toBeNull()
    expect(bad.error).toMatch(/第 \d+ 行/)
    expect(boot.config.llm.providers.find((p) => p.id === 'deepseek')?.baseUrl).toBe(
      'https://api.deepseek.com',
    )
  })

  it('validates config errors with accurate YAML line mapping', async () => {
    const boot = await luniaService.loadBootstrap()
    boot.config.llm.providers[0].baseUrl = 'invalid-url'
    boot.config.llm.models[0].generation.temperature = 3.5

    const yaml = luniaService.configToYaml(boot.config)
    const result = luniaService.validateConfig(boot.config, yaml)
    expect(result.valid).toBe(false)

    const urlIssue = result.issues.find((i) => i.path === 'llm.providers.deepseek.base_url')
    expect(urlIssue?.severity).toBe('error')
    expect(urlIssue?.line).toBeGreaterThan(1)

    const tempIssue = result.issues.find((i) => i.path === 'llm.models.chat.generation.temperature')
    expect(tempIssue?.severity).toBe('error')
    expect(tempIssue?.line).toBeGreaterThan(1)
  })

  it('formats valid YAML and rejects syntax errors gracefully', async () => {
    const boot = await luniaService.loadBootstrap()
    const messy = 'napcat:\n    url: ws://127.0.0.1:13799\n'
    const formatted = luniaService.formatYaml(messy)
    expect(formatted.formatted).toContain('# Lunia 运行时配置 · config.yaml')
    expect(formatted.formatted).toContain('  url: ws://127.0.0.1:13799')

    const failed = luniaService.formatYaml('napcat:\n  url: [broken')
    expect(failed.formatted).toBeNull()
    expect(failed.error).toMatch(/第 \d+ 行/)

    const fullYaml = luniaService.configToYaml(boot.config)
    expect(luniaService.findYamlLine(fullYaml, 'actor')).toBeGreaterThan(10)
  })

  it('assembles prompts with dynamic runtime image/observing flags and enabled injections', async () => {
    const boot = await luniaService.loadBootstrap()
    const withMedia = luniaService.assemblePromptPreview(boot.prompts, boot.injections, {
      hasImages: true,
      observing: true,
    })
    const sysMsg = withMedia.messages[0]
    expect(sysMsg.role).toBe('system')
    expect(sysMsg.sources).toContain('System')
    expect(sysMsg.sources).toContain('Personality')
    expect(sysMsg.sources).toContain('XMLite')
    expect(sysMsg.sources).toContain('perceive')
    expect(sysMsg.sources).toContain('observation')
    expect(sysMsg.content).toContain('[本次可用：perceive]')
    expect(sysMsg.content).toContain('[本次可用：observation]')
    expect(sysMsg.segments?.map((s) => s.source)).toEqual(sysMsg.sources)
    expect(withMedia.totalTokens).toBeGreaterThan(300)
  })
})

describe('Pure text & diff utilities', () => {
  it('computes accurate line diffs for added and removed lines', () => {
    const diff = computeLineDiff('a\nb\nc', 'a\nb2\nc\nd')
    expect(diff.filter((d) => d.type === 'remove')).toHaveLength(1)
    expect(diff.filter((d) => d.type === 'add')).toHaveLength(2)
    expect(diff.filter((d) => d.type === 'same')).toHaveLength(2)
  })

  it('extracts readable XMLite blocks and strips JSON wrapper when present', () => {
    const rawJson = JSON.stringify({
      choices: [
        {
          message: {
            content: '<intent>打招呼</intent><speech>晚上好呀</speech><pokeself/>',
          },
        },
      ],
    })
    const blocks = formatReadableLlmOutput(rawJson)
    expect(blocks.map((b) => b.kind)).toEqual(['intent', 'speech', 'poke'])
    expect(blocks[1].content).toBe('晚上好呀')
    expect(estimateTokens('小鸽子今天很开心')).toBeGreaterThan(0)
  })

  it('highlights XMLite and JSON losslessly while preserving exact whitespace and newlines', () => {
    const sample = `<intent>查看图片</intent>\n<perceive>#1</perceive>\n--- [continuation step=1] ---\n<speech tone="warm">晚安呀</speech>`
    const xmlTokens = highlightXmlite(sample)
    expect(xmlTokens.map((t) => t.text).join('')).toBe(sample)
    expect(xmlTokens.some((t) => t.kind === 'tag' && t.text === 'intent')).toBe(true)
    expect(xmlTokens.some((t) => t.kind === 'number' && t.text === '#1')).toBe(true)
    expect(xmlTokens.some((t) => t.kind === 'comment')).toBe(true)
    expect(xmlTokens.some((t) => t.kind === 'attr' && t.text === 'tone')).toBe(true)
    expect(xmlTokens.some((t) => t.kind === 'string' && t.text === '"warm"')).toBe(true)

    const jsonSample = JSON.stringify({ model: 'deepseek-chat', stream: true, tokens: 938 }, null, 2)
    const jsonTokens = highlightJson(jsonSample)
    expect(jsonTokens.map((t) => t.text).join('')).toBe(jsonSample)
    expect(jsonTokens.some((t) => t.kind === 'attr' && t.text === '"model"')).toBe(true)
    expect(jsonTokens.some((t) => t.kind === 'number' && t.text === '938')).toBe(true)
  })
})

describe('Single-password AuthService, M3 Config projection & PluginService', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    setUnauthorizedHandler(null)
  })

  it('validates single-password login and changePassword in MockAuthService', async () => {
    const mockAuth = new MockAuthService()
    const empty = await mockAuth.login({ password: '', remember: false })
    expect(empty.ok).toBe(false)
    expect(empty.field).toBe('password')

    const wrong = await mockAuth.login({ password: 'wrong-password', remember: false })
    expect(wrong.ok).toBe(false)
    expect(wrong.field).toBe('password')

    const ok = await mockAuth.login({
      password: MOCK_AUTH_DEFAULTS.validPassword,
      remember: true,
    })
    expect(ok.ok).toBe(true)
    expect(ok.session?.authenticated).toBe(true)

    const changed = await mockAuth.changePassword({
      currentPassword: MOCK_AUTH_DEFAULTS.validPassword,
      newPassword: 'new-strong-password',
    })
    expect(changed.ok).toBe(true)
    expect((await mockAuth.restoreSession()).authenticated).toBe(false)

    const loginNew = await mockAuth.login({ password: 'new-strong-password', remember: false })
    expect(loginNew.ok).toBe(true)
    await mockAuth.logout()
    expect((await mockAuth.restoreSession()).authenticated).toBe(false)
  })

  it('matches M1 RealAuthService HTTP contract and invokes global 401 handler safely', async () => {
    const fetchMock = vi.fn<typeof fetch>()
    vi.stubGlobal('fetch', fetchMock)
    const onUnauthorized = vi.fn()
    setUnauthorizedHandler(onUnauthorized)

    const realAuth = new RealAuthService()

    // 1. Login wrong password (401 invalid_password) MUST NOT trigger global session-expired redirect
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ code: 'invalid_password', message: '管理密码错误' }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      }),
    )
    const badLogin = await realAuth.login({ password: 'wrong', remember: false })
    expect(badLogin.ok).toBe(false)
    expect(badLogin.field).toBe('password')
    expect(onUnauthorized).not.toHaveBeenCalled()

    // 2. Login rate limit (429)
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ code: 'rate_limited', message: '请求过于频繁，请稍后重试' }), {
        status: 429,
        headers: { 'content-type': 'application/json' },
      }),
    )
    const limited = await realAuth.login({ password: 'wrong', remember: false })
    expect(limited.ok).toBe(false)
    expect(limited.code).toBe('rate_limited')

    // 3. Logout sends JSON {} and accepts 204 No Content
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }))
    await realAuth.logout()
    const [logoutUrl, logoutInit] = fetchMock.mock.calls[2]
    expect(logoutUrl).toBe('/api/v1/auth/logout')
    expect(logoutInit?.method).toBe('POST')
    expect(logoutInit?.body).toBe('{}')
    expect(logoutInit?.credentials).toBe('same-origin')
  })

  it('maps M3 Editable projection strictly without leaking extra fields or secrets and blocks disabled provider references', async () => {
    const boot = await luniaService.loadBootstrap()
    const editable = toBackendEditable(boot.config)

    // Exact strict schema keys (extra="forbid" on backend)
    expect(Object.keys(editable).sort()).toEqual(['actor', 'application', 'harness', 'llm', 'napcat'])
    expect(Object.keys(editable.napcat).sort()).toEqual(['account_id', 'adapter_id', 'event_filter', 'url'])
    expect(Object.keys(editable.actor).sort()).toEqual(['chat_model', 'context', 'id', 'name', 'policy', 'response'])
    expect(Object.keys(editable.application ?? {}).sort()).toEqual(['display_timezone'])
    expect(Object.keys(editable.llm.providers.deepseek).sort()).toEqual(['base_url', 'enabled'])
    expect(Number.isInteger(editable.harness?.max_turns)).toBe(true)

    // Snapshot mapping preserves masked secret previews without raw secret values
    const mapped = fromBackendConfigSnapshot({
      revision: 'rev-1',
      config: editable,
      secrets: {
        napcat: { configured: true, source: 'local', preview: 'nc_••••1234' },
        'llm:deepseek': { configured: true, source: 'environment', preview: 'sk-••••9999' },
      },
      restart_required: false,
    })
    expect(mapped.napcat.tokenMasked).toBe('nc_••••1234')
    expect(mapped.napcat.secretSource).toBe('local')
    expect(mapped.llm.providers[0].secretSource).toBe('environment')
    expect(mapped.llm.providers[0].apiKeyMasked).toBe('sk-••••9999')

    // Disabling a provider still referenced by a model produces a clear validation error
    mapped.llm.providers[0].enabled = false
    const check = luniaService.validateConfig(mapped)
    expect(check.valid).toBe(false)
    expect(check.issues.some((i) => i.severity === 'error' && i.message.includes('已禁用'))).toBe(true)
  })

  it('maps M4 backend log items and request traces cleanly including privacy-redacted context', () => {
    const log = mapBackendLogItem({
      id: 42,
      timestamp: '2026-12-20T18:45:12.345Z',
      level: 'WARNING',
      channel: 'llm',
      logger: 'lunia.llm.openai',
      message: 'retry attempt 1',
      turn_id: 'turn_abc123',
    })
    expect(log.id).toBe('log-42')
    expect(log.level).toBe('WARN')
    expect(log.channel).toBe('llm')
    expect(log.turnId).toBe('turn_abc123')

    const trace = mapBackendRequestsToTrace([
      {
        turn_id: 'turn_abc123',
        request_id: 'req_1',
        conversation: '[QQ][私聊] Tlipoca',
        started_at: '2026-12-20T18:45:12.000Z',
        model: 'deepseek-chat',
        provider: 'deepseek',
        status: 'interrupted',
        duration_ms: 300,
        usage: { input_tokens: 200, output_tokens: 20, total_tokens: 220 },
        finish_reason: null,
        error: null,
        context: null,
        output: '<perceive>#1</perceive>',
        truncated: false,
      },
      {
        turn_id: 'turn_abc123',
        request_id: 'req_2',
        conversation: '[QQ][私聊] Tlipoca',
        started_at: '2026-12-20T18:45:13.000Z',
        model: 'deepseek-chat',
        provider: 'deepseek',
        status: 'complete',
        duration_ms: 520,
        usage: { input_tokens: 400, output_tokens: 60, total_tokens: 460 },
        finish_reason: 'stop',
        error: null,
        context: null,
        output: '<speech>你好呀</speech>',
        truncated: true,
      },
    ])
    expect(trace).not.toBeNull()
    expect(trace?.status).toBe('ok')
    expect(trace?.error).toBeUndefined()
    expect(trace?.steps.every((s) => s.status === 'ok')).toBe(true)
    expect(trace?.usage.totalTokens).toBe(680)
    expect(trace?.rawRequestPayload.messages[1].content).toContain('日志隐私开关')
    expect(trace?.rawRequestPayload.messages[1].sources).toContain('已截断')

    const failedTrace = mapBackendRequestsToTrace([
      {
        turn_id: 'turn_err1',
        request_id: 'req_err',
        conversation: 'private:10001',
        started_at: '2026-12-20T18:46:00.000Z',
        model: 'deepseek-chat',
        provider: 'deepseek',
        status: 'timeout',
        duration_ms: 10000,
        usage: null,
        finish_reason: null,
        error: 'APITimeoutError',
        context: null,
        output: null,
        truncated: false,
      },
    ])
    expect(failedTrace?.status).toBe('error')
    expect(failedTrace?.error?.code).toBe('TIMEOUT')
    expect(failedTrace?.steps[0].status).toBe('error')
  })

  it('lists workflow and code plugins and validates YAML configuration edits', async () => {
    const list = await pluginService.listPlugins()
    expect(list.some((p) => p.kind === 'workflow')).toBe(true)
    expect(list.some((p) => p.kind === 'code')).toBe(true)

    const validCfg = await pluginService.savePluginConfig(list[0].id, 'priority: 80\npolicy: exclusive\n')
    expect(validCfg.ok).toBe(true)

    const badCfg = await pluginService.savePluginConfig(list[0].id, 'priority: [broken')
    expect(badCfg.ok).toBe(false)
    expect(badCfg.error).toMatch(/第 \d+ 行/)
  })
})
