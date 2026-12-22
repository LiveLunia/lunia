<script setup lang="ts">
import { AlertCircle, Info, Maximize2, RefreshCw, X } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { LEmptyState, LIconButton, LSelect, LStatusBadge } from '@lunia/ui'
import CopyIconButton from '@/components/workspace/CopyIconButton.vue'
import TimestampChip from '@/components/workspace/TimestampChip.vue'
import ZoomModal from '@/components/workspace/ZoomModal.vue'
import { isMockMode } from '@/config/runtimeMode'
import { highlightXmlite } from '@/lib/syntaxHighlight'
import { formatIsoInTimezone } from '@/lib/timezone'
import { formatReadableLlmOutput } from '@/lib/utils'
import { useSystemStore } from '@/stores/systemStore'
import { makeTurnKey, useWorkspaceStore } from '@/stores/workspaceStore'

withDefaults(
  defineProps<{
    showClose?: boolean
  }>(),
  { showClose: false },
)

const emit = defineEmits<{
  close: []
}>()

const store = useWorkspaceStore()
const system = useSystemStore()
const traceReady = computed(() => isMockMode || system.capabilities.turn_trace)

const distinctRuntimeIdsInTurns = computed(() => {
  const set = new Set<string>()
  for (const item of store.turnSummaries) {
    if (item.runtime_id) set.add(item.runtime_id)
  }
  return set
})

const distinctTurnOptions = computed(() => {
  const seen = new Set<string>()
  const multiRuntime = distinctRuntimeIdsInTurns.value.size > 1
  const list: Array<{ key: string; turnId: string; runtimeId: string | null; label: string }> = []
  for (const item of store.turnSummaries) {
    const key = makeTurnKey(item.turn_id, item.runtime_id)
    if (seen.has(key)) continue
    seen.add(key)
    const rtPrefix = multiRuntime && item.runtime_id ? `[${item.runtime_id.slice(-6)}] ` : ''
    list.push({
      key,
      turnId: item.turn_id,
      runtimeId: item.runtime_id ?? null,
      label: `${rtPrefix}${item.turn_id.slice(-6)} · ${item.model} (${item.duration_ms}ms)`,
    })
  }
  return list
})

watch(
  () => [traceReady.value, store.selectedTraceId] as const,
  ([ready, key]) => {
    if (!isMockMode && ready && key) {
      void store.loadBackendTurnDetail(key)
    }
  },
  { immediate: true },
)

type InspectorTab = 'readable' | 'raw' | 'request' | 'timeline'
const activeTab = ref<InspectorTab>('readable')
const selectedSegment = ref<number | null>(null)
const zoomOpen = ref(false)
const zoomTitle = ref('')
const zoomMeta = ref('')
const zoomContent = ref('')
const zoomMode = ref<'prose' | 'xmlite' | 'json'>('prose')

const trace = computed(() => store.selectedTrace)

const displayStartedAt = computed(() => {
  const t = trace.value
  if (!t) return ''
  if (t.rawStartedAt) {
    return formatIsoInTimezone(t.rawStartedAt, store.displayTimezone, { includeMs: false })
  }
  return t.startedAt
})

/** Honest four-state turn token summary (never maps null -> 0 or misrepresents partial as full). */
const usageDisplay = computed(() => {
  const t = trace.value
  if (!t) {
    return { primary: '用量未知', badge: '未知用量', tone: 'neutral' as const, incomplete: false }
  }
  const tu = t.turnUsage
  if (tu) {
    if (tu.kind === 'reported' && tu.reportedTokens !== null) {
      return {
        primary: `实报 ${tu.reportedTokens.toLocaleString()} tok`,
        badge: tu.complete ? '服务商实报 · 完整' : '服务商实报 · 不完整',
        tone: tu.complete ? ('accent' as const) : ('warning' as const),
        incomplete: !tu.complete,
      }
    }
    if (tu.kind === 'subtotal' && tu.reportedTokens !== null) {
      const estSuffix =
        tu.estimatedTotalTokens !== null
          ? ` · 约 ~${tu.estimatedTotalTokens.toLocaleString()} tok`
          : ''
      return {
        primary: `已知小计 ${tu.reportedTokens.toLocaleString()} tok${estSuffix}`,
        badge: '部分实报 · 不完整',
        tone: 'warning' as const,
        incomplete: true,
      }
    }
    if (tu.kind === 'estimated' && tu.estimatedTotalTokens !== null) {
      return {
        primary: `~${tu.estimatedTotalTokens.toLocaleString()} tok`,
        badge: '本地估算',
        tone: 'neutral' as const,
        incomplete: true,
      }
    }
    return {
      primary: '用量未知',
      badge: '未知用量',
      tone: 'neutral' as const,
      incomplete: true,
    }
  }

  // Dev Mock Mode trace without backend turn_usage object
  if (t.usage.totalTokens !== null) {
    const io =
      t.usage.inputTokens !== null && t.usage.outputTokens !== null
        ? `${t.usage.inputTokens.toLocaleString()}→${t.usage.outputTokens.toLocaleString()} · `
        : ''
    return {
      primary: `${io}${t.usage.totalTokens.toLocaleString()} tok`,
      badge: '服务商实报',
      tone: 'accent' as const,
      incomplete: false,
    }
  }
  return {
    primary: '用量未知',
    badge: '未知用量',
    tone: 'neutral' as const,
    incomplete: true,
  }
})

