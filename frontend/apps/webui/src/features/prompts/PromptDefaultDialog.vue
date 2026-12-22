<script setup lang="ts">
import { AlertCircle, RefreshCw, RotateCcw } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { LButton, LDialog } from '@lunia/ui'
import LDiffView from '@/components/ui/LDiffView.vue'

const open = defineModel<boolean>('open', { required: true })

const props = withDefaults(
  defineProps<{
    title: string
    filePath: string
    currentContent: string
    savedContent: string
    defaultContent: string | null
    hasUnsavedDraft?: boolean
    inactive?: boolean
    restoring?: boolean
    restoreError?: string | null
    restoreConflict?: boolean
  }>(),
  {
    hasUnsavedDraft: false,
    inactive: false,
    restoring: false,
    restoreError: null,
    restoreConflict: false,
  },
)

const emit = defineEmits<{
  confirmRestore: []
  reloadConflict: []
}>()

const step = ref<'preview' | 'confirm'>('preview')
const activeTab = ref<'diff' | 'default'>('diff')

const isSavedSameAsDefault = computed(
  () => props.defaultContent !== null && props.savedContent === props.defaultContent,
)

const isCurrentSameAsDefault = computed(
  () => props.defaultContent !== null && props.currentContent === props.defaultContent,
)

const canRestore = computed(
  () =>
    props.defaultContent !== null &&
    !props.inactive &&
    (!isSavedSameAsDefault.value || props.hasUnsavedDraft),
)

const dialogTitle = computed(() =>
  step.value === 'confirm'
    ? `确认恢复「${props.title}」为官方默认？`
    : `官方默认模板 · ${props.title}`,
)

const dialogDescription = computed(() =>
  step.value === 'confirm'
    ? `确认后将直接把官方默认模板写入并保存到 ${props.filePath}，仅影响当前选定的提示词。`
    : `${props.filePath} · 可查看官方默认全文并与当前内容对比；确认恢复后将直接保存覆盖此提示词文件。`,
)

watch(open, (isOpen) => {
  if (isOpen) {
    step.value = 'preview'
    activeTab.value = isCurrentSameAsDefault.value ? 'default' : 'diff'
  }
})

function requestConfirmRestore() {
  if (!canRestore.value) return
  step.value = 'confirm'
}

function onConfirm() {
  emit('confirmRestore')
}

function onReload() {
  step.value = 'preview'
  emit('reloadConflict')
}
</script>

<template>
  <LDialog
    v-model:open="open"
    :title="dialogTitle"
    :description="dialogDescription"
    :width-class="step === 'confirm' ? 'max-w-md' : 'max-w-3xl'"
  >
    <!-- Step 1: Official default content & diff comparison -->
    <template v-if="step === 'preview'">
      <div v-if="props.defaultContent === null" class="py-8 text-center text-[length:var(--font-size-ui)] text-[var(--text-muted)]">
        当前后端暂未提供官方默认模板接口，等待服务端开放后即可查看与恢复。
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
            v-if="isSavedSameAsDefault && !props.hasUnsavedDraft"
            class="text-[length:var(--font-size-sm)] text-[var(--text-muted)]"
          >
            已保存内容与官方默认一致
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
    </template>

    <!-- Step 2: Concise direct-save confirmation inside the same single LDialog -->
    <div v-else class="space-y-3 text-[length:var(--font-size-sm)] leading-[var(--leading-body)]">
      <div
        v-if="props.hasUnsavedDraft"
        role="status"
        class="rounded-[var(--radius-ctrl)] border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3.5 py-2.5 text-[var(--status-warning)]"
      >
        当前提示词存在未保存的编辑草稿，确认恢复后将直接丢弃草稿并保存官方默认内容。
      </div>

      <div
        v-if="props.restoreError"
        role="alert"
        class="flex items-start gap-2 rounded-[var(--radius-ctrl)] border border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-3.5 py-2.5 text-[var(--status-danger)]"
      >
        <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" :stroke-width="1.8" />
        <div class="space-y-2">
          <p>{{ props.restoreError }}</p>
          <LButton v-if="props.restoreConflict" variant="secondary" size="sm" @click="onReload">
            <RefreshCw class="h-3.5 w-3.5" :stroke-width="1.8" />
            <span>重新加载最新内容</span>
          </LButton>
        </div>
      </div>
    </div>

    <template #footer>
      <template v-if="step === 'preview'">
        <LButton variant="ghost" size="sm" :disabled="props.restoring" @click="open = false">关闭</LButton>
        <LButton
          variant="primary"
          size="sm"
          :disabled="!canRestore || props.restoring"
          @click="requestConfirmRestore"
        >
          <RotateCcw class="h-3.5 w-3.5" :stroke-width="1.8" />
          <span>恢复官方默认</span>
        </LButton>
      </template>

      <template v-else>
        <LButton variant="ghost" size="sm" :disabled="props.restoring" @click="step = 'preview'">
          返回对比
        </LButton>
        <LButton
          variant="primary"
          size="sm"
          :loading="props.restoring"
          @click="onConfirm"
        >
          <RotateCcw v-if="!props.restoring" class="h-3.5 w-3.5" :stroke-width="1.8" />
          <span>确认并直接保存</span>
        </LButton>
      </template>
    </template>
  </LDialog>
</template>
