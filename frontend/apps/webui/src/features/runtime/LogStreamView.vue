<script setup lang="ts">
import { ArrowDown, ArrowUpRight, ChevronDown, ChevronRight, Info, RefreshCw, X } from 'lucide-vue-next'
import { computed, nextTick, ref, watch } from 'vue'
import { LButton, LContextMenu, LEmptyState, LSearchInput, LSelect, LStatusBadge, type ContextMenuItem } from '@lunia/ui'
import CopyIconButton from '@/components/workspace/CopyIconButton.vue'
import TimestampChip from '@/components/workspace/TimestampChip.vue'
import { isMockMode } from '@/config/runtimeMode'
import { formatIsoInTimezone } from '@/lib/timezone'
import { copyText } from '@/lib/utils'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useSystemStore } from '@/stores/systemStore'
import { useToastStore } from '@/stores/toastStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { LogEntry, LogLevel } from '@/types/lunia'

const emit = defineEmits<{
  locateTurn: [turnId: string]
}>()

const store = useWorkspaceStore()
const runtime = useRuntimeStore()
const system = useSystemStore()
const toast = useToastStore()
const logsReady = computed(() => isMockMode || system.capabilities.logs)

const scrollHost = ref<HTMLDivElement | null>(null)
const expandedId = ref<string | null>(null)
const pinnedBottom = ref(true)

const ctxOpen = ref(false)
const ctxPos = ref({ x: 0, y: 0 })
const ctxItems = ref<ContextMenuItem[]>([])

const levels: LogLevel[] = ['DEBUG', 'INFO', 'WARN', 'ERROR']

function displayTimestamp(entry: LogEntry): string {
  if (entry.rawTimestamp) {
    return formatIsoInTimezone(entry.rawTimestamp, store.displayTimezone, { includeMs: true })
  }
  return entry.timestamp
}

function shortRuntimeId(runtimeId: string): string {
  return runtimeId.length > 10 ? runtimeId.slice(-8) : runtimeId
}

function shouldShowRuntimeDivider(idx: number): boolean {
  if (isMockMode) return false
  const list = store.filteredLogs
  const cur = list[idx]?.runtimeId ?? null
  if (idx === 0) {
    return store.distinctLogRuntimeIds.length > 1 && cur !== null
  }
  const prev = list[idx - 1]?.runtimeId ?? null
  return cur !== prev
}

function runtimeDividerLabel(runtimeId: string | null | undefined): string {
  if (!runtimeId) return '管理服务'
  const isCurrent = runtime.runtimeId === runtimeId
  return `Runtime 实例 ${shortRuntimeId(runtimeId)}${isCurrent ? '（当前）' : ''}`
}

function levelTone(level: LogLevel) {
  switch (level) {
    case 'ERROR':
      return 'danger' as const
    case 'WARN':
      return 'warning' as const
    case 'INFO':
      return 'info' as const
    default:
      return 'neutral' as const
  }
}

function levelButtonStyle(level: LogLevel) {
  switch (level) {
    case 'ERROR':
      return 'bg-[var(--status-danger-bg)] text-[var(--status-danger)]'
    case 'WARN':
      return 'bg-[var(--status-warning-bg)] text-[var(--status-warning)]'
    case 'INFO':
      return 'bg-[var(--status-info-bg)] text-[var(--status-info)]'
    default:
      return 'bg-[var(--surface-muted)] text-[var(--text-muted)]'
  }
}

function toggleExpand(id: string) {
  expandedId.value = expandedId.value === id ? null : id
}

function onScroll() {
  const el = scrollHost.value
  if (!el) return
  pinnedBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight < 36
}

function scrollToBottom() {
  const el = scrollHost.value
  if (!el) return
  el.scrollTop = el.scrollHeight
  pinnedBottom.value = true
}

watch(
  () => store.filteredLogs.length,
  async () => {
    if (store.autoScroll && pinnedBottom.value) {
      await nextTick()
      scrollToBottom()
    }
  },
)

function locateEntryTurn(entry: LogEntry) {
  if (!entry.turnId) return
  store.jumpToTurnById(entry.turnId, entry.runtimeId ?? null)
  emit('locateTurn', entry.turnId)
}

