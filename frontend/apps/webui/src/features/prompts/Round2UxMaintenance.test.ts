import { LHelpPopover } from '@lunia/ui'
import { createPinia, setActivePinia } from 'pinia'
import { TooltipProvider } from 'reka-ui'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import ActorSection from '@/features/config/ActorSection.vue'
import NapCatSection from '@/features/config/NapCatSection.vue'
import ContextPreviewPane from '@/features/prompts/ContextPreviewPane.vue'
import PromptDefaultDialog from '@/features/prompts/PromptDefaultDialog.vue'
import AppLeftNav from '@/layouts/AppLeftNav.vue'
import AppTopBar from '@/layouts/AppTopBar.vue'
import {
  decodeAndValidatePromptBytes,
  extractMarkdownHeadings,
  MAX_PROMPT_IMPORT_BYTES,
} from '@/lib/promptImport'
import { luniaService } from '@/services/luniaService'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useSystemStore } from '@/stores/systemStore'
import { useToastStore } from '@/stores/toastStore'
import { mapBackendRequestsToTrace, toBackendEditable, useWorkspaceStore } from '@/stores/workspaceStore'

describe('v0.2.x Round 2 UX optimization & IA reorganization', () => {
  const cleanups: Array<() => void> = []

  beforeEach(() => {
    setActivePinia(createPinia())
  })

  afterEach(() => {
    while (cleanups.length > 0) cleanups.pop()?.()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('validates Markdown/TXT prompt import bytes and writes only to draft without touching savedContent', async () => {
    const enc = new TextEncoder()

    // Reject unsupported extension, empty file, oversize file, binary NUL, invalid UTF-8
    expect(decodeAndValidatePromptBytes('notes.pdf', enc.encode('hi')).ok).toBe(false)
    expect(decodeAndValidatePromptBytes('empty.md', new Uint8Array()).ok).toBe(false)
    expect(
      decodeAndValidatePromptBytes('huge.md', new Uint8Array(MAX_PROMPT_IMPORT_BYTES + 1)).ok,
    ).toBe(false)
    expect(decodeAndValidatePromptBytes('bin.txt', new Uint8Array([0x61, 0x00, 0x62])).ok).toBe(false)
    expect(decodeAndValidatePromptBytes('bad.md', new Uint8Array([0xff, 0xfe, 0xfd])).ok).toBe(false)

    // Strip UTF-8 BOM and normalize CRLF -> LF
    const bomBytes = new Uint8Array([0xef, 0xbb, 0xbf, ...enc.encode('# 标题\r\n第一行\r\n第二行')])
    const parsed = decodeAndValidatePromptBytes('persona.md', bomBytes)
    expect(parsed.ok).toBe(true)
    if (!parsed.ok) return
    expect(parsed.content).toBe('# 标题\n第一行\n第二行')

    // Apply imported text ONLY to draft and enter diff review without mutating savedContent
    const store = useWorkspaceStore()
    const boot = await luniaService.loadBootstrap()
    store.prompts = boot.prompts
    const doc = store.prompts.find((p) => p.id === 'personality')!
    const originalSaved = doc.savedContent

    const changed = store.applyImportedPrompt('personality', parsed.fileName, parsed.content)
    expect(changed).toBe(true)
    expect(doc.content).toBe('# 标题\n第一行\n第二行')
    expect(doc.savedContent).toBe(originalSaved)
    expect(store.dirtyPromptIds.has('personality')).toBe(true)
    expect(store.promptDiffOpen).toBe(true)

    // Reverting restores exact savedContent cleanly
    store.revertPromptDoc('personality')
    expect(doc.content).toBe(originalSaved)
    expect(store.dirtyPromptIds.has('personality')).toBe(false)
  })

  it('extracts Markdown headings ignoring fenced code blocks and collapses long inactive sources in ContextPreviewPane', async () => {
    const md = [
      '# 顶层人格',
      '普通内容',
      '```markdown',
      '## 代码块内假标题',
      '```',
      '## 说话习惯',
      '- 简短自然',
      '### 群聊规则',
    ].join('\n')
    const headings = extractMarkdownHeadings(md)
    expect(headings).toEqual([
      { level: 1, text: '顶层人格', line: 1 },
      { level: 2, text: '说话习惯', line: 6 },
      { level: 3, text: '群聊规则', line: 8 },
    ])

    const store = useWorkspaceStore()
    const boot = await luniaService.loadBootstrap()
    store.prompts = boot.prompts
    store.prompts.find((p) => p.id === 'system')!.content = '# 系统边界\n' + '长内容约束规则。'.repeat(30)
    store.prompts.find((p) => p.id === 'personality')!.content = md
    store.activePromptId = 'personality'

    const host = document.createElement('div')
    document.body.appendChild(host)
    const activePinia = createPinia()
    setActivePinia(activePinia)
    const s2 = useWorkspaceStore()
    s2.prompts = store.prompts
    s2.activePromptId = 'personality'

    const app2 = createApp(
      defineComponent({
        setup() {
          return () =>
            h(TooltipProvider, null, {
              default: () => h(ContextPreviewPane, { showClose: true }),
            })
        },
      }),
    )
    app2.use(activePinia)
    app2.mount(host)
    cleanups.push(() => {
      app2.unmount()
      host.remove()
    })
    await nextTick()

    // Active editing prompt (Personality) is expanded by default; long inactive System is collapsed by default
    const sysSec = host.querySelector<HTMLElement>('[data-preview-source="System"]')
    const persSec = host.querySelector<HTMLElement>('[data-preview-source="Personality"]')
    expect(sysSec?.dataset.segmentExpanded).toBe('false')
    expect(persSec?.dataset.segmentExpanded).toBe('true')

    // Clicking a Markdown heading chip requests exact line jump
    const headingBtn = Array.from(persSec!.querySelectorAll<HTMLButtonElement>('button')).find((b) =>
      b.textContent?.includes('说话习惯'),
    )
    expect(headingBtn).toBeDefined()
    headingBtn!.click()
    await nextTick()
    expect(s2.pendingPromptJump?.promptId).toBe('personality')
    expect(s2.pendingPromptJump?.line).toBe(6)

    // Real opaque backend request snapshot must NOT fabricate prompt source segments
    const realTrace = mapBackendRequestsToTrace([
      {
        turn_id: 'turn-1',
        request_id: 'req-1',
        conversation: '[QQ][私聊] test',
        started_at: '2026-12-22T10:00:00Z',
        model: 'deepseek-chat',
        provider: 'deepseek',
        status: 'complete',
        duration_ms: 420,
        usage: null,
        finish_reason: 'stop',
        error: null,
        context: 'opaque raw context string',
        output: '<speech>hi</speech>',
        truncated: false,
      },
    ])
    expect(realTrace?.rawRequestPayload.messages[0].segments).toBeUndefined()
  })

  it('keeps official prompt default restoration backend-driven and uses concise confirmation dialog to save directly', async () => {
    const store = useWorkspaceStore()
    const boot = await luniaService.loadBootstrap()
    store.prompts = boot.prompts
    store.activePromptId = 'system'

    // Without backend-supplied defaults, official default stays null (never hardcoded)
    expect(store.activeOfficialPromptDefault).toBeNull()

    // Once backend supplies official default content, dialog previews diff and opens confirmation dialog before direct save
    store.officialPromptDefaults = { system: '# 官方默认系统约束\n标准内容' }
    expect(store.activeOfficialPromptDefault).toBe('# 官方默认系统约束\n标准内容')
    store.activePromptDoc!.content = '# 本地未保存草稿'

    const host = document.createElement('div')
    document.body.appendChild(host)
    let confirmedCount = 0
    const app = createApp(
      defineComponent({
        setup() {
          return () =>
            h(PromptDefaultDialog, {
              open: true,
              title: '系统基础约束',
              filePath: 'data/prompts/system.md',
              currentContent: store.activePromptDoc!.content,
              savedContent: store.activePromptDoc!.savedContent,
              defaultContent: store.activeOfficialPromptDefault,
              hasUnsavedDraft: true,
              'onUpdate:open': () => {},
              onConfirmRestore: () => {
                confirmedCount += 1
              },
            })
        },
      }),
    )
    app.mount(host)
    cleanups.push(() => {
      app.unmount()
      host.remove()
    })
    await nextTick()

    // Step 1: Click 恢复官方默认 -> opens concise confirmation dialog (does NOT invoke restore yet)
    const triggerBtn = Array.from(document.body.querySelectorAll<HTMLButtonElement>('button')).find((b) =>
      b.textContent?.includes('恢复官方默认'),
    )
    expect(triggerBtn).toBeDefined()
    triggerBtn!.click()
    await nextTick()
    expect(confirmedCount).toBe(0)
    expect(document.body.textContent).toContain('未保存的编辑草稿')

    // Step 2: Confirm inside confirmation LDialog -> emits confirmRestore
    const confirmBtn = Array.from(document.body.querySelectorAll<HTMLButtonElement>('button')).find((b) =>
      b.textContent?.includes('确认并直接保存'),
    )
    expect(confirmBtn).toBeDefined()
    confirmBtn!.click()
    await nextTick()
    expect(confirmedCount).toBe(1)
  })

  it('reorganizes top-level navigation into 5 sections, keeps Platform label NapCat-free, locks actor.id when backend marks locked, and unifies restart-required pill', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useWorkspaceStore()
    const boot = await luniaService.loadBootstrap()
    store.savedConfig = structuredClone(boot.config)
    store.draftConfig = structuredClone(boot.config)
    store.prompts = boot.prompts
    store.restartRequired = true
    store.actorIdLocked = true

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/actor', component: { template: '<div />' } },
        { path: '/models', component: { template: '<div />' } },
        { path: '/platforms', component: { template: '<div />' } },
        { path: '/runtime', component: { template: '<div />' } },
        { path: '/settings', component: { template: '<div />' } },
        { path: '/login', component: { template: '<div />' } },
      ],
    })
    await router.push('/actor')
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
                  h(AppLeftNav, { section: 'actor' }),
                  h(AppTopBar, { section: 'actor', inspectorOpen: false }),
                  h(ActorSection),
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

    const primaryLabels = Array.from(host.querySelectorAll<HTMLButtonElement>('.lunia-nav-primary')).map((b) =>
      b.textContent?.trim(),
    )
    expect(primaryLabels.some((t) => t?.startsWith('角色'))).toBe(true)
    expect(primaryLabels.some((t) => t?.startsWith('模型服务'))).toBe(true)
    expect(primaryLabels.some((t) => t?.startsWith('平台接入'))).toBe(true)
    expect(primaryLabels.some((t) => t?.startsWith('运行日志'))).toBe(true)
    expect(primaryLabels.some((t) => t?.startsWith('设置'))).toBe(true)
    expect(primaryLabels.some((t) => t === '配置')).toBe(false)
    expect(primaryLabels.some((t) => t?.includes('NapCat'))).toBe(false)

    // Unified restart-required pill shows on prompts view too
    store.activeActorMode = 'prompts'
    await nextTick()
    expect(host.querySelector('[data-restart-required-pill="true"]')).not.toBeNull()

    // Locked actor.id renders disabled/readonly while actor.name remains editable
    const idInput = host.querySelector<HTMLInputElement>('input[data-field-path="actor.id"]')!
    const nameInput = host.querySelector<HTMLInputElement>('input[data-field-path="actor.name"]')!
    expect(idInput.disabled).toBe(true)
    expect(nameInput.disabled).toBe(false)

    // Inline error appears directly beneath cleared actor.name
    store.draftConfig!.actor.name = ''
    await nextTick()
    const alerts = Array.from(host.querySelectorAll('[role="alert"]')).map((el) => el.textContent?.trim())
    expect(alerts).toContain('角色名称不能为空')
  })

  it('distinguishes accepted runtime control from settled terminal states and keeps two-stage stop', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const system = useSystemStore()
    const runtime = useRuntimeStore()
    const toast = useToastStore()
    system.managementStatus = 'connected'
    system.capabilities.runtime_status = true
    system.capabilities.runtime_control = true

    // Mock mode transition still shows starting process then settled running terminal toast
    runtime.status = 'stopped'
    const startPromise = runtime.control('start')
    expect(runtime.status).toBe('starting')
    expect(toast.items.some((t) => t.title.includes('正在启动角色'))).toBe(true)
    await startPromise
    expect(runtime.status).toBe('running')
    expect(toast.items.some((t) => t.title === '角色已启动')).toBe(true)

    // Two-stage stop: first click enters stopping; second click triggers immediate abort
    await runtime.control('stop')
    expect(runtime.status).toBe('stopping')
    expect(runtime.pendingActionMessage).toContain('再次点击可强制终止')
    await runtime.control('stop')
    expect(runtime.status).toBe('stopped')
    expect(toast.items.some((t) => t.title === '已强制终止角色进程')).toBe(true)
  })

  it('defaults platform admission filter to unrestricted without authorization gate and maps DEC-006/DEC-014 cleanly', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useWorkspaceStore()
    const boot = await luniaService.loadBootstrap()
    store.savedConfig = structuredClone(boot.config)
    store.draftConfig = structuredClone(boot.config)
    store.legacyFilter = true

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/platforms', component: { template: '<div />' } },
        { path: '/actor', component: { template: '<div />' } },
      ],
    })
    await router.push('/platforms')
    await router.isReady()

    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(
      defineComponent({
        setup() {
          return () => h(TooltipProvider, null, { default: () => h(NapCatSection) })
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

    // Converged legacy note is quiet; filter selects are immediately visible and default to unrestricted ('all')
    expect(host.querySelector('[data-legacy-filter-note="true"]')).not.toBeNull()
    expect(toBackendEditable(store.draftConfig!).napcat.event_filter).toBeNull()

    // Switching group mode to allowlist MUST keep the allowlist input visible even when list is still empty
    const groupSelect = host.querySelector<HTMLSelectElement>('select[aria-label="群聊收取模式"]')!
    expect(groupSelect.value).toBe('all')
    groupSelect.value = 'allowlist'
    groupSelect.dispatchEvent(new Event('change'))
    await nextTick()
    expect(groupSelect.value).toBe('allowlist')
    const groupIdInput = host.querySelector<HTMLInputElement>('input[data-field-path="napcat.event_filter.groups"]')
    expect(groupIdInput).not.toBeNull()
    groupIdInput!.value = '987654321'
    groupIdInput!.dispatchEvent(new Event('input'))
    await nextTick()
    groupIdInput!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await nextTick()
    expect(store.draftConfig!.napcat.eventFilter?.groups).toEqual(['987654321'])

    // Explicit allowlist & block_all + account_id + actor.policy serialize faithfully
    store.draftConfig!.napcat.accountId = '123456789'
    store.draftConfig!.napcat.eventFilter = { groups: ['987654321'], private: [] }
    store.draftConfig!.actor.policy = {
      groups: { '987654321': 'listen' },
      private: { '111222': 'blocked' },
      ignorePrefixes: ['/'],
      ignorePatterns: ['^\\[系统\\]'],
    }
    const editable = toBackendEditable(store.draftConfig!)
    expect(editable.napcat.account_id).toBe('123456789')
    expect(editable.napcat.event_filter).toEqual({ groups: ['987654321'], private: [] })
    expect(editable.actor.policy).toEqual({
      groups: { '987654321': 'listen' },
      private: { '111222': 'blocked' },
      ignore_prefixes: ['/'],
      ignore_patterns: ['^\\[系统\\]'],
    })
    expect(luniaService.validateConfig(store.draftConfig!).valid).toBe(true)

    // Invalid QQ account_id & invalid regex produce explicit validation issues
    store.draftConfig!.napcat.accountId = '0123'
    store.draftConfig!.actor.policy.ignorePatterns = ['[unclosed']
    const bad = luniaService.validateConfig(store.draftConfig!)
    expect(bad.valid).toBe(false)
    expect(bad.issues.some((i) => i.path === 'napcat.account_id')).toBe(true)
    expect(bad.issues.some((i) => i.path === 'actor.policy.ignore_patterns')).toBe(true)
  })

  it('keeps LHelpPopover initial focus on container instead of auto-focusing child action buttons', async () => {
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(
      defineComponent({
        setup() {
          return () =>
            h(
              LHelpPopover,
              { label: '查看帮助', title: '帮助标题' },
              {
                default: () =>
                  h('div', [
                    h('p', '说明正文'),
                    h('button', { type: 'button', 'data-testid': 'inner-copy-btn' }, '复制'),
                  ]),
              },
            )
        },
      }),
    )
    app.mount(host)
    cleanups.push(() => {
      app.unmount()
      host.remove()
    })
    await nextTick()

    host.querySelector<HTMLButtonElement>('button[aria-label="查看帮助"]')!.click()
    await nextTick()
    await new Promise((r) => setTimeout(r, 30))

    const innerBtn = document.body.querySelector<HTMLButtonElement>('[data-testid="inner-copy-btn"]')
    expect(innerBtn).not.toBeNull()
    expect(document.activeElement).not.toBe(innerBtn)
  })
})
