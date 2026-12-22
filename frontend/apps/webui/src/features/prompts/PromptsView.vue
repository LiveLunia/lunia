<script setup lang="ts">
import { AlertCircle, RefreshCw, Upload } from 'lucide-vue-next'
import { computed, nextTick, ref, watch } from 'vue'
import { LButton, LContextMenu, LEmptyState, LStatusBadge, type ContextMenuItem } from '@lunia/ui'
import LCodeEditor from '@/components/ui/LCodeEditor.vue'
import LDiffView from '@/components/ui/LDiffView.vue'
import { isMockMode } from '@/config/runtimeMode'
import InjectionsEditor from '@/features/prompts/InjectionsEditor.vue'
import PromptDefaultDialog from '@/features/prompts/PromptDefaultDialog.vue'
import { readPromptImportFile } from '@/lib/promptImport'
import { copyText } from '@/lib/utils'
import { useSystemStore } from '@/stores/systemStore'
import { useToastStore } from '@/stores/toastStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const emit = defineEmits<{
  toggleInspector: []
}>()

const store = useWorkspaceStore()
const system = useSystemStore()
const toast = useToastStore()
const ctxOpen = ref(false)
const ctxPos = ref({ x: 0, y: 0 })
const fileInputRef = ref<HTMLInputElement | null>(null)
const editorRef = ref<InstanceType<typeof LCodeEditor> | null>(null)
const dragOver = ref(false)
const restoreError = ref<string | null>(null)
const restoreConflict = ref(false)
let dragDepth = 0

watch(
  () => store.promptDefaultDialogOpen,
  (isOpen) => {
    if (!isOpen) {
      restoreError.value = null
      restoreConflict.value = false
    }
  },
)

// Official Mode never opens the deferred Injections editor
watch(
  () => store.activePromptId,
  (id) => {
    if (!isMockMode && id === 'injections') {
      store.activePromptId = 'system'
    }
  },
  { immediate: true },
)

// Trigger file picker when requested from AppTopBar
watch(
  () => store.promptImportTrigger,
  (count) => {
    if (count > 0 && store.activePromptDoc) {
      fileInputRef.value?.click()
    }
  },
)

// Jump CodeMirror cursor to target Markdown heading line when triggered from ContextPreviewPane
watch(
  () => store.pendingPromptJump,
  async (jump) => {
    if (!jump || !store.activePromptDoc) return
    if (store.activePromptDoc.id !== jump.promptId) return
    await nextTick()
    window.requestAnimationFrame(() => {
      editorRef.value?.jumpToLine(jump.line)
    })
  },
)

const isDirty = computed(() => store.dirtyPromptIds.has(store.activePromptId))
const promptsReady = computed(() => isMockMode || system.capabilities.prompts)

const sourceBadge = computed(() => {
  const src = store.activePromptDoc?.source
  if (!src || src === 'file') return null
  if (src === 'inline') {
    return { label: '旧内联配置', tone: 'warning' as const }
  }
  return { label: '旧 system_prompt 优先 · 未生效', tone: 'warning' as const }
})

function onSave() {
  if (store.activePromptDoc) void store.savePromptDoc(store.activePromptDoc.id)
  else if (isMockMode) void store.saveInjections()
}

function onRevert() {
  if (store.activePromptDoc) store.revertPromptDoc(store.activePromptDoc.id)
  else if (isMockMode) store.revertInjections()
}

function openFilePicker() {
  if (!store.activePromptDoc) return
  fileInputRef.value?.click()
}

async function handleImportFile(file: File | null | undefined) {
  const doc = store.activePromptDoc
  if (!doc || !file) return
  const res = await readPromptImportFile(file)
  if (!res.ok) {
    toast.push({ title: '导入失败', detail: res.error, tone: 'error' })
    return
  }
  store.applyImportedPrompt(doc.id, res.fileName, res.content)
}

async function onFileSelected(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  await handleImportFile(file)
}

function onDragEnter(e: DragEvent) {
  if (!store.activePromptDoc) return
  if (!e.dataTransfer?.types?.includes('Files')) return
  e.preventDefault()
  dragDepth += 1
  dragOver.value = true
}

function onDragOver(e: DragEvent) {
  if (!store.activePromptDoc) return
  if (!e.dataTransfer?.types?.includes('Files')) return
  e.preventDefault()
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy'
}

function onDragLeave(e: DragEvent) {
  if (!dragOver.value) return
  e.preventDefault()
  dragDepth = Math.max(0, dragDepth - 1)
  if (dragDepth === 0) dragOver.value = false
}

async function onDrop(e: DragEvent) {
  e.preventDefault()
  dragDepth = 0
  dragOver.value = false
  if (!store.activePromptDoc) return
  const file = e.dataTransfer?.files?.[0]
  await handleImportFile(file)
}

