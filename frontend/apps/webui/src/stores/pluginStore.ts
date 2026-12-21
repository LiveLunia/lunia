import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { pluginService } from '@/services/pluginService'
import { useToastStore } from '@/stores/toastStore'
import type { PluginFilter, PluginItem } from '@/types/plugin'

export const usePluginStore = defineStore('lunia-plugins', () => {
  const toast = useToastStore()

  const loaded = ref(false)
  const plugins = ref<PluginItem[]>([])
  const filter = ref<PluginFilter>('all')
  const query = ref('')
  const onlyUpdatable = ref(false)
  const selectedId = ref<string>('')
  const busyId = ref<string | null>(null)
  const reloading = ref(false)
  const configDialogId = ref<string | null>(null)

  async function init() {
    if (loaded.value) return
    plugins.value = await pluginService.listPlugins()
    selectedId.value = plugins.value[0]?.id ?? ''
    loaded.value = true
  }

  const filteredPlugins = computed(() => {
    const q = query.value.trim().toLowerCase()
    return plugins.value.filter((item) => {
      if (filter.value === 'workflow' && item.kind !== 'workflow') return false
      if (filter.value === 'code' && item.kind !== 'code') return false
      if (filter.value === 'disabled' && item.enabled) return false
      if (onlyUpdatable.value && !item.latestVersion) return false
      if (!q) return true
      return (
        item.name.toLowerCase().includes(q) ||
        item.id.toLowerCase().includes(q) ||
        item.summary.toLowerCase().includes(q) ||
        item.subscribedEvents.some((ev) => ev.toLowerCase().includes(q))
      )
    })
  })

  const selectedPlugin = computed(
    () => plugins.value.find((p) => p.id === selectedId.value) ?? filteredPlugins.value[0] ?? null,
  )

  const configDialogPlugin = computed(
    () => plugins.value.find((p) => p.id === configDialogId.value) ?? null,
  )

  const updatableCount = computed(() => plugins.value.filter((p) => Boolean(p.latestVersion)).length)
  const enabledCount = computed(() => plugins.value.filter((p) => p.enabled).length)

  async function toggleEnabled(id: string, next: boolean) {
    const target = plugins.value.find((p) => p.id === id)
    if (!target || busyId.value) return
    busyId.value = id
    try {
      const res = await pluginService.togglePlugin(id, next)
      if (res.ok) {
        target.enabled = next
        target.state = next
          ? target.dependencies.some((d) => !d.satisfied)
            ? 'warning'
            : 'active'
          : 'disabled'
        toast.push({
          title: next ? `已启用 ${target.name}` : `已停用 ${target.name}`,
          detail: next ? '订阅规则已同步至事件路由' : '已暂停接收新事件',
          tone: next ? 'success' : 'neutral',
        })
      }
    } finally {
      busyId.value = null
    }
  }

  async function saveConfig(id: string, yamlText: string): Promise<{ ok: boolean; error?: string }> {
    const target = plugins.value.find((p) => p.id === id)
    if (!target) return { ok: false, error: '扩展不存在' }
    const res = await pluginService.savePluginConfig(id, yamlText)
    if (!res.ok) return res
    target.configYaml = yamlText
    toast.push({ title: `已保存 ${target.name} 配置`, detail: '将在下一次事件触发时生效', tone: 'success' })
    return { ok: true }
  }

  async function updatePlugin(id: string) {
    const target = plugins.value.find((p) => p.id === id)
    if (!target || !target.latestVersion || busyId.value) return
    busyId.value = id
    try {
      const res = await pluginService.updatePlugin(id, target.latestVersion)
      if (res.ok) {
        target.version = res.version
        target.latestVersion = undefined
        target.updatedAt = res.updatedAt
        toast.push({
          title: `${target.name} 已更新至 v${res.version}`,
          tone: 'success',
        })
      }
    } finally {
      busyId.value = null
    }
  }

  async function uninstallPlugin(id: string) {
    const target = plugins.value.find((p) => p.id === id)
    if (!target || busyId.value) return
    busyId.value = id
    try {
      const res = await pluginService.uninstallPlugin(id)
      if (res.ok) {
        plugins.value = plugins.value.filter((p) => p.id !== id)
        if (selectedId.value === id) {
          selectedId.value = plugins.value[0]?.id ?? ''
        }
        toast.push({ title: `已卸载 ${target.name}`, tone: 'neutral' })
      }
    } finally {
      busyId.value = null
    }
  }

  async function reloadAll() {
    if (reloading.value) return
    reloading.value = true
    try {
      const res = await pluginService.reloadRuntime()
      toast.push({
        title: '扩展热重载完成',
        detail: `${res.reloadedCount} 项已启用扩展运行正常`,
        tone: 'success',
      })
    } finally {
      reloading.value = false
    }
  }

  return {
    loaded,
    plugins,
    filter,
    query,
    onlyUpdatable,
    selectedId,
    selectedPlugin,
    configDialogId,
    configDialogPlugin,
    filteredPlugins,
    updatableCount,
    enabledCount,
    busyId,
    reloading,
    init,
    toggleEnabled,
    saveConfig,
    updatePlugin,
    uninstallPlugin,
    reloadAll,
  }
})
