<script setup lang="ts">
import { RotateCcw } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { LButton, LDialog } from '@lunia/ui'
import LDiffView from '@/components/ui/LDiffView.vue'

const open = defineModel<boolean>('open', { required: true })

const props = withDefaults(
  defineProps<{
    title: string
    filePath: string
    currentContent: string
    defaultContent: string | null
    inactive?: boolean
  }>(),
  { inactive: false },
)

const emit = defineEmits<{
  applyDefault: [content: string]
}>()

const activeTab = ref<'diff' | 'default'>('diff')

const isSameAsDefault = computed(
  () => props.defaultContent !== null && props.currentContent === props.defaultContent,
)

watch(open, (isOpen) => {
  if (isOpen) {
    activeTab.value = isSameAsDefault.value ? 'default' : 'diff'
  }
})

function onApply() {
  if (props.defaultContent === null) return
  emit('applyDefault', props.defaultContent)
  open.value = false
}
</script>

<template>
  <LDialog
    v-model:open="open"
    :title="`官方默认模板 · ${props.title}`"
    :description="`${props.filePath} · 恢复操作仅写入当前编辑草稿，不会直接覆盖磁盘文件，可继续审阅、保存或撤销。`"
    width-class="max-w-3xl"
  >
    <div v-if="props.defaultContent === null" class="py-8 text-center text-[length:var(--font-size-ui)] text-[var(--text-muted)]">
      当前后端暂未提供官方默认模板接口，等待服务端开放后即可查看与对比。
    </div>

    <div v-else class="space-y-3">
      <div
        v-if="props.inactive"
        role="alert"
        class="rounded-[var(--radius-ctrl)] border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3.5 py-2.5 text-[length:var(--font-size-sm)] text-[var(--status-warning)]"
      >
        旧 <code class="font-mono">system_prompt</code> 内联配置优先，当前槽位未生效；请先迁移内联系统提示词后再恢复默认模板。
      </div>

      <div class="flex items-center justify-between gap-2">
        <div class="inline-flex items-center gap-1 rounded-[var(--radius-ctrl)] bg-[var(--surface-app)] p-1">
          <button
            type="button"
            class="lunia-press rounded-[var(--radius-xs)] px-3 py-1 text-[length:var(--font-size-sm)] font-medium"
            :class="
              activeTab === 'diff'
                ? 'bg-[var(--surface-panel)] text-[var(--accent-primary)] shadow-xs'
                : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
            "
            @click="activeTab = 'diff'"
          >
            对比当前内容
          </button>
          <button
            type="button"
            class="lunia-press rounded-[var(--radius-xs)] px-3 py-1 text-[length:var(--font-size-sm)] font-medium"
            :class="
              activeTab === 'default'
                ? 'bg-[var(--surface-panel)] text-[var(--accent-primary)] shadow-xs'
                : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
            "
            @click="activeTab = 'default'"
          >
            查看默认全文
          </button>
        </div>

        <span
          v-if="isSameAsDefault"
          class="text-[length:var(--font-size-sm)] text-[var(--text-muted)]"
        >
          当前草稿与官方默认一致
        </span>
      </div>

      <div class="max-h-[54vh] overflow-auto rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--surface-app)]">
        <LDiffView
          v-if="activeTab === 'diff'"
          :before="props.currentContent"
          :after="props.defaultContent"
          label="当前编辑内容 → 官方默认模板"
        />
        <pre
          v-else
          class="m-0 whitespace-pre-wrap break-words p-4 font-mono text-[length:var(--font-size-code)] leading-[var(--leading-code)] text-[var(--text-primary)] select-text"
        >{{ props.defaultContent || '（官方默认内容为空）' }}</pre>
      </div>
    </div>

    <template #footer>
      <LButton variant="ghost" size="sm" @click="open = false">取消</LButton>
      <LButton
        variant="primary"
        size="sm"
        :disabled="props.defaultContent === null || props.inactive || isSameAsDefault"
        @click="onApply"
      >
        <RotateCcw class="h-3.5 w-3.5" />
        <span>恢复到编辑草稿</span>
      </LButton>
    </template>
  </LDialog>
</template>