const contextItems = computed<ContextMenuItem[]>(() => {
  const items: ContextMenuItem[] = [
    {
      id: 'save',
      label: '保存',
      shortcut: 'Ctrl+S',
      disabled: !isDirty.value,
      run: onSave,
    },
    {
      id: 'diff',
      label: store.promptDiffOpen ? '返回编辑' : '变更对比',
      shortcut: 'Ctrl+D',
      disabled: !store.activePromptDoc,
      run: () => {
        store.promptDiffOpen = !store.promptDiffOpen
      },
    },
    {
      id: 'import',
      label: '导入 .md / .txt 到草稿',
      disabled: !store.activePromptDoc,
      run: openFilePicker,
    },
  ]

  if (store.activeOfficialPromptDefault !== null) {
    items.push({
      id: 'official-default',
      label: '对比 / 恢复官方默认',
      disabled: !store.activePromptDoc,
      run: () => {
        store.promptDefaultDialogOpen = true
      },
    })
  }

  items.push(
    {
      id: 'inspector',
      label: '上下文预览',
      shortcut: 'Ctrl+\\',
      disabled: !store.activePromptDoc && !isMockMode,
      run: () => emit('toggleInspector'),
    },
    {
      id: 'copy-doc',
      label: '复制全文',
      dividerBefore: true,
      disabled: !store.activePromptDoc,
      run: async () => {
        if (!store.activePromptDoc) return
        await copyText(store.activePromptDoc.content)
        toast.push({ title: '已复制', tone: 'success' })
      },
    },
    {
      id: 'revert',
      label: '撤销修改',
      danger: true,
      dividerBefore: true,
      disabled: !isDirty.value,
      run: onRevert,
    },
  )

  return items
})

function onContextMenu(e: MouseEvent) {
  if (!store.activePromptDoc && !isMockMode) return
  e.preventDefault()
  ctxPos.value = { x: e.clientX, y: e.clientY }
  ctxOpen.value = true
}

async function onReloadPrompts() {
  restoreError.value = null
  restoreConflict.value = false
  await store.reloadFromBackend()
}

async function onConfirmRestoreOfficialDefault() {
  if (!store.activePromptDoc) return
  restoreError.value = null
  restoreConflict.value = false
  const res = await store.restoreOfficialPromptDefault(store.activePromptDoc.id)
  if (res.ok) {
    store.promptDefaultDialogOpen = false
    return
  }
  restoreError.value = res.error ?? '恢复官方默认失败'
  restoreConflict.value = Boolean(res.conflict)
}
</script>