function openRowMenu(e: MouseEvent, entry: LogEntry) {
  e.preventDefault()
  ctxPos.value = { x: e.clientX, y: e.clientY }
  const ts = displayTimestamp(entry)
  const items: ContextMenuItem[] = [
    {
      id: 'copy-row',
      label: '复制日志',
      run: async () => {
        await copyText(`[${ts}] [${entry.level}] ${entry.logger}: ${entry.message}`)
        toast.push({ title: '已复制日志', tone: 'success' })
      },
    },
    {
      id: 'copy-ts',
      label: '复制时间戳',
      run: async () => {
        await copyText(ts)
        toast.push({ title: '已复制时间戳', detail: ts, tone: 'success' })
      },
    },
    {
      id: 'filter-logger',
      label: '筛选来源',
      run: () => {
        store.logQuery = entry.logger
      },
    },
  ]
  if (entry.turnId) {
    items.push({
      id: 'locate-turn',
      label: '定位轮次',
      dividerBefore: true,
      run: () => locateEntryTurn(entry),
    })
  }
  items.push({
    id: 'clear',
    label: '清空当前显示',
    danger: true,
    dividerBefore: true,
    run: () => store.clearLogs(),
  })
  ctxItems.value = items
  ctxOpen.value = true
}
</script>

<template>
  <div class="relative flex h-full min-h-0 flex-col bg-[var(--surface-panel)]">
    <div class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] px-7 py-4">
      <div class="flex flex-wrap items-center gap-2.5">
        <h1 class="lunia-title lunia-heading-tactile mr-1 text-[length:var(--font-size-h1)] leading-[var(--leading-tight)] text-[var(--text-primary)]">
          运行日志
        </h1>

        <div class="flex items-center gap-1">
          <button
            v-for="lv in levels"
            :key="lv"
            type="button"
            class="lunia-press h-[var(--ctrl-xs)] rounded-[var(--radius-xs)] px-2.5 font-mono text-[length:var(--font-size-micro)] font-medium"
            :class="
              store.logLevels.includes(lv)
                ? levelButtonStyle(lv)
                : 'text-[var(--text-subtle)] hover:bg-[var(--surface-recess)]'
            "
            @click="store.toggleLogLevel(lv)"
          >
            {{ lv }}
          </button>
        </div>

        <LSearchInput
          v-model="store.logQuery"
          placeholder="过滤日志、实例或 Turn ID…"
          aria-label="过滤日志"
          width-class="w-full max-w-[240px] min-w-[160px] sm:w-56"
        />

        <div v-if="store.distinctLogRuntimeIds.length > 1" class="w-44">
          <LSelect
            v-model="store.logRuntimeFilter"
            size="sm"
            mono
            aria-label="筛选运行实例"
          >
            <option value="all">全部实例（{{ store.distinctLogRuntimeIds.length }}）</option>
            <option value="management">仅管理服务</option>
            <option v-for="rid in store.distinctLogRuntimeIds" :key="rid" :value="rid">
              {{ shortRuntimeId(rid) }}{{ runtime.runtimeId === rid ? ' · 当前' : '' }}
            </option>
          </LSelect>
        </div>
      </div>

      <div class="flex items-center gap-1.5">
        <span
          class="rounded-[var(--radius-xs)] bg-[var(--surface-app)] px-2 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
          title="在「设置 → 显示与服务」可修改面板显示时区"
        >
          {{ store.displayTimezone }}
        </span>

        <template v-if="!isMockMode && logsReady">
          <LStatusBadge
            :tone="
              store.logStreamStatus === 'connected'
                ? 'accent'
                : store.logStreamStatus === 'unauthorized'
                  ? 'danger'
                  : store.logStreamStatus === 'disconnected'
                    ? 'warning'
                    : 'neutral'
            "
            size="xs"
          >
            {{
              store.logStreamStatus === 'connected'
                ? '实时流已连接'
                : store.logStreamStatus === 'connecting'
                  ? '连接中…'
                  : store.logStreamStatus === 'unauthorized'
                    ? '连接未授权'
                    : '已断开'
            }}
          </LStatusBadge>
          <LButton
            v-if="store.logStreamStatus === 'disconnected' || store.logStreamStatus === 'idle'"
            variant="ghost"
            size="sm"
            @click="store.connectLogStream()"
          >
            <RefreshCw class="h-3.5 w-3.5" :stroke-width="1.8" />
            <span>重连</span>
          </LButton>
        </template>
      </div>
    </div>

    <!-- Bounded observation eviction / reconnect gap notice -->
    <div
      v-if="store.logGapDetected && !isMockMode"
      role="status"
      data-log-gap-notice="true"
      class="flex shrink-0 items-center justify-between gap-3 border-b border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-7 py-2 text-[length:var(--font-size-sm)] text-[var(--status-warning)]"
    >
      <div class="flex items-center gap-2">
        <Info class="h-3.5 w-3.5 shrink-0" :stroke-width="1.8" />
        <span>部分较早日志已超出管理进程保留窗口或因服务重启无法补齐，当前展示最新可用记录。</span>
      </div>
      <button
        type="button"
        aria-label="关闭日志缺口提示"
        class="lunia-press rounded-[var(--radius-xs)] p-1 hover:bg-[var(--surface-panel)]/40"
        @click="store.dismissLogGap()"
      >
        <X class="h-3.5 w-3.5" :stroke-width="1.8" />
      </button>
    </div>

    <div ref="scrollHost" class="min-h-0 flex-1 overflow-auto" @scroll="onScroll">
      <div v-if="!logsReady" class="flex h-full items-center justify-center px-8">
        <LEmptyState
          title="实时运行日志接口尚未开放"
          detail="等待后端开放实时日志流（M4），正式模式不展示模拟日志。"
        >
          <template #action>
            <LButton variant="secondary" size="sm" :loading="system.checking" @click="system.probe()">
              <RefreshCw v-if="!system.checking" class="h-3.5 w-3.5" :stroke-width="1.8" />
              <span>重新探测能力</span>
            </LButton>
          </template>
        </LEmptyState>
      </div>

      <LEmptyState
        v-else-if="store.filteredLogs.length === 0"
        :title="store.logs.length === 0 ? '当前暂无显示的运行日志' : '当前过滤条件下暂无日志记录'"
        :detail="
          store.logs.length === 0 && !isMockMode
            ? '启动或重启角色后将持续保留管理进程内的运行日志。'
            : undefined
        "
      >
        <template v-if="store.logs.length === 0 && !isMockMode && store.logCursor > 0" #action>
          <LButton variant="secondary" size="sm" @click="store.reloadLogsSnapshot()">
            <RefreshCw class="h-3.5 w-3.5" :stroke-width="1.8" />
            <span>重新载入服务端历史</span>
          </LButton>
        </template>
      </LEmptyState>

      <div v-else class="divide-y divide-[var(--border-subtle)]">
        <template v-for="(entry, idx) in store.filteredLogs" :key="entry.id">
          <!-- Runtime instance boundary strip across restarts -->
          <div
            v-if="shouldShowRuntimeDivider(idx)"
            data-runtime-divider="true"
            class="flex items-center gap-2 bg-[var(--surface-app)] px-5 py-1.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
          >
            <span>{{ runtimeDividerLabel(entry.runtimeId) }}</span>
          </div>

          <div
            :data-expanded="expandedId === entry.id ? 'true' : 'false'"
            :data-runtime-id="entry.runtimeId ?? ''"
            class="group cursor-pointer px-5 py-2.5 transition-colors hover:bg-[var(--surface-app)]"
            :class="expandedId === entry.id ? 'bg-[var(--surface-app)]' : ''"
            @click="toggleExpand(entry.id)"
            @contextmenu="openRowMenu($event, entry)"
          >
            <div class="flex items-start gap-3">
              <span class="mt-1 shrink-0 text-[var(--text-subtle)]">
                <ChevronDown v-if="expandedId === entry.id" class="h-3.5 w-3.5" :stroke-width="1.8" />
                <ChevronRight v-else class="h-3.5 w-3.5" :stroke-width="1.8" />
              </span>

              <TimestampChip :value="displayTimestamp(entry)" />

              <LStatusBadge :tone="levelTone(entry.level)" size="xs" mono class="mt-0.5 w-[54px] justify-center">
                {{ entry.level }}
              </LStatusBadge>

              <span class="min-w-0 flex-1 break-words font-mono font-normal text-[length:var(--font-size-code)] leading-[var(--leading-code)] text-[var(--text-prose)]">
                {{ entry.message }}
              </span>

              <button
                v-if="entry.turnId"
                type="button"
                class="lunia-press inline-flex shrink-0 items-center gap-0.5 rounded-[var(--radius-xs)] px-2 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--accent-primary)] hover:bg-[var(--accent-wash)]"
                @click.stop="locateEntryTurn(entry)"
              >
                <span>{{ entry.turnId.slice(-5) }}</span>
                <ArrowUpRight class="h-3 w-3" :stroke-width="1.8" />
              </button>
            </div>

            <div
              v-if="expandedId === entry.id"
              class="mt-2.5 ml-7 space-y-2 border-l-2 border-[var(--accent-soft)] pl-3.5 text-[length:var(--font-size-sm)]"
              @click.stop
            >
              <div class="flex flex-wrap items-center justify-between gap-2 text-[var(--text-muted)]">
                <div class="flex flex-wrap items-center gap-3 font-mono text-[length:var(--font-size-sm)]">
                  <span class="lunia-ink-tactile">
                    logger: <strong class="font-normal text-[var(--text-secondary)]">{{ entry.logger }}</strong>
                  </span>
                  <span class="lunia-ink-tactile">
                    channel: <strong class="font-normal text-[var(--text-secondary)]">{{ entry.channel }}</strong>
                  </span>
                  <span v-if="entry.runtimeId" class="lunia-ink-tactile">
                    runtime: <strong class="font-normal text-[var(--text-secondary)]">{{ entry.runtimeId }}</strong>
                  </span>
                  <span v-if="entry.turnId" class="lunia-ink-tactile">
                    turn: <strong class="font-normal text-[var(--text-secondary)]">{{ entry.turnId }}</strong>
                  </span>
                </div>
                <div class="flex items-center gap-1">
                  <CopyIconButton
                    :text="`[${displayTimestamp(entry)}] [${entry.level}] ${entry.logger}: ${entry.message}${entry.detail ? '\n' + entry.detail : ''}`"
                    tooltip="复制详情"
                    toast-title="已复制日志详情"
                    size="sm"
                  />
                  <LButton
                    v-if="entry.turnId"
                    variant="ghost"
                    size="sm"
                    @click="locateEntryTurn(entry)"
                  >
                    <span>定位轮次</span>
                    <ArrowUpRight class="h-3.5 w-3.5" :stroke-width="1.8" />
                  </LButton>
                </div>
              </div>

              <pre
                v-if="entry.detail"
                class="m-0 whitespace-pre-wrap break-words rounded-[var(--radius-ctrl)] bg-[var(--surface-panel)] px-3 py-2 font-mono text-[length:var(--font-size-sm)] leading-[var(--leading-code)] text-[var(--text-secondary)]"
              >{{ entry.detail }}</pre>
            </div>
          </div>
        </template>
      </div>
    </div>

    <Transition name="lunia-fade">
      <button
        v-if="!pinnedBottom && store.filteredLogs.length > 0"
        type="button"
        class="lunia-press absolute right-5 bottom-4 inline-flex items-center gap-1.5 rounded-[var(--radius-ctrl)] border border-[var(--border-default)] bg-[var(--surface-panel)] px-3 py-1.5 text-[length:var(--font-size-sm)] font-medium text-[var(--text-primary)] shadow-[var(--shadow-float)] hover:border-[var(--border-strong)]"
        @click="scrollToBottom"
      >
        <ArrowDown class="h-3.5 w-3.5 text-[var(--accent-primary)]" :stroke-width="1.8" />
        <span>回到底部</span>
      </button>
    </Transition>

    <LContextMenu v-model:open="ctxOpen" :x="ctxPos.x" :y="ctxPos.y" :items="ctxItems" />
  </div>
</template>
