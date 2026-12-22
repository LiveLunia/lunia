import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

vi.mock('@/config/runtimeMode', () => ({
  isMockMode: false,
  isOfficialMode: true,
  isMockDebugEnabled: false,
}))

import App from '@/App.vue'
import LoginView from '@/features/auth/LoginView.vue'
import { useAuthStore } from '@/stores/authStore'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useSystemStore } from '@/stores/systemStore'
import { useToastStore } from '@/stores/toastStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const FULL_CAPABILITIES = {
  auth: true,
  runtime_status: true,
  runtime_control: true,
  config_read: true,
  config_write: true,
  provider_test: true,
  prompts: true,
  secrets: true,
  studio: false,
  injection_edit: false,
  logs: true,
  turn_trace: true,
  plugins: false,
  workflow_execution: false,
  lab: false,
  benchmark: false,
}

const SAMPLE_CONFIG_SNAPSHOT = {
  revision: 'rev-1',
  config: {
    napcat: { adapter_id: 'main', url: 'ws://127.0.0.1:13799' },
    llm: {
      providers: { local: { base_url: 'http://127.0.0.1:9000/v1', enabled: true } },
      models: {
        chat: {
          provider: 'local',
          model_id: 'mock-model',
          generation: { temperature: null, max_tokens: null, reasoning_effort: null },
        },
      },
    },
    actor: {
      id: 'columbula',
      name: '小鸽子',
      chat_model: 'chat',
      response: { private_allowlist: ['10001'], group_trigger: 'lunia' },
    },
    harness: { max_turns: 20 },
  },
  secrets: {
    napcat: { configured: true, source: 'local', preview: 'nc-••••1234' },
    'llm:local': { configured: true, source: 'local', preview: 'sk-••••abcd' },
  },
  restart_required: false,
}

const SAMPLE_PROMPTS_SNAPSHOT = {
  revision: 'rev-1',
  prompts: {
    system: { content: 'sys', source: 'file' },
    personality: { content: 'pers', source: 'file' },
    perception: { content: 'perc', source: 'file' },
    xmlite: { content: 'xml', source: 'file' },
  },
  restart_required: false,
}

class FakeWebSocket {
  static CONNECTING = 0
  static OPEN = 1
  static CLOSING = 2
  static CLOSED = 3
  static instances: FakeWebSocket[] = []

  url: string
  readyState = FakeWebSocket.CONNECTING
  onopen: ((ev: Event) => void) | null = null
  onmessage: ((ev: MessageEvent) => void) | null = null
  onerror: ((ev: Event) => void) | null = null
  onclose: ((ev: CloseEvent) => void) | null = null
  closeCalls: number[] = []

  constructor(url: string) {
    this.url = url
    FakeWebSocket.instances.push(this)
  }

  emitOpen() {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.(new Event('open'))
  }

  emitMessage(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) } as MessageEvent)
  }

  emitClose(code = 1006) {
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.({ code } as CloseEvent)
  }

  close(code = 1000) {
    this.closeCalls.push(code)
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.({ code } as CloseEvent)
  }
}

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

async function flushMicrotasks(rounds = 32) {
  for (let i = 0; i < rounds; i++) {
    await Promise.resolve()
  }
  await nextTick()
}

function createPageTransition(type: 'pagehide' | 'pageshow', persisted: boolean): Event {
  const ev = new Event(type)
  Object.defineProperty(ev, 'persisted', { value: persisted })
  return ev
}