const readableSegments = computed(() => {
  if (!trace.value?.llmOutputRaw) return []
  return formatReadableLlmOutput(trace.value.llmOutputRaw)
})

const rawXmliteTokens = computed(() =>
  highlightXmlite(trace.value?.llmOutputRaw || '// 无原始流式文本返回'),
)

const readablePlainText = computed(() =>
  readableSegments.value
    .map((s) => (s.kind === 'divider' ? `--- ${s.content} ---` : `[${s.label ?? s.kind}] ${s.content}`))
    .join('\n'),
)

const rawRequestJson = computed(() =>
  trace.value ? JSON.stringify(trace.value.rawRequestPayload, null, 2) : '',
)

const maxStepLatency = computed(() =>
  Math.max(1, ...(trace.value?.steps.map((s) => s.latencyMs) ?? [1])),
)

function openZoom(title: string, meta: string, content: string, mode: 'prose' | 'xmlite' | 'json') {
  zoomTitle.value = title
  zoomMeta.value = meta
  zoomContent.value = content
  zoomMode.value = mode
  zoomOpen.value = true
}

function segmentKindTone(kind: string) {
  if (kind === 'speech') return 'accent' as const
  if (kind === 'observation') return 'success' as const
  if (kind === 'perceive' || kind === 'poke') return 'info' as const
  return 'neutral' as const
}

function tokenClass(kind: string) {
  if (kind === 'plain') return ''
  return `syn-${kind}`
}

function formatConversation(conv: string) {
  return conv.replace(/^\[QQ\]/, '')
}

