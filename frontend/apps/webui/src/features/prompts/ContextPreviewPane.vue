<script setup lang="ts">
import { ArrowUpRight, ChevronDown, ChevronRight, Maximize2, X } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { LEmptyState, LIconButton, LStatusBadge, LTooltip } from '@lunia/ui'
import CopyIconButton from '@/components/workspace/CopyIconButton.vue'
import ZoomModal from '@/components/workspace/ZoomModal.vue'
import { isMockMode } from '@/config/runtimeMode'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { AssembledMessage, AssembledPromptSegment, PromptModuleId } from '@/types/lunia'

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
const expandedMsgSet = ref<Set<number>>(new Set([0]))
/** Explicit user overrides for per-source segment collapse state (`seg.id -> expanded`). */
const segmentOverrideMap = ref<Record<string, boolean>>({})
const zoomTitle = ref('上下文详情')
const zoomMeta = ref('')
const zoomContent = ref('')
const zoomOpen = ref(false)

const fullAssembledText = computed(() =>
  store.assembledPreview.messages
    .map((m) => `[#${m.index} ${m.role} · ${m.positionTag} · ${m.sources.join(', ')}]\n${m.content}`)
    .join('\n\n---\n\n'),
)

// When switching the active prompt document, ensure its segment expands automatically for immediate feedback
watch(
  () => store.activePromptId,
  (nextId) => {
    const key = `prompt:${nextId}`
    if (key in segmentOverrideMap.value) {
      const next = { ...segmentOverrideMap.value }
      delete next[key]
      segmentOverrideMap.value = next
    }
  },
)

function isLongSegment(seg: AssembledPromptSegment): boolean {
  if (seg.charCount > 160) return true
  return seg.content.split('\n').length > 4
}

function isSegmentExpanded(seg: AssembledPromptSegment): boolean {
  if (seg.id in segmentOverrideMap.value) {
    return segmentOverrideMap.value[seg.id]
  }
  // Always expand the prompt currently being edited; collapse longer inactive sources by default
  if (seg.promptId && seg.promptId === store.activePromptId) return true
  return !isLongSegment(seg)
}

function toggleSegment(seg: AssembledPromptSegment) {
  segmentOverrideMap.value = {
    ...segmentOverrideMap.value,
    [seg.id]: !isSegmentExpanded(seg),
  }
}

function collapseAllInactiveSegments() {
  const next: Record<string, boolean> = {}
  for (const msg of store.assembledPreview.messages) {
    for (const seg of msg.segments ?? []) {
      next[seg.id] = Boolean(seg.promptId && seg.promptId === store.activePromptId)
    }
  }
  segmentOverrideMap.value = next
}

function expandAllSegments() {
  const next: Record<string, boolean> = {}
  for (const msg of store.assembledPreview.messages) {
    for (const seg of msg.segments ?? []) {
      next[seg.id] = true
    }
  }
  segmentOverrideMap.value = next
}

const hasAnySegments = computed(() =>
  store.assembledPreview.messages.some((m) => (m.segments?.length ?? 0) > 0),
)

const allSegmentsExpanded = computed(() => {
  const segs = store.assembledPreview.messages.flatMap((m) => m.segments ?? [])
  return segs.length > 0 && segs.every((s) => isSegmentExpanded(s))
})

function segmentPreviewLine(seg: AssembledPromptSegment): string {
  const first = seg.content
    .split('\n')
    .map((l) => l.trim())
    .find(Boolean)
  return first ?? ''
}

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

function toggleExpandMsg(index: number) {
  const next = new Set(expandedMsgSet.value)
  if (next.has(index)) next.delete(index)
  else next.add(index)
  expandedMsgSet.value = next
}

function locateSegment(seg: AssembledPromptSegment, line = 1) {
  if (!seg.promptId) return
  if (seg.promptId === 'injections') {
    store.selectPromptModule('injections')
    emit('locatePrompt', 'injections')
    return
  }
  store.requestPromptJump(seg.promptId, line)
  emit('locatePrompt', seg.promptId)
}

