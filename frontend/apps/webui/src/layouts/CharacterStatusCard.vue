<script setup lang="ts">
import { AlertTriangle, Loader2, OctagonX, Play, RefreshCw, RotateCw, Square } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { LButton, LPopover, LStatusBadge } from '@lunia/ui'
import { isMockMode } from '@/config/runtimeMode'
import { formatUptime } from '@/lib/utils'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useSystemStore } from '@/stores/systemStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const system = useSystemStore()
const runtime = useRuntimeStore()
const workspace = useWorkspaceStore()
const open = ref(false)

const isServiceDown = computed(() => !isMockMode && system.managementStatus === 'unreachable')

const displayActorName = computed(() => {
  if (isServiceDown.value) return 'Lunia'
  return runtime.actorName || workspace.savedConfig?.actor.name || 'Lunia'
})

const statusMeta = computed(() => {
  if (isServiceDown.value) {
    return {
      label: '服务离线',
      tone: 'error' as const,
      boxClass:
        'bg-[var(--status-error-bg)] border-[var(--status-error-border)] text-[var(--status-error-text)] hover:bg-[var(--status-error-bg-hover)]',
      badgeClass: 'text-[var(--status-error-sub)]',
      spinning: false,
      warnIcon: true,
    }
  }

  switch (runtime.status) {
    case 'running':
      return {
        label: '运行中',
        tone: 'running' as const,
        boxClass:
          'bg-[var(--status-running-bg)] border-[var(--status-running-border)] text-[var(--status-running-text)] hover:bg-[var(--status-running-bg-hover)]',
        badgeClass: 'text-[var(--status-running-sub)]',
        spinning: false,
        warnIcon: false,
      }
    case 'starting':
      return {
        label: '启动中',
        tone: 'starting' as const,
        boxClass:
          'bg-[var(--status-starting-bg)] border-[var(--status-starting-border)] text-[var(--status-starting-text)] hover:bg-[var(--status-starting-bg-hover)]',
        badgeClass: 'text-[var(--status-starting-sub)]',
        spinning: true,
        warnIcon: false,
      }
    case 'stopping':
      return {
        label: '停止中',
        tone: 'starting' as const,
        boxClass:
          'bg-[var(--status-starting-bg)] border-[var(--status-starting-border)] text-[var(--status-starting-text)] hover:bg-[var(--status-starting-bg-hover)]',
        badgeClass: 'text-[var(--status-starting-sub)]',
        spinning: true,
        warnIcon: false,
      }
    case 'failed':
      return {
        label: '运行异常',
        tone: 'error' as const,
        boxClass:
          'bg-[var(--status-error-bg)] border-[var(--status-error-border)] text-[var(--status-error-text)] hover:bg-[var(--status-error-bg-hover)]',
        badgeClass: 'text-[var(--status-error-sub)]',
        spinning: false,
        warnIcon: true,
      }
    case 'unavailable':
      return {
        label: '未接入',
        tone: 'stopped' as const,
        boxClass:
          'bg-[var(--status-stopped-bg)] border-[var(--status-stopped-border)] text-[var(--status-stopped-text)] hover:bg-[var(--status-stopped-bg-hover)]',
        badgeClass: 'text-[var(--status-stopped-sub)]',
        spinning: false,
        warnIcon: false,
      }
    default:
      return {
        label: '未运行',
        tone: 'stopped' as const,
        boxClass:
          'bg-[var(--status-stopped-bg)] border-[var(--status-stopped-border)] text-[var(--status-stopped-text)] hover:bg-[var(--status-stopped-bg-hover)]',
        badgeClass: 'text-[var(--status-stopped-sub)]',
        spinning: false,
        warnIcon: false,
      }
  }
})

const platformSummary = computed(() => {
  if (!runtime.canReadStatus || isServiceDown.value) return '—'
  if (runtime.platforms.length === 0) return '未连接'
  return runtime.platforms
    .map((p) => (p.connected ? `${p.name} · 已连接` : `${p.name} · 未连接`))
    .join(' / ')
})

const modelSummary = computed(() => {
  if (!runtime.canReadStatus || isServiceDown.value) return '—'
  return runtime.activeChatModel || workspace.activeChatModel?.modelId || '—'
})

const uptimeText = computed(() => {
  if (!runtime.canReadStatus || runtime.status !== 'running') return '—'
  return formatUptime(runtime.uptimeSeconds)
})

const activeErrorText = computed(() => {
  if (isServiceDown.value) return system.managementError || '管理服务暂时无法连接'
  return runtime.error || runtime.requestError || null
})

async function onRetryService() {
  const ok = await system.triggerRecovery(true)
  if (ok && runtime.canReadStatus) {
    await runtime.refresh()
  }
}
</script>

