import { TooltipProvider } from 'reka-ui'
import { createPinia, setActivePinia } from 'pinia'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { LInput, LSearchInput } from '@lunia/ui'
import LoginView from '@/features/auth/LoginView.vue'
import AppLeftNav from '@/layouts/AppLeftNav.vue'
import AppShell from '@/layouts/AppShell.vue'
import { useAuthStore } from '@/stores/authStore'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useSystemStore } from '@/stores/systemStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'

type MqlEntry = {
  query: string
  matches: boolean
  listeners: Set<(e: MediaQueryListEvent) => void>
}

function installResponsiveMatchMedia(initialWidth: number) {
  let width = initialWidth
  const entries: MqlEntry[] = []

  const evalQuery = (query: string, w: number) => {
    const min = query.match(/min-width:\s*(\d+)px/)
    if (min) return w >= Number(min[1])
    const max = query.match(/max-width:\s*(\d+)px/)
    if (max) return w <= Number(max[1])
    return false
  }

  Object.defineProperty(window, 'innerWidth', {
    configurable: true,
    writable: true,
    value: initialWidth,
  })

  vi.stubGlobal('matchMedia', (query: string) => {
    const entry: MqlEntry = {
      query,
      matches: evalQuery(query, width),
      listeners: new Set(),
    }
    entries.push(entry)
    return {
      get matches() {
        return entry.matches
      },
      media: query,
      onchange: null,
      addEventListener: (_: string, cb: (e: MediaQueryListEvent) => void) => entry.listeners.add(cb),
      removeEventListener: (_: string, cb: (e: MediaQueryListEvent) => void) => entry.listeners.delete(cb),
      addListener: (cb: (e: MediaQueryListEvent) => void) => entry.listeners.add(cb),
      removeListener: (cb: (e: MediaQueryListEvent) => void) => entry.listeners.delete(cb),
      dispatchEvent: () => true,
    } as unknown as MediaQueryList
  })

  return {
    resize(nextWidth: number) {
      width = nextWidth
      Object.defineProperty(window, 'innerWidth', {
        configurable: true,
        writable: true,
        value: nextWidth,
      })
      for (const entry of entries) {
        const nextMatches = evalQuery(entry.query, nextWidth)
        if (nextMatches !== entry.matches) {
          entry.matches = nextMatches
          const ev = { matches: nextMatches, media: entry.query } as MediaQueryListEvent
          for (const cb of entry.listeners) cb(ev)
        }
      }
    },
  }
}