function clickSource(source: string) {
  const meta = resolveSourceMeta(source)
  if (!meta.promptId) return
  if (meta.promptId === 'injections') {
    store.selectPromptModule('injections')
  } else {
    store.requestPromptJump(meta.promptId, 1)
  }
  emit('locatePrompt', meta.promptId)
}

function openZoomMessage(msg: AssembledMessage) {
  zoomTitle.value = `${roleLabel(msg.role)} · ${msg.positionTag}`
  zoomMeta.value = `${msg.sources.join(' · ')} · 约 ~${msg.estimatedTokens.toLocaleString()}\u00A0tok（本地估算）`
  zoomContent.value = msg.content
  zoomOpen.value = true
}

function openZoomSegment(seg: AssembledPromptSegment) {
  zoomTitle.value = `${seg.source} · ${seg.label}`
  zoomMeta.value = `${seg.filePath ? `${seg.filePath} · ` : ''}约 ~${seg.estimatedTokens.toLocaleString()}\u00A0tok（本地估算）`
  zoomContent.value = seg.content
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
        <span
          class="lunia-ink-tactile truncate font-mono text-[length:var(--font-size-sm)] tabular-nums text-[var(--text-muted)]"
          title="本地字符估算，不等同于模型服务商实际计费用量"
        >
          {{ store.assembledPreview.messages.length }} 段 · ~{{ store.assembledPreview.totalTokens.toLocaleString() }} tok（估算）
        </span>
      </div>

      <div class="flex items-center gap-1">
        <LTooltip text="模拟含未查看图片时附加 [本次可用：perceive]">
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

        <LTooltip text="模拟续接观察模式时附加 [本次可用：observation]">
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

        <CopyIconButton :text="fullAssembledText" tooltip="复制完整组装上下文" toast-title="已复制完整上下文" size="sm" />

        <LIconButton
          v-if="props.showClose"
          label="收起预览"
          tooltip="收起"
          shortcut="Esc"
          size="xs"
          tone="subtle"
          @click="emit('close')"
        >
          <X class="h-4 w-4" :stroke-width="1.8" />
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
          class="relative px-4 py-3.5"
          :class="msg.segments?.length ? 'bg-[var(--surface-app)]' : 'lunia-surface-tactile group cursor-pointer'"
          @click="!msg.segments?.length && toggleSelect(msg.index)"
        >
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5">
              <LStatusBadge :tone="roleTone(msg.role)" mono>{{ roleLabel(msg.role) }}</LStatusBadge>
              <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">
                {{ msg.positionTag }}
              </span>
            </div>

            <div class="flex items-center gap-1.5">
              <button
                v-if="msg.segments?.length && hasAnySegments"
                type="button"
                class="lunia-press rounded-[var(--radius-xs)] px-1.5 py-0.5 text-[length:var(--font-size-micro)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
                @click="allSegmentsExpanded ? collapseAllInactiveSegments() : expandAllSegments()"
              >
                {{ allSegmentsExpanded ? '收起其他' : '全部展开' }}
              </button>
              <span
                class="lunia-ink-tactile shrink-0 font-mono text-[length:var(--font-size-micro)] tabular-nums text-[var(--text-subtle)]"
                title="本地字符估算"
              >
                ~{{ msg.estimatedTokens.toLocaleString() }} tok
              </span>
            </div>
          </div>

          <!-- Source-segmented SYSTEM message: faithful per-source collapsible blocks -->
          <div v-if="msg.segments && msg.segments.length > 0" class="mt-2.5 space-y-2">
            <section
              v-for="seg in msg.segments"
              :key="seg.id"
              :data-preview-source="seg.source"
              :data-segment-expanded="isSegmentExpanded(seg) ? 'true' : 'false'"
              class="overflow-hidden rounded-[var(--radius-ctrl)] border transition-colors"
              :class="
                seg.promptId && seg.promptId === store.activePromptId
                  ? 'border-[var(--accent-soft)] bg-[var(--surface-panel)]'
                  : 'border-[var(--border-subtle)] bg-[var(--surface-panel)]/85'
              "
            >
              <div class="flex items-center justify-between gap-1.5 px-2.5 py-2">
                <button
                  type="button"
                  :aria-expanded="isSegmentExpanded(seg)"
                  class="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                  @click="toggleSegment(seg)"
                >
                  <ChevronDown
                    v-if="isSegmentExpanded(seg)"
                    class="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]"
                    :stroke-width="1.8"
                  />
                  <ChevronRight
                    v-else
                    class="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]"
                    :stroke-width="1.8"
                  />
                  <span
                    class="shrink-0 rounded-[var(--radius-xs)] px-1.5 py-0.5 font-mono text-[length:var(--font-size-micro)] font-medium"
                    :class="
                      seg.promptId && seg.promptId === store.activePromptId
                        ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                        : 'bg-[var(--surface-muted)] text-[var(--text-secondary)]'
                    "
                  >
                    {{ seg.source }}
                  </span>
                  <span
                    v-if="seg.promptId && seg.promptId === store.activePromptId"
                    class="shrink-0 text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
                  >
                    编辑中
                  </span>
                  <span
                    v-else
                    class="truncate text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
                  >
                    {{ seg.label }}
                  </span>
                </button>

                <div class="flex shrink-0 items-center gap-0.5">
                  <span
                    class="pr-1 font-mono text-[length:var(--font-size-micro)] tabular-nums text-[var(--text-subtle)]"
                    title="本地字符估算"
                  >
                    ~{{ seg.estimatedTokens.toLocaleString() }} tok
                  </span>
                  <LIconButton
                    v-if="seg.promptId"
                    :label="`定位到 ${seg.source}`"
                    :tooltip="seg.filePath ? `定位到 ${seg.filePath}` : `定位到 ${seg.source}`"
                    size="xs"
                    tone="subtle"
                    @click="locateSegment(seg, 1)"
                  >
                    <ArrowUpRight class="h-3.5 w-3.5" :stroke-width="1.8" />
                  </LIconButton>
                  <LIconButton
                    :label="`放大查看 ${seg.source}`"
                    tooltip="放大查看"
                    size="xs"
                    tone="subtle"
                    @click="openZoomSegment(seg)"
                  >
                    <Maximize2 class="h-3.5 w-3.5" :stroke-width="1.8" />
                  </LIconButton>
                  <CopyIconButton :text="seg.content" :tooltip="`复制 ${seg.source}`" :toast-title="`已复制 ${seg.source}`" size="sm" />
                </div>
              </div>

              <!-- Collapsed compact preview + clickable headings -->
              <div
                v-if="!isSegmentExpanded(seg)"
                class="border-t border-[var(--border-subtle)]/70 px-3 py-1.5 text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
              >
                <p class="truncate">{{ segmentPreviewLine(seg) }}</p>
                <div v-if="seg.headings.length > 0 && seg.promptId" class="mt-1.5 flex flex-wrap items-center gap-1">
                  <button
                    v-for="h in seg.headings"
                    :key="`${seg.id}-ch-${h.line}`"
                    type="button"
                    :title="`跳转至第 ${h.line} 行`"
                    class="lunia-press inline-flex max-w-full items-center gap-1 rounded-[var(--radius-xs)] bg-[var(--surface-app)] px-1.5 py-0.5 text-[length:var(--font-size-micro)] text-[var(--text-secondary)] hover:bg-[var(--accent-wash)] hover:text-[var(--accent-primary)]"
                    @click="locateSegment(seg, h.line)"
                  >
                    <span class="truncate">{{ h.text }}</span>
                  </button>
                </div>
              </div>

              <!-- Expanded full segment body + clickable Markdown heading outline -->
              <div v-else class="border-t border-[var(--border-subtle)]/80 px-3 py-2.5">
                <div
                  v-if="seg.headings.length > 0 && seg.promptId"
                  class="mb-2 flex flex-wrap items-center gap-1 border-b border-[var(--border-subtle)]/60 pb-2"
                >
                  <button
                    v-for="h in seg.headings"
                    :key="`${seg.id}-eh-${h.line}`"
                    type="button"
                    :title="`定位到第 ${h.line} 行`"
                    class="lunia-press inline-flex max-w-full items-center gap-1 rounded-[var(--radius-xs)] bg-[var(--accent-wash)]/70 px-1.5 py-0.5 text-[length:var(--font-size-micro)] text-[var(--accent-primary)] hover:bg-[var(--accent-wash)]"
                    @click="locateSegment(seg, h.line)"
                  >
                    <span class="truncate">{{ h.text }}</span>
                    <span class="font-mono text-[10px] opacity-65">L{{ h.line }}</span>
                  </button>
                </div>

                <pre class="m-0 whitespace-pre-wrap break-words font-sans font-normal text-[length:var(--font-size-ui)] leading-[var(--leading-body)] text-[var(--text-prose)] select-text">{{ seg.content }}</pre>
              </div>
            </section>

            <div class="flex items-center justify-between px-0.5 pt-1 text-[length:var(--font-size-micro)] text-[var(--text-subtle)]">
              <span>运行时以空行（`\n\n`）按顺序拼接为单条系统消息</span>
              <button
                type="button"
                class="lunia-press rounded-[var(--radius-xs)] px-1.5 py-0.5 text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
                @click="openZoomMessage(msg)"
              >
                查看拼接全文
              </button>
            </div>
          </div>

          <!-- Non-segmented message (e.g., history or depth injection) -->
          <template v-else>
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
                    <ArrowUpRight v-if="resolveSourceMeta(src).promptId" class="h-3 w-3 opacity-75" :stroke-width="1.8" />
                  </button>
                </LTooltip>
              </template>
            </div>

            <pre
              class="mt-2.5 whitespace-pre-wrap break-words font-sans font-normal text-[length:var(--font-size-ui)] leading-[var(--leading-body)] text-[var(--text-prose)]"
              :class="expandedMsgSet.has(msg.index) ? '' : 'line-clamp-4'"
            >{{ msg.content }}</pre>

            <div
              class="mt-2.5 flex items-center justify-between gap-2 pt-1.5"
              :class="selectedIndex === msg.index ? 'opacity-100' : 'opacity-0 transition-opacity group-hover:opacity-100'"
            >
              <button
                type="button"
                class="lunia-press inline-flex h-[26px] items-center gap-1 rounded-[var(--radius-xs)] px-2 text-[length:var(--font-size-sm)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
                @click.stop="toggleExpandMsg(msg.index)"
              >
                <ChevronDown v-if="expandedMsgSet.has(msg.index)" class="h-3.5 w-3.5" :stroke-width="1.8" />
                <ChevronRight v-else class="h-3.5 w-3.5" :stroke-width="1.8" />
                <span>{{ expandedMsgSet.has(msg.index) ? '收起' : '展开' }}</span>
              </button>

              <div class="flex items-center gap-0.5">
                <LIconButton
                  label="局部放大阅读"
                  tooltip="局部放大阅读"
                  size="xs"
                  tone="subtle"
                  @click.stop="openZoomMessage(msg)"
                >
                  <Maximize2 class="h-3.5 w-3.5" :stroke-width="1.8" />
                </LIconButton>
                <CopyIconButton :text="msg.content" tooltip="复制本段内容" toast-title="已复制上下文片段" size="sm" />
              </div>
            </div>
          </template>
        </article>
      </div>
    </div>

    <ZoomModal
      v-model:open="zoomOpen"
      :title="zoomTitle"
      :meta="zoomMeta"
      :content="zoomContent"
      mode="prose"
    />
  </div>
</template>