describe('Official-mode offline recovery, BFCache lifecycle, and install-mode help', () => {
  const cleanups: Array<() => void> = []

  beforeEach(() => {
    vi.useFakeTimers()
    FakeWebSocket.instances = []
    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket)
  })

  afterEach(() => {
    while (cleanups.length > 0) {
      cleanups.pop()?.()
    }
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  async function mountOfficialApp(state: {
    offline: boolean
    authenticated: boolean
    runtimePayload: Record<string, unknown>
    counts: Record<string, number>
  }) {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      state.counts[url] = (state.counts[url] ?? 0) + 1
      if (state.offline) {
        throw new TypeError('Failed to fetch')
      }
      if (url.endsWith('/system/health')) return jsonRes({ status: 'ok' })
      if (url.endsWith('/system/capabilities')) return jsonRes(FULL_CAPABILITIES)
      if (url.endsWith('/auth/session')) return jsonRes({ authenticated: state.authenticated })
      if (url.endsWith('/runtime/status')) {
        if (!state.authenticated) return jsonRes({ code: 'unauthorized', message: '未登录' }, 401)
        return jsonRes(state.runtimePayload)
      }
      if (url.endsWith('/runtime/start')) {
        state.runtimePayload = { ...state.runtimePayload, status: 'starting', error: null }
        return jsonRes(state.runtimePayload)
      }
      if (url.endsWith('/runtime/stop')) {
        state.runtimePayload = { ...state.runtimePayload, status: 'stopping' }
        return jsonRes(state.runtimePayload)
      }
      if (url.endsWith('/runtime/abort')) {
        state.runtimePayload = { ...state.runtimePayload, status: 'stopped', uptime_seconds: 0 }
        return jsonRes(state.runtimePayload)
      }
      if (url.endsWith('/runtime/restart')) {
        state.runtimePayload = { ...state.runtimePayload, status: 'stopping' }
        return jsonRes(state.runtimePayload)
      }
      if (url.endsWith('/config')) return jsonRes(SAMPLE_CONFIG_SNAPSHOT)
      if (url.endsWith('/prompts')) return jsonRes(SAMPLE_PROMPTS_SNAPSHOT)
      if (url.endsWith('/turns')) return jsonRes([])
      return jsonRes({}, 200)
    })
    vi.stubGlobal('fetch', fetchMock)

    const pinia = createPinia()
    setActivePinia(pinia)
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/actor', name: 'actor', component: { template: '<div>actor</div>' }, meta: { section: 'actor' } },
        { path: '/models', name: 'models', component: { template: '<div>models</div>' }, meta: { section: 'models' } },
        { path: '/login', name: 'login', component: LoginView },
      ],
    })
    await router.push('/actor')
    await router.isReady()

    const system = useSystemStore()
    const auth = useAuthStore()
    const runtime = useRuntimeStore()
    const workspace = useWorkspaceStore()

    await system.probe()
    await auth.verifySession()

    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(App)
    app.use(pinia)
    app.use(router)
    app.mount(host)
    await flushMicrotasks()

    cleanups.push(() => {
      app.unmount()
      host.remove()
    })

    return { system, auth, runtime, workspace, router, host, fetchMock }
  }

  it('recovers automatically from network offline without page refresh, avoids polling storm, and preserves unsaved edits', async () => {
    const state: {
      offline: boolean
      authenticated: boolean
      runtimePayload: Record<string, unknown>
      counts: Record<string, number>
    } = {
      offline: false,
      authenticated: true,
      runtimePayload: {
        status: 'running',
        actor: { name: '小鸽子' },
        uptime_seconds: 42,
        platforms: [{ name: 'NapCat', connected: false }],
        active_chat_model: 'mock-model',
        error: null,
      },
      counts: {},
    }
    const { system, auth, runtime, workspace } = await mountOfficialApp(state)

    expect(system.managementStatus).toBe('connected')
    expect(runtime.status).toBe('running')
    expect(runtime.platforms[0].connected).toBe(false) // Distinguishes platform disconnect from service offline
    expect(FakeWebSocket.instances).toHaveLength(1)
    FakeWebSocket.instances[0].emitOpen()

    // Create unsaved edits in both config and prompts
    workspace.draftConfig!.actor.name = '未保存的新名字'
    workspace.updatePromptContent('personality', '未保存的人格草稿')
    expect(workspace.configDirty).toBe(true)
    expect(workspace.dirtyPromptIds.has('personality')).toBe(true)

    // Go offline: next 5s runtime poll fails with network error -> marks unreachable & pauses 5s runtime polling
    state.offline = true
    await vi.advanceTimersByTimeAsync(5000)
    await flushMicrotasks()
    expect(system.managementStatus).toBe('unreachable')
    expect(auth.isAuthenticated).toBe(true) // Does NOT confuse offline with auth expiry
    expect(workspace.draftConfig!.actor.name).toBe('未保存的新名字')
    expect(workspace.prompts.find((p) => p.id === 'personality')?.content).toBe('未保存的人格草稿')

    // Prolonged outage (60s): bounded backoff (2s, 4s, 8s, 15s, 30s) avoids high-frequency request storm
    const healthBeforeOutage = state.counts['/api/v1/system/health'] ?? 0
    const statusBeforeOutage = state.counts['/api/v1/runtime/status'] ?? 0
    await vi.advanceTimersByTimeAsync(60000)
    await flushMicrotasks()
    const healthDuringOutage = (state.counts['/api/v1/system/health'] ?? 0) - healthBeforeOutage
    const statusDuringOutage = (state.counts['/api/v1/runtime/status'] ?? 0) - statusBeforeOutage
    expect(healthDuringOutage).toBeLessThanOrEqual(6)
    expect(statusDuringOutage).toBe(0) // Runtime steady poll stays paused while unreachable

    // Network comes back online; role is stopped (distinct from service offline)
    state.offline = false
    state.runtimePayload = {
      status: 'stopped',
      actor: null,
      uptime_seconds: 0,
      platforms: [],
      active_chat_model: null,
      error: null,
    }
    FakeWebSocket.instances[0].emitClose(1006)
    window.dispatchEvent(new Event('online'))
    await flushMicrotasks()

    expect(system.managementStatus).toBe('connected')
    expect(runtime.status).toBe('stopped')
    expect(FakeWebSocket.instances).toHaveLength(2) // Exactly one reconnected WS
    FakeWebSocket.instances[1].emitOpen()
    // Unsaved edits remain intact after automatic recovery
    expect(workspace.draftConfig!.actor.name).toBe('未保存的新名字')
    expect(workspace.prompts.find((p) => p.id === 'personality')?.content).toBe('未保存的人格草稿')

    // Verify WS activity alone also heals stale unreachable status
    system.markUnreachable('暂不可达')
    expect(system.managementStatus).toBe('unreachable')
    FakeWebSocket.instances[1].emitMessage({ type: 'history', items: [] })
    await flushMicrotasks()
    expect(system.managementStatus).toBe('connected')
  })

  it('cleans up on pagehide, restores session/polling/WS on BFCache pageshow without clobbering drafts or duplicating subscriptions, and redirects when session expired', async () => {
    const state = {
      offline: false,
      authenticated: true,
      runtimePayload: {
        status: 'running',
        actor: { name: '小鸽子' },
        uptime_seconds: 100,
        platforms: [{ name: 'NapCat', connected: true }],
        active_chat_model: 'mock-model',
        error: null,
      },
      counts: {} as Record<string, number>,
    }
    const { system, auth, runtime, workspace, router } = await mountOfficialApp(state)
    expect(FakeWebSocket.instances).toHaveLength(1)
    FakeWebSocket.instances[0].emitOpen()

    // Unsaved drafts before leaving into BFCache
    workspace.draftConfig!.actor.name = 'BFCache草稿'
    workspace.updatePromptContent('system', 'BFCache系统提示词草稿')

    // Repeat Back/Forward BFCache cycle 3 times
    for (let cycle = 0; cycle < 3; cycle++) {
      const activeWs = FakeWebSocket.instances.at(-1)!
      window.dispatchEvent(createPageTransition('pagehide', true))
      expect(activeWs.closeCalls).toContain(1000)
      expect(workspace.logStreamStatus).toBe('idle')

      // While hidden, no runtime polls should fire
      const pollsWhileHiddenBefore = state.counts['/api/v1/runtime/status'] ?? 0
      await vi.advanceTimersByTimeAsync(10000)
      expect(state.counts['/api/v1/runtime/status']).toBe(pollsWhileHiddenBefore)

      // Non-persisted pageshow must be ignored
      const sessionBeforeNonPersisted = state.counts['/api/v1/auth/session'] ?? 0
      window.dispatchEvent(createPageTransition('pageshow', false))
      await flushMicrotasks()
      expect(state.counts['/api/v1/auth/session']).toBe(sessionBeforeNonPersisted)

      // Persisted BFCache restore re-verifies session, reconnects exactly 1 WS, resumes polling, keeps drafts
      window.dispatchEvent(createPageTransition('pageshow', true))
      await flushMicrotasks()
      expect(FakeWebSocket.instances).toHaveLength(cycle + 2)
      FakeWebSocket.instances.at(-1)!.emitOpen()
      // Deferred close event from the pre-BFCache socket must not overwrite new stream state or spawn a duplicate
      activeWs.emitClose(1000)
      await vi.advanceTimersByTimeAsync(2000)
      await flushMicrotasks()
      expect(workspace.logStreamStatus).toBe('connected')
      expect(FakeWebSocket.instances).toHaveLength(cycle + 2)
      expect(system.managementStatus).toBe('connected')
      expect(workspace.draftConfig!.actor.name).toBe('BFCache草稿')
      expect(workspace.prompts.find((p) => p.id === 'system')?.content).toBe('BFCache系统提示词草稿')
    }

    // Confirm single-slot polling (only 1 runtime/status request per 5s tick, no duplicates)
    const pollsBeforeTick = state.counts['/api/v1/runtime/status'] ?? 0
    await vi.advanceTimersByTimeAsync(5000)
    await flushMicrotasks()
    expect((state.counts['/api/v1/runtime/status'] ?? 0) - pollsBeforeTick).toBe(1)

    // BFCache restore after session revocation redirects cleanly to /login (distinguished from service offline)
    window.dispatchEvent(createPageTransition('pagehide', true))
    state.authenticated = false
    window.dispatchEvent(createPageTransition('pageshow', true))
    await flushMicrotasks(64)

    expect(system.managementStatus).toBe('connected')
    expect(auth.isAuthenticated).toBe(false)
    expect(runtime.status).toBe('unavailable')
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('displays installed-mode reset-password command and custom Home guidance on LoginView', async () => {
    const state = {
      offline: false,
      authenticated: false,
      runtimePayload: { status: 'stopped', actor: null, uptime_seconds: 0, platforms: [], active_chat_model: null, error: null },
      counts: {} as Record<string, number>,
    }
    const { router, host } = await mountOfficialApp(state)
    await router.push('/login')
    await flushMicrotasks()

    const helpBtn = host.querySelector<HTMLButtonElement>('button[aria-label="首次获取密码或忘记密码"]')
    expect(helpBtn).not.toBeNull()
    helpBtn!.click()
    await vi.advanceTimersByTimeAsync(50)
    await flushMicrotasks(8)

    const text = document.body.textContent ?? ''
    expect(text).toContain('lunia reset-password')
    expect(text).not.toContain('uv run lunia reset-password')
    expect(text).toContain('--home')
    expect(text).toContain('LUNIA_HOME')
  })

  it('reports real process and terminal states for official-mode runtime start/fail/restart without mistaking HTTP acceptance for started', async () => {
    const state: {
      offline: boolean
      authenticated: boolean
      runtimePayload: Record<string, unknown>
      counts: Record<string, number>
    } = {
      offline: false,
      authenticated: true,
      runtimePayload: {
        status: 'stopped',
        actor: null,
        uptime_seconds: 0,
        platforms: [],
        active_chat_model: null,
        error: null,
      },
      counts: {},
    }
    const { runtime, workspace } = await mountOfficialApp(state)
    const toast = useToastStore()
    workspace.restartRequired = true

    // 1. Start accepted -> returns `starting` (must NOT claim started yet)
    await runtime.control('start')
    expect(runtime.status).toBe('starting')
    expect(toast.items.some((t) => t.title === '正在启动角色…')).toBe(true)
    expect(toast.items.some((t) => t.title === '角色已启动')).toBe(false)
    expect(workspace.restartRequired).toBe(true)

    // 2. Subsequent fast poll settles into `running` -> emits terminal started toast & clears restartRequired
    state.runtimePayload = {
      status: 'running',
      actor: { name: 'Lunia' },
      uptime_seconds: 1,
      platforms: [{ name: 'QQ · NapCat', connected: true }],
      active_chat_model: 'mock-model',
      error: null,
    }
    await vi.advanceTimersByTimeAsync(850)
    await flushMicrotasks()
    expect(runtime.status).toBe('running')
    expect(toast.items.some((t) => t.title === '角色已启动')).toBe(true)
    expect(workspace.restartRequired).toBe(false)

    // 3. Restart accepted (`stopping` -> `failed`) emits explicit restart failure toast
    workspace.restartRequired = true
    await runtime.control('restart')
    expect(runtime.status).toBe('stopping')
    expect(toast.items.some((t) => t.title === '正在重启角色…')).toBe(true)

    state.runtimePayload = {
      status: 'failed',
      actor: null,
      uptime_seconds: 0,
      platforms: [],
      active_chat_model: null,
      error: 'NapCat handshake refused',
    }
    await vi.advanceTimersByTimeAsync(850)
    await flushMicrotasks()
    expect(runtime.status).toBe('failed')
    expect(toast.items.some((t) => t.title === '角色重启失败' && t.detail === 'NapCat handshake refused')).toBe(true)
    expect(workspace.restartRequired).toBe(true)
  })
})