function formatRequestMsgToken(tokens: number): string {
  if (tokens < 0) return '用量未知'
  return `~${tokens.toLocaleString()} tok`
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--surface-app)]">
    <div class="shrink-0 border-b border-[var(--border-default)] px-4 py-3">
      <div class="flex flex-wrap items-center justify-between gap-x-2 gap-y-1.5">
        <div class="flex min-w-0 items-center gap-2">
          <span class="lunia-title lunia-heading-tactile shrink-0 text-[length:var(--font-size-nav-2)] text-[var(--text-primary)]">
            轮次检查
          </span>
          <span
            v-if="trace"
            class="lunia-ink-tactile truncate font-mono text-[length:var(--font-size-sm)] tabular-nums text-[var(--text-muted)]"
          >
            {{ trace.durationMs }}ms
          </span>
        </div>

        <div class="flex items-center gap-0.5">
          <LIconButton
            v-if="!isMockMode && traceReady"
            label="刷新轮次列表"
            tooltip="刷新轮次"
            size="xs"
            tone="subtle"
            @click="store.loadBackendTurns()"
          >
            <RefreshCw class="h-3.5 w-3.5" :stroke-width="1.8" :class="store.loadingTurns ? 'animate-spin' : ''" />
          </LIconButton>

          <TimestampChip v-if="trace" :value="displayStartedAt" />

          <template v-if="trace">
            <LIconButton
              label="局部放大阅读"
              tooltip="放大查看"
              size="xs"
              tone="subtle"
              @click="
                openZoom(
                  activeTab === 'raw' ? '原始响应' : activeTab === 'request' ? '请求快照' : '可读输出',
                  `${formatConversation(trace.conversation)} · ${trace.responseModel} · ${trace.durationMs}ms · ${usageDisplay.primary}`,
                  activeTab === 'raw'
                    ? trace.llmOutputRaw || trace.error?.message || ''
                    : activeTab === 'request'
                      ? rawRequestJson
                      : readablePlainText,
                  activeTab === 'raw' ? 'xmlite' : activeTab === 'request' ? 'json' : 'prose',
                )
              "
            >
              <Maximize2 class="h-3.5 w-3.5" :stroke-width="1.8" />
            </LIconButton>

            <CopyIconButton
              :text="
                activeTab === 'raw'
                  ? trace.llmOutputRaw || trace.error?.message || ''
                  : activeTab === 'request'
                    ? rawRequestJson
                    : readablePlainText
              "
              tooltip="复制"
              toast-title="已复制"
              size="sm"
            />
          </template>

          <LIconButton
            v-if="showClose"
            label="收起检查器"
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

      <div
        v-if="!isMockMode && distinctTurnOptions.length > 0"
        class="mt-2"
      >
        <LSelect
          :model-value="store.selectedTraceId || distinctTurnOptions[0].key"
          size="sm"
          mono
          aria-label="选择调用轮次"
          @update:model-value="(val) => store.jumpToTurnById(String(val))"
        >
          <option v-for="opt in distinctTurnOptions" :key="opt.key" :value="opt.key">
            {{ opt.label }}
          </option>
        </LSelect>
      </div>

      <div
        v-if="trace"
        class="mt-1.5 flex items-center justify-between gap-2 text-[length:var(--font-size-sm)] text-[var(--text-muted)]"
      >
        <span class="lunia-ink-tactile truncate text-[var(--text-secondary)]">
          {{ formatConversation(trace.conversation) }}
        </span>
        <span class="lunia-ink-tactile shrink-0 font-mono text-[length:var(--font-size-micro)]">
          {{ trace.responseModel }}
        </span>
      </div>
    </div>

    <div
      v-if="trace"
      class="flex shrink-0 items-center gap-1 border-b border-[var(--border-default)] bg-[var(--surface-panel)] px-3 py-1.5"
    >
      <button
        v-for="tab in [
          { id: 'readable', label: '可读输出' },
          { id: 'raw', label: '原始响应' },
          { id: 'request', label: '请求快照' },
          { id: 'timeline', label: '耗时阶段' },
        ] as const"
        :key="tab.id"
        type="button"
        class="lunia-press h-[30px] whitespace-nowrap rounded-[var(--radius-ctrl)] px-2.5 text-[length:var(--font-size-sm)] font-medium"
        :class="
          activeTab === tab.id
            ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
            : 'text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
        "
        @click="activeTab = tab.id"
      >
        {{ tab.label }}
      </button>
    </div>

    <LEmptyState
      v-if="!traceReady"
      title="轮次追踪接口尚未开放"
      detail="等待后端开放调用轮次与请求快照追踪能力（M4）。"
    />

    <LEmptyState
      v-else-if="store.turnDetailError && !trace"
      title="无法读取轮次详情"
      :detail="store.turnDetailError"
    />

    <LEmptyState v-else-if="!trace" title="在日志中定位任意轮次后查看详情" />

    <div v-else class="min-h-0 flex-1 overflow-auto">
      <div
        v-if="trace.error"
        class="border-b border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-4 py-3.5 text-[length:var(--font-size-ui)] text-[var(--status-danger)]"
      >
        <div class="flex items-center gap-2 font-semibold">
          <AlertCircle class="h-4 w-4 shrink-0" :stroke-width="1.8" />
          <span>{{ trace.error.type }} · {{ trace.error.code }}</span>
        </div>
        <p class="mt-1.5 font-mono text-[length:var(--font-size-sm)] leading-relaxed">{{ trace.error.message }}</p>
        <p class="mt-1.5 text-[length:var(--font-size-sm)] opacity-90">{{ trace.error.hint }}</p>
      </div>

      <!-- Evicted earlier records warning -->
      <div
        v-if="trace.turnUsage && !trace.turnUsage.recordsComplete"
        role="status"
        data-turn-records-incomplete="true"
        class="flex items-start gap-2 border-b border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-4 py-2 text-[length:var(--font-size-micro)] text-[var(--status-warning)]"
      >
        <Info class="mt-0.5 h-3.5 w-3.5 shrink-0" :stroke-width="1.8" />
        <span>该轮次较早的请求记录已超出保留窗口，以下统计仅覆盖当前保留的步骤。</span>
      </div>

      <!-- Honest Token Usage Summary Strip -->
      <div
        data-turn-usage-kind="true"
        :data-usage-kind="trace.turnUsage?.kind ?? 'mock'"
        class="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-default)] bg-[var(--surface-panel)]/70 px-4 py-2 text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
      >
        <div class="flex min-w-0 items-center gap-1.5">
          <span class="lunia-ink-tactile truncate font-mono">{{ trace.turnId }}</span>
          <span v-if="trace.runtimeId" class="shrink-0 font-mono text-[var(--text-subtle)]">
            · {{ trace.runtimeId.slice(-6) }}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-1.5">
          <span class="lunia-ink-tactile font-mono tabular-nums text-[var(--text-secondary)]">
            {{ usageDisplay.primary }}
          </span>
          <LStatusBadge :tone="usageDisplay.tone" size="xs">
            {{ usageDisplay.badge }}
          </LStatusBadge>
        </div>
      </div>

      <div v-if="activeTab === 'readable'" class="divide-y divide-[var(--border-default)]">
        <LEmptyState v-if="readableSegments.length === 0" title="本轮无可读输出" />

        <template v-for="(seg, idx) in readableSegments" :key="idx">
          <div
            v-if="seg.kind === 'divider'"
            class="bg-[var(--surface-muted)] px-4 py-1.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
          >
            {{ seg.content }}
          </div>
          <div
            v-else
            class="lunia-surface-tactile group relative cursor-pointer px-4 py-3.5"
            :class="selectedSegment === idx ? '!bg-[var(--surface-panel)]' : ''"
            @click="selectedSegment = selectedSegment === idx ? null : idx"
          >
            <span
              v-if="selectedSegment === idx"
              class="absolute inset-y-0 left-0 w-[2.5px] bg-[var(--accent-soft)]"
            />
            <div class="flex items-center justify-between gap-2">
              <LStatusBadge :tone="segmentKindTone(seg.kind)">
                {{ seg.label ?? '文本' }}
              </LStatusBadge>
              <CopyIconButton
                :text="seg.content"
                tooltip="复制"
                toast-title="已复制"
                size="sm"
                class="opacity-0 transition-opacity group-hover:opacity-100"
                :class="selectedSegment === idx ? '!opacity-100' : ''"
              />
            </div>
            <p class="mt-2 whitespace-pre-wrap break-words text-[length:var(--font-size-body)] leading-[var(--leading-body)] text-[var(--text-primary)]">
              {{ seg.content }}
            </p>
          </div>
        </template>
      </div>

      <div
        v-else-if="activeTab === 'raw'"
        data-raw-surface="light"
        class="h-full min-h-[260px] bg-[var(--code-surface)] p-4 text-[var(--code-text)]"
      >
        <pre class="m-0 whitespace-pre-wrap break-words font-mono text-[length:var(--font-size-ui)] leading-[var(--leading-code)] select-text"><span v-for="(tk, i) in rawXmliteTokens" :key="i" :class="tokenClass(tk.kind)">{{ tk.text }}</span></pre>
      </div>

      <div v-else-if="activeTab === 'request'" class="divide-y divide-[var(--border-default)]">
        <div
          v-for="msg in trace.rawRequestPayload.messages"
          :key="`${msg.index}-${msg.role}`"
          class="lunia-surface-tactile px-4 py-3.5"
        >
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5">
              <LStatusBadge tone="accent" mono class="uppercase">{{ msg.role }}</LStatusBadge>
              <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">
                {{ msg.positionTag }}
              </span>
            </div>
            <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-micro)] tabular-nums text-[var(--text-subtle)]">
              {{ formatRequestMsgToken(msg.estimatedTokens) }}
            </span>
          </div>
          <pre class="mt-2 m-0 whitespace-pre-wrap break-words font-sans text-[length:var(--font-size-ui)] leading-[var(--leading-body)] text-[var(--text-secondary)]">{{ msg.content }}</pre>
        </div>
      </div>

      <div v-else class="divide-y divide-[var(--border-default)]">
        <div
          v-for="step in trace.steps"
          :key="step.id"
          class="lunia-surface-tactile px-4 py-3.5"
        >
          <div class="flex items-center justify-between gap-2">
            <span
              class="lunia-heading-tactile text-[length:var(--font-size-ui)] font-medium"
              :class="step.status === 'error' ? 'text-[var(--status-danger)]' : 'text-[var(--text-primary)]'"
            >
              {{ step.label }}
            </span>
            <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] tabular-nums text-[var(--text-muted)]">
              {{ step.latencyMs }}ms
            </span>
          </div>

          <div class="mt-2 h-1.5 w-full overflow-hidden rounded-[var(--radius-bar)] bg-[var(--surface-recess)]">
            <div
              class="h-full rounded-[var(--radius-bar)]"
              :class="step.status === 'error' ? 'bg-[var(--status-danger)]' : 'bg-[var(--accent-soft)]'"
              :style="{ width: `${Math.max(4, Math.round((step.latencyMs / maxStepLatency) * 100))}%` }"
            />
          </div>

          <p class="mt-2 text-[length:var(--font-size-sm)] leading-relaxed text-[var(--text-secondary)]">
            {{ step.summary }}
          </p>
        </div>
      </div>
    </div>

    <ZoomModal
      v-model:open="zoomOpen"
      :title="zoomTitle"
      :meta="zoomMeta"
      :content="zoomContent"
      :mode="zoomMode"
    />
  </div>
</template>
