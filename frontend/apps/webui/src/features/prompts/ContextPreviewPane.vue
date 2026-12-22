<script setup lang="ts">
import { ArrowUpRight, ChevronDown, ChevronRight, Maximize2, X } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { LEmptyState, LIconButton, LStatusBadge, LTooltip } from '@lunia/ui'
import CopyIconButton from '@/components/workspace/CopyIconButton.vue'
import ZoomModal from '@/components/workspace/ZoomModal.vue'
import { isMockMode } from '@/config/runtimeMode'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { AssembledMessage, PromptModuleId } from '@/types/lunia'

const props = withDefaults(
  defineProps<{
    showClose?: boolean
  }>(),
  { showClose: false },
)

const emit = defineEmits<{
  locatePrompt: [id: PromptModuleId]
  close: []
}>()

const store = useWorkspaceStore()
const selectedIndex = ref<number | null>(0)
const expandedSet = ref<Set<number>>(new Set([0]))
const zoomMessage = ref<AssembledMessage | null>(null)
const zoomOpen = ref(false)

const fullAssembledText = computed(() =>
  store.assembledPreview.messages
    .map((m) => `[#${m.index} ${m.role} · ${m.positionTag} · ${m.sources.join(', ')}]\n${m.content}`)
    .join('\n\n---\n\n'),
)

function resolveSourceMeta(source: string): {
  promptId: PromptModuleId | null
  tooltip: string
} {
  const doc = store.prompts.find((p) => p.shortLabel === source)
  if (doc) {
    return {
      promptId: doc.id,
      tooltip: `${doc.filePath} · ${doc.positionLabel} · ${doc.updatedAt}`,
    }
  }
  if (source.startsWith('inj:')) {
    const key = source.slice(4)
    const inj = store.injections.find((i) => i.key === key)
    return {
      promptId: isMockMode ? 'injections' : null,
      tooltip: inj ? `动态注入 · ${inj.role} @${inj.position} (${inj.mode})` : '动态注入项',
    }
  }
  if (source.startsWith('runtime:') || source === 'perceive' || source === 'observation') {
    return { promptId: null, tooltip: '运行时动态注入（由当前媒体或观察续接状态触发）' }
  }
  return { promptId: null, tooltip: '来自 HistoryStore 的只读会话记录' }
}

function toggleSelect(index: number) {
  selectedIndex.value = selectedIndex.value === index ? null : index
}

function toggleExpand(index: number) {
  const next = new Set(expandedSet.value)
  if (next.has(index)) next.delete(index)
  else next.add(index)
  expandedSet.value = next
}

function locateFromMessage(msg: AssembledMessage) {
  for (const src of msg.sources) {
    const meta = resolveSourceMeta(src)
    if (meta.promptId) {
      store.activePromptId = meta.promptId
      emit('locatePrompt', meta.promptId)
      return
    }
  }
}

function clickSource(source: string) {
  const meta = resolveSourceMeta(source)
  if (meta.promptId) {
    store.activePromptId = meta.promptId
    emit('locatePrompt', meta.promptId)
  }
}

function openZoom(msg: AssembledMessage) {
  zoomMessage.value = msg
  zoomOpen.value = true
}

function roleLabel(role: AssembledMessage['role']) {
  if (role === 'system') return 'SYSTEM'
  if (role === 'assistant') return 'ASSISTANT'
  return 'USER'
}

