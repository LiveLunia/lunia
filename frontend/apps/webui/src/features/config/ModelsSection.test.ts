import { createPinia, setActivePinia } from 'pinia'
import { TooltipProvider } from 'reka-ui'
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import ActorSection from '@/features/config/ActorSection.vue'
import ModelsSection from '@/features/config/ModelsSection.vue'
import { luniaService } from '@/services/luniaService'
import { toBackendEditable, useWorkspaceStore } from '@/stores/workspaceStore'

async function mountWithPinia(component: object) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useWorkspaceStore()
  const boot = await luniaService.loadBootstrap()
  store.savedConfig = structuredClone(boot.config)
  store.draftConfig = structuredClone(boot.config)

  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/actor', component: { template: '<div />' } },
      { path: '/models', component: { template: '<div />' } },
    ],
  })
  await router.push('/actor')
  await router.isReady()

  const host = document.createElement('div')
  document.body.appendChild(host)
  const Root = defineComponent({
    render() {
      return h(TooltipProvider, null, { default: () => h(component) })
    },
  })
  const app = createApp(Root)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  await nextTick()

  return {
    host,
    store,
    unmount() {
      app.unmount()
      host.remove()
    },
  }
}

describe('ModelsSection stable row identity, IME, and model references', () => {
  const cleanups: Array<() => void> = []

  afterEach(() => {
    while (cleanups.length > 0) {
      cleanups.pop()?.()
    }
  })

  it('keeps the exact alias input DOM node and focus across continuous English and IME composition input', async () => {
    const mounted = await mountWithPinia(ModelsSection)
    cleanups.push(mounted.unmount)

    const aliasInput = mounted.host.querySelector<HTMLInputElement>('input[aria-label="模型别名"]')
    expect(aliasInput).not.toBeNull()
    aliasInput!.focus()
    expect(document.activeElement).toBe(aliasInput)

    // Continuous ASCII keystrokes
    for (const nextVal of ['chatx', 'chatxy', 'chatxyz']) {
      aliasInput!.value = nextVal
      aliasInput!.dispatchEvent(new Event('input', { bubbles: true }))
      await nextTick()
      const currentInput = mounted.host.querySelector<HTMLInputElement>('input[aria-label="模型别名"]')
      expect(currentInput).toBe(aliasInput)
      expect(document.activeElement).toBe(aliasInput)
      expect(mounted.store.draftConfig?.llm.models[0].alias).toBe(nextVal)
    }

    // Chinese IME composition: intermediate composing input must not break focus or prematurely mutate model
    aliasInput!.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
    aliasInput!.value = "chatxyz zhong'wen"
    aliasInput!.dispatchEvent(new InputEvent('input', { bubbles: true, isComposing: true }))
    await nextTick()
    expect(mounted.store.draftConfig?.llm.models[0].alias).toBe('chatxyz')
    expect(mounted.host.querySelector<HTMLInputElement>('input[aria-label="模型别名"]')).toBe(aliasInput)
    expect(document.activeElement).toBe(aliasInput)

    aliasInput!.value = 'chatxyz中文'
    aliasInput!.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: '中文' }))
    await nextTick()
    expect(mounted.store.draftConfig?.llm.models[0].alias).toBe('chatxyz中文')
    expect(mounted.host.querySelector<HTMLInputElement>('input[aria-label="模型别名"]')).toBe(aliasInput)
    expect(document.activeElement).toBe(aliasInput)
  })

  it('handles empty aliases, duplicate aliases, expansion, deletion, addition, and reordering without DOM mismatch or backend payload pollution', async () => {
    const mounted = await mountWithPinia(ModelsSection)
    cleanups.push(mounted.unmount)

    // Ensure two distinct rows exist
    const models = mounted.store.draftConfig!.llm.models
    expect(models.length).toBeGreaterThanOrEqual(2)

    // Expand the first row's model params (context_window + temperature + max_tokens)
    const toggleButtons = () =>
      Array.from(mounted.host.querySelectorAll<HTMLButtonElement>('button')).filter((b) =>
        b.textContent?.includes('模型参数'),
      )
    toggleButtons()[0].click()
    await nextTick()
    expect(mounted.host.querySelectorAll('input[type="number"]').length).toBe(3)

    // Set both rows to identical duplicate alias and then empty alias; only row 1 stays expanded
    const firstModel = models[0]
    const secondModel = models[1]
    firstModel.alias = 'dup'
    secondModel.alias = 'dup'
    await nextTick()
    const rowsAfterDup = Array.from(mounted.host.querySelectorAll<HTMLElement>('[data-model-row-key]'))
    expect(new Set(rowsAfterDup.map((r) => r.dataset.modelRowKey)).size).toBe(rowsAfterDup.length)
    expect(mounted.host.querySelectorAll('input[type="number"]').length).toBe(3)

    firstModel.alias = ''
    secondModel.alias = ''
    await nextTick()
    expect(mounted.host.querySelectorAll('input[type="number"]').length).toBe(3)

    // Reorder rows: expanded state follows the exact object to index 1
    const firstRowKey = rowsAfterDup[0].dataset.modelRowKey
    models.reverse()
    await nextTick()
    const rowsAfterReverse = Array.from(mounted.host.querySelectorAll<HTMLElement>('[data-model-row-key]'))
    expect(rowsAfterReverse[rowsAfterReverse.length - 1].dataset.modelRowKey).toBe(firstRowKey)
    expect(rowsAfterReverse[rowsAfterReverse.length - 1].querySelectorAll('input[type="number"]').length).toBe(3)
    expect(rowsAfterReverse[0].querySelectorAll('input[type="number"]').length).toBe(0)

    // Delete only the first (unexpanded) row even though both rows currently have alias === ''
    const beforeCount = models.length
    const deleteButtons = mounted.host.querySelectorAll<HTMLButtonElement>('button[aria-label="删除模型别名"]')
    deleteButtons[0].click()
    await nextTick()
    expect(mounted.store.draftConfig!.llm.models).toHaveLength(beforeCount - 1)
    expect(mounted.store.draftConfig!.llm.models.at(-1)?.modelId).toBe(firstModel.modelId)

    // Add a new row and verify clean backend projection without leaked UI key fields
    mounted.store.draftConfig!.llm.models[mounted.store.draftConfig!.llm.models.length - 1].alias = 'chat'
    mounted.store.draftConfig!.llm.models.push({
      alias: 'added_model',
      provider: models[0].provider,
      modelId: 'deepseek-reasoner',
      contextWindow: 65536,
      generation: { temperature: 0.5, max_tokens: 1024, reasoning_effort: null },
    })
    await nextTick()

    const editable = toBackendEditable(mounted.store.draftConfig!)
    expect(Object.keys(editable.llm.models.added_model).sort()).toEqual([
      'context_window',
      'generation',
      'model_id',
      'provider',
    ])
  })

  it('surfaces missing actor.chat_model reference clearly when a referenced alias is renamed', async () => {
    const mounted = await mountWithPinia(ActorSection)
    cleanups.push(mounted.unmount)

    mounted.store.draftConfig!.llm.models[0].alias = 'chat_renamed'
    await nextTick()

    expect(mounted.store.configValidation.valid).toBe(false)
    expect(
      mounted.store.configValidation.issues.some((i) => i.path === 'actor.chat_model' && i.severity === 'error'),
    ).toBe(true)
    const select = mounted.host.querySelector<HTMLSelectElement>('select[data-field-path="actor.chat_model"]')
    expect(select?.textContent).toContain('未声明')
  })
})
