import { createPinia, setActivePinia } from 'pinia'
import { TooltipProvider } from 'reka-ui'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { resolveLogsWebSocketUrl } from '@lunia/api-client'
import ActorContextSection from '@/features/config/ActorContextSection.vue'
import ApplicationSection from '@/features/config/ApplicationSection.vue'
import ContextPreviewPane from '@/features/prompts/ContextPreviewPane.vue'
import LogStreamView from '@/features/runtime/LogStreamView.vue'
import TurnInspectorPane from '@/features/runtime/TurnInspectorPane.vue'
import AppLeftNav from '@/layouts/AppLeftNav.vue'
import { formatIsoInTimezone, isValidIanaTimezone } from '@/lib/timezone'
import { luniaService } from '@/services/luniaService'
import {
  makeTurnKey,
  mapBackendRequestsToTrace,
  toBackendEditable,
  useWorkspaceStore,
} from '@/stores/workspaceStore'

describe('Lunia v0.2.1 freeze: context, timezone, persistent logs, honest token accounting & prompt restore', () => {
  const cleanups: Array<() => void> = []

  beforeEach(() => {
    setActivePinia(createPinia())
  })

  afterEach(() => {
    while (cleanups.length > 0) cleanups.pop()?.()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('validates actor.context, models.context_window, and independent application.display_timezone while hiding harness.max_turns from UI nav', async () => {
    expect(isValidIanaTimezone('UTC')).toBe(true)
    expect(isValidIanaTimezone('Asia/Shanghai')).toBe(true)
    expect(isValidIanaTimezone('Mars/Olympus')).toBe(false)

    // Independent formatting in UTC vs Asia/Shanghai (+08:00)
    expect(formatIsoInTimezone('2026-12-22T01:02:03.456Z', 'UTC', { includeMs: true })).toBe('01:02:03.456')
    expect(formatIsoInTimezone('2026-12-22T01:02:03.456Z', 'Asia/Shanghai', { includeMs: true })).toBe(
      '09:02:03.456',
    )

    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useWorkspaceStore()
    const boot = await luniaService.loadBootstrap()
    store.savedConfig = structuredClone(boot.config)
    store.draftConfig = structuredClone(boot.config)

    // Independent timezones serialize cleanly
    store.draftConfig.actor.context = {
      tokenBudget: 32768,
      trimTurns: 3,
      timeGapMinutes: 45,
      timezone: 'Asia/Tokyo',
    }
    store.draftConfig.application.displayTimezone = 'Asia/Shanghai'
    store.draftConfig.llm.models[0].contextWindow = 131072

    const editable = toBackendEditable(store.draftConfig)
    expect(editable.actor.context).toEqual({
      token_budget: 32768,
      trim_turns: 3,
      time_gap_minutes: 45,
      timezone: 'Asia/Tokyo',
    })
    expect(editable.application).toEqual({ display_timezone: 'Asia/Shanghai' })
    expect(editable.llm.models.chat.context_window).toBe(131072)
    expect(luniaService.validateConfig(store.draftConfig).valid).toBe(true)

    // Invalid IANA timezone and non-positive integers are rejected
    store.draftConfig.actor.context.timezone = 'Invalid/Zone'
    store.draftConfig.actor.context.tokenBudget = 0
    store.draftConfig.application.displayTimezone = 'Bad/Zone'
    store.draftConfig.llm.models[0].contextWindow = -100
    const bad = luniaService.validateConfig(store.draftConfig)
    expect(bad.valid).toBe(false)
    expect(bad.issues.some((i) => i.path === 'actor.context.timezone')).toBe(true)
    expect(bad.issues.some((i) => i.path === 'actor.context.token_budget')).toBe(true)
    expect(bad.issues.some((i) => i.path === 'application.display_timezone')).toBe(true)
    expect(bad.issues.some((i) => i.path === 'llm.models.chat.context_window')).toBe(true)

    // Mount AppLeftNav + ActorContextSection + ApplicationSection: verify old 运行限制 is hidden & new sections render
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/actor', component: { template: '<div />' } },
        { path: '/settings', component: { template: '<div />' } },
      ],
    })
    await router.push('/settings')
    await router.isReady()

    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(
      defineComponent({
        setup() {
          return () =>
            h(TooltipProvider, null, {
              default: () =>
                h('div', [
                  h(AppLeftNav, { section: 'settings' }),
                  h(ActorContextSection),
                  h(ApplicationSection),
                ]),
            })
        },
      }),
    )
    app.use(pinia)
    app.use(router)
    app.mount(host)
    cleanups.push(() => {
      app.unmount()
      host.remove()
    })
    await nextTick()

    expect(host.textContent).not.toContain('运行限制')
    expect(host.textContent).toContain('显示与服务')
    expect(host.querySelector('input[data-field-path="actor.context.token_budget"]')).not.toBeNull()
    expect(host.querySelector('input[data-field-path="actor.context.timezone"]')).not.toBeNull()
    expect(host.querySelector('input[data-field-path="application.display_timezone"]')).not.toBeNull()
  })

  it('preserves logs across runtime restarts, deduplicates incremental WS reconnects, surfaces eviction gaps, and builds cursor URL', async () => {
    expect(resolveLogsWebSocketUrl()).toMatch(/\/api\/v1\/ws\/logs$/)
    expect(resolveLogsWebSocketUrl({ after: 15, streamId: 'strm-1' })).toMatch(
      /\/api\/v1\/ws\/logs\?after=15&stream_id=strm-1$/,
    )

    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useWorkspaceStore()
    store.savedConfig = structuredClone((await luniaService.loadBootstrap()).config)
    store.savedConfig.application.displayTimezone = 'Asia/Shanghai'

    // 1. Initial history snapshot from runtime instance rt-1
    store.applyBackendLogFrame({
      type: 'history',
      stream_id: 'mgmt-stream-1',
      gap: false,
      cursor: 2,
      items: [
        {
          id: 1,
          timestamp: '2026-12-22T01:00:00.000Z',
          level: 'INFO',
          channel: 'runtime',
          logger: 'lunia.runtime',
          message: 'runtime 1 started',
          turn_id: null,
          runtime_id: 'rt-instance-1',
        },
        {
          id: 2,
          timestamp: '2026-12-22T01:00:05.000Z',
          level: 'INFO',
          channel: 'llm',
          logger: 'lunia.llm',
          message: 'turn 1 done',
          turn_id: 'turn-1',
          runtime_id: 'rt-instance-1',
        },
      ],
    })
    expect(store.logs).toHaveLength(2)
    expect(store.logCursor).toBe(2)
    expect(store.logGapDetected).toBe(false)

    // 2. Runtime restarts (new runtime_id rt-2) + transient reconnect sends overlapping id=2 and new id=3 with gap=false
    store.applyBackendLogFrame({
      type: 'history',
      stream_id: 'mgmt-stream-1',
      gap: false,
      cursor: 3,
      items: [
        {
          id: 2,
          timestamp: '2026-12-22T01:00:05.000Z',
          level: 'INFO',
          channel: 'llm',
          logger: 'lunia.llm',
          message: 'turn 1 done',
          turn_id: 'turn-1',
          runtime_id: 'rt-instance-1',
        },
        {
          id: 3,
          timestamp: '2026-12-22T01:01:00.000Z',
          level: 'INFO',
          channel: 'runtime',
          logger: 'lunia.runtime',
          message: 'runtime 2 started',
          turn_id: null,
          runtime_id: 'rt-instance-2',
        },
      ],
    })
    // Must NOT clear rt-1 logs and must NOT duplicate id=2
    expect(store.logs).toHaveLength(3)
    expect(store.logs.map((l) => l.seqId)).toEqual([1, 2, 3])
    expect(store.distinctLogRuntimeIds).toEqual(['rt-instance-1', 'rt-instance-2'])

    // 3. Subsequent live log frame with duplicate id=3 is ignored; id=4 appends
    store.applyBackendLogFrame({
      type: 'log',
      data: {
        id: 3,
        timestamp: '2026-12-22T01:01:00.000Z',
        level: 'INFO',
        channel: 'runtime',
        logger: 'lunia.runtime',
        message: 'runtime 2 started',
        turn_id: null,
        runtime_id: 'rt-instance-2',
      },
    })
    expect(store.logs).toHaveLength(3)

    // 4. Gap=true replaces snapshot and marks gap notice
    store.applyBackendLogFrame({
      type: 'history',
      stream_id: 'mgmt-stream-1',
      gap: true,
      cursor: 500,
      items: [
        {
          id: 499,
          timestamp: '2026-12-22T02:00:00.000Z',
          level: 'INFO',
          channel: 'runtime',
          logger: 'lunia.runtime',
          message: 'retained tail 1',
          turn_id: null,
          runtime_id: 'rt-instance-1',
        },
        {
          id: 500,
          timestamp: '2026-12-22T02:05:00.000Z',
          level: 'INFO',
          channel: 'runtime',
          logger: 'lunia.runtime',
          message: 'retained tail 2',
          turn_id: null,
          runtime_id: 'rt-instance-2',
        },
      ],
    })
    expect(store.logGapDetected).toBe(true)
    expect(store.logs.map((l) => l.seqId)).toEqual([499, 500])

    // Mount LogStreamView and confirm display timezone formatting (02:00 UTC -> 10:00 Asia/Shanghai)
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(
      defineComponent({
        setup() {
          return () => h(TooltipProvider, null, { default: () => h(LogStreamView) })
        },
      }),
    )
    app.use(pinia)
    app.mount(host)
    cleanups.push(() => {
      app.unmount()
      host.remove()
    })
    await nextTick()
    expect(host.textContent).toContain('Asia/Shanghai')
    expect(host.textContent).toContain('10:00:00.000')
    expect(host.textContent).toContain('10:05:00.000')
  })

  it('distinguishes reported, subtotal, estimated, and unknown turn token usage without mapping null to 0 and marks preview tokens as local estimates', async () => {
    // 1. Unknown usage -> NEVER 0
    const unknownTrace = mapBackendRequestsToTrace([
      {
        turn_id: 't-unk',
        request_id: 'r-unk',
        runtime_id: 'rt-1',
        step: 0,
        conversation: 'private:100',
        started_at: '2026-12-22T01:00:00Z',
        model: 'deepseek-chat',
        provider: 'deepseek',
        status: 'interrupted',
        duration_ms: 120,
        usage: null,
        estimate: null,
        usage_source: 'unknown',
        usage_complete: false,
        turn_usage: {
          kind: 'unknown',
          reported_tokens: null,
          estimated_total_tokens: null,
          complete: false,
          records_complete: true,
        },
        finish_reason: null,
        error: null,
        context: null,
        output: null,
        truncated: false,
      },
    ])!
    expect(unknownTrace.id).toBe(makeTurnKey('t-unk', 'rt-1'))
    expect(unknownTrace.usage.totalTokens).toBeNull()
    expect(unknownTrace.turnUsage?.kind).toBe('unknown')
    expect(unknownTrace.steps[0].usageLabel).toBe('用量未知')

    // 2. Partial subtotal + evicted records -> never claims full turn complete
    const subtotalTrace = mapBackendRequestsToTrace([
      {
        turn_id: 't-sub',
        request_id: 'r-1',
        runtime_id: 'rt-2',
        step: 0,
        conversation: 'group:200',
        started_at: '2026-12-22T01:05:00Z',
        model: 'deepseek-chat',
        provider: 'deepseek',
        status: 'interrupted',
        duration_ms: 200,
        usage: null,
        estimate: { input_tokens: 300, output_tokens: 40, total_tokens: 340 },
        usage_source: 'estimated',
        usage_complete: false,
        turn_usage: {
          kind: 'subtotal',
          reported_tokens: 510,
          estimated_total_tokens: 850,
          complete: false,
          records_complete: false,
        },
        finish_reason: null,
        error: null,
        context: 'ctx',
        output: '<perceive>#1</perceive>',
        truncated: false,
      },
      {
        turn_id: 't-sub',
        request_id: 'r-2',
        runtime_id: 'rt-2',
        step: 1,
        conversation: 'group:200',
        started_at: '2026-12-22T01:05:01Z',
        model: 'deepseek-chat',
        provider: 'deepseek',
        status: 'complete',
        duration_ms: 420,
        usage: { input_tokens: 450, output_tokens: 60, total_tokens: 510 },
        estimate: null,
        usage_source: 'reported',
        usage_complete: true,
        turn_usage: {
          kind: 'subtotal',
          reported_tokens: 510,
          estimated_total_tokens: 850,
          complete: false,
          records_complete: false,
        },
        finish_reason: 'stop',
        error: null,
        context: 'ctx2',
        output: '<speech>好的</speech>',
        truncated: false,
      },
    ])!
    expect(subtotalTrace.usage.totalTokens).toBeNull()
    expect(subtotalTrace.turnUsage?.kind).toBe('subtotal')
    expect(subtotalTrace.turnUsage?.recordsComplete).toBe(false)
    expect(subtotalTrace.steps[0].usageLabel).toContain('~340 tok')
    expect(subtotalTrace.steps[1].usageLabel).toContain('实报')

    // Render TurnInspectorPane with subtotalTrace and ContextPreviewPane -> verify honest labels
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useWorkspaceStore()
    const boot = await luniaService.loadBootstrap()
    store.prompts = boot.prompts
    store.traces = [subtotalTrace]
    store.selectedTraceId = subtotalTrace.id

    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(
      defineComponent({
        setup() {
          return () =>
            h(TooltipProvider, null, {
              default: () => h('div', [h(TurnInspectorPane), h(ContextPreviewPane)]),
            })
        },
      }),
    )
    app.use(pinia)
    app.mount(host)
    cleanups.push(() => {
      app.unmount()
      host.remove()
    })
    await nextTick()

    expect(host.querySelector('[data-turn-records-incomplete="true"]')).not.toBeNull()
    expect(host.textContent).toContain('已知小计 510 tok')
    expect(host.textContent).toContain('部分实报 · 不完整')
    expect(host.textContent).toContain('（估算）')
    expect(host.textContent).toContain('~')
  })
})