function roleTone(role: AssembledMessage['role']) {
  if (role === 'system') return 'accent' as const
  if (role === 'assistant') return 'success' as const
  return 'neutral' as const
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--surface-app)]">
    <div class="flex shrink-0 flex-wrap items-center justify-between gap-x-2 gap-y-1.5 border-b border-[var(--border-default)] px-4 py-2.5">
      <div class="flex min-w-0 items-center gap-2">
        <span class="lunia-title lunia-heading-tactile shrink-0 text-[length:var(--font-size-nav-2)] text-[var(--text-primary)]">
          上下文预览
        </span>
        <span class="lunia-ink-tactile truncate font-mono text-[length:var(--font-size-sm)] tabular-nums text-[var(--text-muted)]">
          {{ store.assembledPreview.messages.length }} 段 · {{ store.assembledPreview.totalTokens.toLocaleString() }} tok
        </span>
      </div>

      <div class="flex items-center gap-1">
        <LTooltip text="含图片占位">
          <button
            type="button"
            class="lunia-press h-[var(--ctrl-xs)] rounded-[var(--radius-ctrl)] px-2 text-[length:var(--font-size-sm)] font-medium"
            :class="
              store.previewHasImages
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
            "
            @click="store.previewHasImages = !store.previewHasImages"
          >
            含图
          </button>
        </LTooltip>

        <LTooltip text="图片观察续接">
          <button
            type="button"
            class="lunia-press h-[var(--ctrl-xs)] rounded-[var(--radius-ctrl)] px-2 text-[length:var(--font-size-sm)] font-medium"
            :class="
              store.previewObserving
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
            "
            @click="store.previewObserving = !store.previewObserving"
          >
            观察
          </button>
        </LTooltip>

        <CopyIconButton :text="fullAssembledText" tooltip="复制上下文" toast-title="已复制" size="sm" />

        <LIconButton
          v-if="props.showClose"
          label="收起预览"
          tooltip="收起"
          shortcut="Esc"
          size="xs"
          tone="subtle"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </LIconButton>
      </div>
    </div>

    <div class="min-h-0 flex-1 overflow-auto">
      <div
        v-if="store.assembledPreview.messages.length === 0"
        class="flex h-full items-center justify-center px-6"
      >
        <LEmptyState title="暂无可预览的提示词内容" />
      </div>

      <div v-else class="divide-y divide-[var(--border-default)]">
        <article
          v-for="msg in store.assembledPreview.messages"
          :key="`${msg.index}-${msg.role}`"
          :data-selected="selectedIndex === msg.index ? 'true' : 'false'"
          class="lunia-surface-tactile group relative cursor-pointer px-4 py-3.5"
          :class="selectedIndex === msg.index ? '!bg-[var(--surface-panel)]' : ''"
          @click="toggleSelect(msg.index)"
        >
          <span
            v-if="selectedIndex === msg.index"
            class="pointer-events-none absolute inset-y-0 left-0 w-[2.5px] bg-[var(--accent-soft)]"
          />

          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5">
              <LStatusBadge :tone="roleTone(msg.role)" mono>{{ roleLabel(msg.role) }}</LStatusBadge>
              <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">
                {{ msg.positionTag }}
              </span>
            </div>

            <span class="lunia-ink-tactile shrink-0 font-mono text-[length:var(--font-size-micro)] tabular-nums text-[var(--text-subtle)]">
              {{ msg.estimatedTokens.toLocaleString() }} tok
            </span>
          </div>

          <div class="mt-1.5 flex flex-wrap items-center gap-1">
            <template v-for="src in msg.sources" :key="src">
              <LTooltip :text="resolveSourceMeta(src).tooltip">
                <button
                  type="button"
                  class="lunia-press inline-flex items-center gap-0.5 rounded-[var(--radius-xs)] px-1.5 py-0.5 font-mono text-[length:var(--font-size-micro)]"
                  :class="
                    resolveSourceMeta(src).promptId
                      ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)] hover:bg-[var(--accent-wash-hover)]'
                      : 'bg-[var(--surface-muted)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)]'
                  "
                  @click.stop="clickSource(src)"
                >
                  <span>{{ src }}</span>
                  <ArrowUpRight v-if="resolveSourceMeta(src).promptId" class="h-3 w-3 opacity-75" />
                </button>
              </LTooltip>
            </template>
          </div>

          <pre
            class="mt-2.5 whitespace-pre-wrap break-words font-sans font-normal text-[length:var(--font-size-ui)] leading-[var(--leading-body)] text-[var(--text-prose)]"
            :class="expandedSet.has(msg.index) ? '' : 'line-clamp-4'"
          >{{ msg.content }}</pre>

          <div
            class="mt-2.5 flex items-center justify-between gap-2 pt-1.5"
            :class="selectedIndex === msg.index ? 'opacity-100' : 'opacity-0 transition-opacity group-hover:opacity-100'"
          >
            <div class="flex items-center gap-1">
              <button
                type="button"
                class="lunia-press inline-flex h-[26px] items-center gap-1 rounded-[var(--radius-xs)] px-2 text-[length:var(--font-size-sm)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
                @click.stop="toggleExpand(msg.index)"
              >
                <ChevronDown v-if="expandedSet.has(msg.index)" class="h-3.5 w-3.5" />
                <ChevronRight v-else class="h-3.5 w-3.5" />
                <span>{{ expandedSet.has(msg.index) ? '收起' : '展开' }}</span>
              </button>

              <button
                v-if="msg.sources.some((s) => resolveSourceMeta(s).promptId)"
                type="button"
                class="lunia-press inline-flex h-[26px] items-center gap-1 rounded-[var(--radius-xs)] px-2 text-[length:var(--font-size-sm)] text-[var(--accent-primary)] hover:bg-[var(--accent-wash)]"
                @click.stop="locateFromMessage(msg)"
              >
                <ArrowUpRight class="h-3.5 w-3.5" />
                <span>定位来源</span>
              </button>
            </div>

            <div class="flex items-center gap-0.5">
              <LIconButton
                label="局部放大阅读"
                tooltip="局部放大阅读"
                size="xs"
                tone="subtle"
                @click.stop="openZoom(msg)"
              >
                <Maximize2 class="h-3.5 w-3.5" />
              </LIconButton>

              <CopyIconButton :text="msg.content" tooltip="复制本段内容" toast-title="已复制上下文片段" size="sm" />
            </div>
          </div>
        </article>
      </div>
    </div>

    <ZoomModal
      v-model:open="zoomOpen"
      :title="zoomMessage ? `${roleLabel(zoomMessage.role)} · ${zoomMessage.positionTag}` : '上下文详情'"
      :meta="zoomMessage ? `${zoomMessage.sources.join(' · ')} · ${zoomMessage.estimatedTokens.toLocaleString()}\u00A0tok` : ''"
      :content="zoomMessage?.content ?? ''"
      mode="prose"
    />
  </div>
</template>
