<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { LButton } from '@lunia/ui'
import { LDialog } from '@lunia/ui'
import LocalYamlFrame from '@/features/config/LocalYamlFrame.vue'
import { usePluginStore } from '@/stores/pluginStore'

const store = usePluginStore()
const draftYaml = ref('')
const error = ref<string | null>(null)
const saving = ref(false)

const open = computed({
  get: () => Boolean(store.configDialogPlugin),
  set: (v: boolean) => {
    if (!v) store.configDialogId = null
  },
})

watch(
  () => store.configDialogPlugin,
  (plugin) => {
    if (plugin) {
      draftYaml.value = plugin.configYaml
      error.value = null
    }
  },
  { immediate: true },
)

async function onSave() {
  const plugin = store.configDialogPlugin
  if (!plugin) return
  saving.value = true
  const res = await store.saveConfig(plugin.id, draftYaml.value)
  saving.value = false
  if (!res.ok) {
    error.value = res.error ?? '保存失败'
    return
  }
  error.value = null
  store.configDialogId = null
}

function onRevert() {
  if (!store.configDialogPlugin) return
  draftYaml.value = store.configDialogPlugin.configYaml
  error.value = null
}
</script>

<template>
  <LDialog
    v-model:open="open"
    :title="store.configDialogPlugin ? `${store.configDialogPlugin.name} · 配置` : '插件配置'"
    :description="store.configDialogPlugin?.sourcePath"
    width-class="max-w-2xl"
  >
    <LocalYamlFrame
      v-if="store.configDialogPlugin"
      :model-value="draftYaml"
      :yaml-path="`plugins.${store.configDialogPlugin.id}`"
      :error="error"
      :show-folding="false"
      :comfortable-padding="false"
      height-class="h-[220px]"
      @update:model-value="
        (val) => {
          draftYaml = val
          error = null
        }
      "
      @revert="onRevert"
    />

    <template #footer>
      <LButton variant="ghost" size="sm" @click="open = false">取消</LButton>
      <LButton variant="primary" size="sm" :loading="saving" @click="onSave">保存配置</LButton>
    </template>
  </LDialog>
</template>