<template>
  <LPopover v-model:open="open" side="right" align="start" width-class="w-[308px]">
    <template #trigger>
      <!-- Standalone Floating Character Status Card (Matches nav card width, radius, and elevation; zero green dot) -->
      <button
        type="button"
        aria-label="角色与运行状态"
        :data-runtime-status="isServiceDown ? 'unreachable' : runtime.status"
        class="lunia-press flex min-h-[54px] w-full items-center justify-between gap-2.5 rounded-[var(--radius-card)] border px-4 py-3 text-left shadow-[var(--shadow-card)]"
        :class="statusMeta.boxClass"
      >
        <span class="lunia-title truncate text-[length:var(--font-size-nav-1)]">
          {{ displayActorName }}
        </span>

        <span
          class="inline-flex shrink-0 items-center gap-1 text-[length:var(--font-size-micro)] font-medium"
          :class="statusMeta.badgeClass"
        >
          <Loader2 v-if="statusMeta.spinning" class="h-3.5 w-3.5 animate-spin" />
          <AlertTriangle v-else-if="statusMeta.warnIcon" class="h-3.5 w-3.5" />
          <span>{{ statusMeta.label }}</span>
        </span>
      </button>
    </template>

    <div class="space-y-3.5">
      <div class="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-3">
        <span class="lunia-title lunia-heading-tactile truncate text-[length:var(--font-size-editor)] text-[var(--text-primary)]">
          {{ displayActorName }}
        </span>
        <LStatusBadge :tone="statusMeta.tone" bordered>
          <Loader2 v-if="statusMeta.spinning" class="h-3 w-3 animate-spin" />
          <span>{{ statusMeta.label }}</span>
        </LStatusBadge>
      </div>

      <div class="space-y-2 text-[length:var(--font-size-ui)]">
        <div class="flex items-center justify-between gap-3">
          <span class="text-[var(--text-muted)]">管理服务</span>
          <span
            class="font-mono text-[length:var(--font-size-sm)]"
            :class="isServiceDown ? 'text-[var(--status-danger)]' : 'text-[var(--text-primary)]'"
          >
            {{ isServiceDown ? '离线' : '已连接' }}
          </span>
        </div>
        <div class="flex items-center justify-between gap-3">
          <span class="text-[var(--text-muted)]">运行时长</span>
          <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] text-[var(--text-primary)]">
            {{ uptimeText }}
          </span>
        </div>
        <div class="flex items-center justify-between gap-3">
          <span class="shrink-0 text-[var(--text-muted)]">接入平台</span>
          <span class="lunia-ink-tactile truncate font-mono text-[length:var(--font-size-sm)] text-[var(--text-primary)]">
            {{ platformSummary }}
          </span>
        </div>
        <div class="flex items-center justify-between gap-3">
          <span class="shrink-0 text-[var(--text-muted)]">当前模型</span>
          <span class="lunia-ink-tactile truncate font-mono text-[length:var(--font-size-sm)] text-[var(--text-primary)]">
            {{ modelSummary }}
          </span>
        </div>
      </div>

      <div
        v-if="activeErrorText"
        role="alert"
        class="rounded-[var(--radius-ctrl)] border border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-3 py-2 text-[length:var(--font-size-sm)] leading-[var(--leading-body)] text-[var(--status-danger)]"
      >
        {{ activeErrorText }}
      </div>

      <div
        v-if="runtime.pendingActionMessage"
        role="status"
        class="flex items-start gap-2 rounded-[var(--radius-ctrl)] border px-3 py-2 text-[length:var(--font-size-sm)] leading-[var(--leading-body)]"
        :class="
          runtime.status === 'stopping' || runtime.pendingAction === 'abort'
            ? 'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning)]'
            : 'border-[var(--status-starting-border)] bg-[var(--status-starting-bg)] text-[var(--status-starting-text)]'
        "
      >
        <Loader2 class="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" />
        <span>{{ runtime.pendingActionMessage }}</span>
      </div>

      <div
        v-if="isServiceDown || !runtime.canReadStatus"
        class="flex items-center justify-end gap-2 border-t border-[var(--border-subtle)] pt-3"
      >
        <LButton variant="secondary" size="sm" :loading="system.checking" @click="onRetryService">
          <RefreshCw v-if="!system.checking" class="h-3.5 w-3.5" />
          <span>{{ isServiceDown ? '重试连接' : '重新探测' }}</span>
        </LButton>
      </div>

      <div
        v-else-if="runtime.canControl"
        class="flex items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-3"
      >
        <LButton
          v-if="isMockMode && runtime.status === 'running'"
          variant="ghost"
          size="sm"
          :disabled="runtime.controlBusy"
          @click="runtime.simulateFault()"
        >
          <span>模拟断连</span>
        </LButton>
        <span v-else />

        <div class="flex items-center gap-2">
          <LButton
            v-if="runtime.status === 'running' || runtime.status === 'failed'"
            variant="secondary"
            size="sm"
            :loading="runtime.controlBusy"
            @click="runtime.control('restart')"
          >
            <RotateCw v-if="!runtime.controlBusy" class="h-3.5 w-3.5" />
            <span>重启</span>
          </LButton>

          <LButton
            v-if="runtime.status === 'stopping'"
            variant="danger"
            size="sm"
            :loading="runtime.controlBusy"
            @click="runtime.control('abort')"
          >
            <OctagonX v-if="!runtime.controlBusy" class="h-3.5 w-3.5" />
            <span>强制终止</span>
          </LButton>

          <LButton
            v-else-if="runtime.status === 'running'"
            variant="danger"
            size="sm"
            :loading="runtime.controlBusy"
            @click="runtime.control('stop')"
          >
            <Square v-if="!runtime.controlBusy" class="h-3.5 w-3.5" />
            <span>停止</span>
          </LButton>

          <LButton
            v-else-if="runtime.status === 'starting'"
            variant="secondary"
            size="sm"
            disabled
          >
            <Loader2 class="h-3.5 w-3.5 animate-spin" />
            <span>启动中…</span>
          </LButton>

          <LButton
            v-else
            variant="primary"
            size="sm"
            :loading="runtime.controlBusy"
            @click="runtime.control('start')"
          >
            <Play v-if="!runtime.controlBusy" class="h-3.5 w-3.5" />
            <span>启动</span>
          </LButton>
        </div>
      </div>
    </div>
  </LPopover>
</template>