<template>
  <div
    class="relative flex h-full min-h-0 flex-col bg-[var(--surface-panel)]"
    @contextmenu="onContextMenu"
    @dragenter="onDragEnter"
    @dragover="onDragOver"
    @dragleave="onDragLeave"
    @drop="onDrop"
  >
    <input
      ref="fileInputRef"
      type="file"
      accept=".md,.txt,text/markdown,text/plain"
      aria-label="导入提示词文件"
      class="hidden"
      @change="onFileSelected"
    />

    <!-- Calm Drag-and-Drop Overlay -->
    <div
      v-if="dragOver && store.activePromptDoc"
      class="pointer-events-none absolute inset-3 z-20 flex flex-col items-center justify-center gap-2 rounded-[var(--radius-md)] border-2 border-dashed border-[var(--accent-primary)] bg-[var(--surface-panel)]/95 text-center"
    >
      <Upload class="h-6 w-6 text-[var(--accent-primary)]" :stroke-width="1.8" />
      <p class="lunia-title text-[length:var(--font-size-h2)] text-[var(--text-primary)]">
        松开以导入到「{{ store.activePromptDoc.shortLabel }}」编辑草稿
      </p>
      <p class="text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
        支持 .md / .txt（最大 512 KB），仅写入草稿审阅差异，不会直接覆盖磁盘文件
      </p>
    </div>

    <div
      v-if="store.revisionConflict && !isMockMode"
      role="alert"
      class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-8 py-2.5 text-[length:var(--font-size-sm)] text-[var(--status-warning)]"
    >
      <div class="flex items-center gap-2">
        <AlertCircle class="h-4 w-4 shrink-0" />
        <span>{{ store.revisionConflictMessage || '磁盘内容已更新，存在修订冲突，请重新加载最新内容。' }}</span>
      </div>
      <LButton variant="secondary" size="sm" :loading="store.loadingPrompts" @click="onReloadPrompts">
        <RefreshCw v-if="!store.loadingPrompts" class="h-3.5 w-3.5" />
        <span>重新加载</span>
      </LButton>
    </div>

    <div class="min-h-0 flex-1 overflow-auto">
      <div v-if="!promptsReady" class="flex h-full items-center justify-center px-8">
        <LEmptyState
          title="提示词接口尚未开放"
          detail="等待后端开放四文件提示词读写能力，正式模式不展示模拟提示词。"
        >
          <template #action>
            <LButton variant="secondary" size="sm" :loading="system.checking" @click="system.probe()">
              <RefreshCw v-if="!system.checking" class="h-3.5 w-3.5" />
              <span>重新探测能力</span>
            </LButton>
          </template>
        </LEmptyState>
      </div>

      <div v-else-if="!isMockMode && store.promptsLoadError && store.prompts.length === 0" class="flex h-full items-center justify-center px-8">
        <LEmptyState title="无法读取提示词" :detail="store.promptsLoadError">
          <template #action>
            <LButton variant="secondary" size="sm" :loading="store.loadingPrompts" @click="onReloadPrompts">
              <RefreshCw v-if="!store.loadingPrompts" class="h-3.5 w-3.5" />
              <span>重试加载</span>
            </LButton>
          </template>
        </LEmptyState>
      </div>

      <div v-else-if="!isMockMode && store.loadingPrompts && store.prompts.length === 0" class="flex h-full items-center justify-center px-8">
        <LEmptyState title="正在读取提示词文件…" />
      </div>

      <InjectionsEditor v-else-if="!store.activePromptDoc && isMockMode" />

      <div v-else-if="!store.activePromptDoc" class="flex h-full items-center justify-center px-8">
        <LEmptyState title="暂无可编辑的提示词" />
      </div>

      <div v-else-if="store.promptDiffOpen" class="flex h-full flex-col">
        <div class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] px-8 py-5">
          <div class="flex flex-wrap items-baseline gap-3">
            <h1 class="lunia-title lunia-heading-tactile text-[length:var(--font-size-h1)] leading-[var(--leading-tight)] text-[var(--text-primary)]">
              {{ store.activePromptDoc.title }}
            </h1>
            <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
              {{ store.activePromptDoc.filePath }}
            </span>
          </div>
          <LButton variant="ghost" size="sm" @click="store.promptDiffOpen = false">返回编辑</LButton>
        </div>
        <div class="min-h-0 flex-1 overflow-auto">
          <LDiffView
            :before="store.activePromptDoc.savedContent"
            :after="store.activePromptDoc.content"
            label="已保存版本 → 当前编辑草稿"
          />
        </div>
      </div>

      <div v-else class="flex h-full w-full flex-col">
        <div class="flex shrink-0 flex-wrap items-center justify-between gap-4 border-b border-[var(--border-subtle)] px-8 pt-5 pb-3.5">
          <div class="flex flex-wrap items-baseline gap-3">
            <h1 class="lunia-title lunia-heading-tactile text-[length:var(--font-size-h1)] leading-[var(--leading-tight)] text-[var(--text-primary)]">
              {{ store.activePromptDoc.title }}
            </h1>
            <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
              {{ store.activePromptDoc.positionLabel }}
            </span>
            <LStatusBadge v-if="sourceBadge" :tone="sourceBadge.tone" size="xs">
              {{ sourceBadge.label }}
            </LStatusBadge>
          </div>
          <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] text-[var(--text-subtle)]">
            {{ store.activePromptDoc.filePath }} · {{ store.activePromptDoc.updatedAt }}
          </span>
        </div>

        <div class="min-h-0 flex-1">
          <LCodeEditor
            ref="editorRef"
            :model-value="store.activePromptDoc.content"
            :language="store.activePromptDoc.language"
            :show-line-numbers="true"
            @update:model-value="(val) => store.updatePromptContent(store.activePromptDoc!.id, val)"
          />
        </div>
      </div>
    </div>

    <LContextMenu v-model:open="ctxOpen" :x="ctxPos.x" :y="ctxPos.y" :items="contextItems" />

    <PromptDefaultDialog
      v-if="store.activePromptDoc"
      v-model:open="store.promptDefaultDialogOpen"
      :title="store.activePromptDoc.title"
      :file-path="store.activePromptDoc.filePath"
      :current-content="store.activePromptDoc.content"
      :saved-content="store.activePromptDoc.savedContent"
      :default-content="store.activeOfficialPromptDefault"
      :has-unsaved-draft="isDirty"
      :inactive="store.activePromptDoc.source === 'inactive'"
      :restoring="store.restoringPrompt"
      :restore-error="restoreError"
      :restore-conflict="restoreConflict"
      @confirm-restore="onConfirmRestoreOfficialDefault"
      @reload-conflict="onReloadPrompts"
    />
  </div>
</template>