describe('v0.2.x WebUI polish regressions', () => {
  const cleanups: Array<() => void> = []

  beforeEach(() => {
    setActivePinia(createPinia())
  })

  afterEach(() => {
    while (cleanups.length > 0) cleanups.pop()?.()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('suppresses native duplicate chrome on LSearchInput and LInput while keeping single custom controls', async () => {
    const host = document.createElement('div')
    document.body.appendChild(host)
    const searchVal = ref('EventBus')
    const pwdVal = ref('secret123')

    const app = createApp(
      defineComponent({
        setup() {
          return () =>
            h('div', [
              h(LSearchInput, {
                modelValue: searchVal.value,
                'onUpdate:modelValue': (v: string) => (searchVal.value = v),
                ariaLabel: '过滤日志',
              }),
              h(LInput, {
                modelValue: pwdVal.value,
                'onUpdate:modelValue': (v: string | number) => (pwdVal.value = String(v)),
                type: 'password',
              }),
            ])
        },
      }),
    )
    app.mount(host)
    cleanups.push(() => {
      app.unmount()
      host.remove()
    })
    await nextTick()

    const searchInput = host.querySelector<HTMLInputElement>('input[type="search"]')!
    expect(searchInput.classList.contains('lunia-search-input')).toBe(true)
    const clearButtons = host.querySelectorAll('button[aria-label="清空搜索"]')
    expect(clearButtons).toHaveLength(1)
    ;(clearButtons[0] as HTMLButtonElement).click()
    await nextTick()
    expect(searchVal.value).toBe('')
    expect(host.querySelectorAll('button[aria-label="清空搜索"]')).toHaveLength(0)

    const pwdInput = host.querySelector<HTMLInputElement>('input[type="password"]')!
    expect(pwdInput.classList.contains('lunia-input')).toBe(true)

    // LoginView keeps a single custom reveal button wired to LInput
    const loginHost = document.createElement('div')
    document.body.appendChild(loginHost)
    const pinia = createPinia()
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/login', name: 'login', component: LoginView },
        { path: '/actor', name: 'actor', component: { template: '<div />' } },
      ],
    })
    await router.push('/login')
    await router.isReady()
    const loginApp = createApp(
      defineComponent({
        setup() {
          return () => h(TooltipProvider, null, { default: () => h(LoginView) })
        },
      }),
    )
    loginApp.use(pinia)
    loginApp.use(router)
    loginApp.mount(loginHost)
    cleanups.push(() => {
      loginApp.unmount()
      loginHost.remove()
    })
    await nextTick()

    const toggleBtns = loginHost.querySelectorAll<HTMLButtonElement>('button[aria-label="显示管理密码"]')
    expect(toggleBtns).toHaveLength(1)
    const loginPwd = loginHost.querySelector<HTMLInputElement>('input[placeholder="请输入管理密码"]')!
    expect(loginPwd.type).toBe('password')
    expect(loginPwd.classList.contains('lunia-input')).toBe(true)
    toggleBtns[0].click()
    await nextTick()
    expect(loginPwd.type).toBe('text')
  })

  it('renders CharacterStatusCard as an independent floating sibling above the navigation card and preserves four-state semantics', async () => {
    const host = document.createElement('div')
    document.body.appendChild(host)
    const pinia = createPinia()
    setActivePinia(pinia)
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/actor', component: { template: '<div />' } },
        { path: '/login', component: { template: '<div />' } },
      ],
    })
    await router.push('/actor')
    await router.isReady()

    const runtime = useRuntimeStore()
    runtime.status = 'running'
    runtime.actorName = '白露'

    const app = createApp(
      defineComponent({
        setup() {
          return () =>
            h(TooltipProvider, null, {
              default: () => h(AppLeftNav, { section: 'actor' }),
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

    const navCard = host.querySelector<HTMLElement>('aside[aria-label="主导航栏"]')!
    const statusBtn = host.querySelector<HTMLButtonElement>('button[aria-label="角色与运行状态"]')!
    expect(navCard).toBeTruthy()
    expect(statusBtn).toBeTruthy()
    // Must be decoupled from the white nav container (no nested border inside nav card)
    expect(navCard.contains(statusBtn)).toBe(false)
    expect(statusBtn.className).toContain('rounded-[var(--radius-card)]')
    expect(statusBtn.className).toContain('shadow-[var(--shadow-card)]')
    expect(statusBtn.getAttribute('data-runtime-status')).toBe('running')
    expect(statusBtn.textContent).toContain('白露')
    expect(statusBtn.textContent).toContain('运行中')

    // Status transitions update semantic state attribute cleanly
    runtime.status = 'stopping'
    await nextTick()
    expect(statusBtn.getAttribute('data-runtime-status')).toBe('stopping')
    expect(statusBtn.textContent).toContain('停止中')

    runtime.status = 'failed'
    await nextTick()
    expect(statusBtn.getAttribute('data-runtime-status')).toBe('failed')
    expect(statusBtn.textContent).toContain('运行异常')
  })

  it('docks the right inspector in-flow at >=1200px, degrades to a dismissible modal sheet <1200px, and collapses left nav <900px', async () => {
    const media = installResponsiveMatchMedia(1366)
    const host = document.createElement('div')
    document.body.appendChild(host)
    const pinia = createPinia()
    setActivePinia(pinia)

    const system = useSystemStore()
    system.managementStatus = 'connected'
    const auth = useAuthStore()
    auth.session = { authenticated: true }
    const workspace = useWorkspaceStore()
    workspace.initialized = true

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/actor', name: 'actor', meta: { section: 'actor' }, component: AppShell },
        { path: '/runtime', name: 'runtime', meta: { section: 'runtime' }, component: AppShell },
        { path: '/login', name: 'login', component: { template: '<div />' } },
      ],
    })
    await router.push('/runtime')
    await router.isReady()

    const app = createApp(
      defineComponent({
        setup() {
          return () => h(TooltipProvider, null, { default: () => h(AppShell) })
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

    const grid = host.querySelector<HTMLElement>('.command-grid')!
    const inspectorAside = host.querySelector<HTMLElement>('aside[aria-label="悬浮检查器"]')!
    const inspectorWrap = inspectorAside.parentElement!

    // Open right inspector at 1366px (e.g., laptop or 1080p @ 150%/125% DPI) -> docked inline, never fixed!
    const toggleBtn = Array.from(host.querySelectorAll<HTMLButtonElement>('button')).find((b) =>
      b.textContent?.includes('轮次检查'),
    )!
    toggleBtn.click()
    await nextTick()

    expect(grid.dataset.rightOpen).toBe('true')
    expect(grid.dataset.rightMode).toBe('docked')
    expect(inspectorWrap.className).toContain('col-start-3')
    expect(inspectorWrap.className).not.toContain('fixed')
    expect(host.querySelector('[data-right-scrim]')).toBeNull()

    // Resize below 1200px (1100px) -> degrades cleanly to overlay sheet with dismissible scrim
    media.resize(1100)
    await nextTick()
    expect(grid.dataset.rightMode).toBe('sheet')
    expect(inspectorWrap.className).toContain('fixed')
    const scrim = host.querySelector<HTMLElement>('[data-right-scrim]')
    expect(scrim).not.toBeNull()

    // Clicking scrim dismisses sheet cleanly
    scrim!.click()
    await nextTick()
    expect(grid.dataset.rightOpen).toBe('false')
    expect(host.querySelector('[data-right-scrim]')).toBeNull()

    // Resize below 900px (820px) -> compact nav toggle appears and toggles left nav drawer
    media.resize(820)
    await nextTick()
    const navToggle = host.querySelector<HTMLButtonElement>('button[aria-label="打开导航栏"]')
    expect(navToggle).not.toBeNull()
    expect(navToggle!.getAttribute('aria-expanded')).toBe('false')
    navToggle!.click()
    await nextTick()
    expect(navToggle!.getAttribute('aria-expanded')).toBe('true')

    // Expanding back to 1536px auto-closes compact drawer and restores docked mode
    media.resize(1536)
    await nextTick()
    expect(host.querySelector('button[aria-label="打开导航栏"]')).toBeNull()
    expect(grid.dataset.rightMode).toBe('docked')
  })
})
