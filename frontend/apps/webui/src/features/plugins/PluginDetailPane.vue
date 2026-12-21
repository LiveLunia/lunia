<script setup lang="ts">
import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  RefreshCw,
  SlidersHorizontal,
  Trash2,
  X,
} from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { LButton } from '@lunia/ui'
import { LDialog } from '@lunia/ui'
import { LEmptyState } from '@lunia/ui'
import { LIconButton } from '@lunia/ui'
import { LStatusBadge } from '@lunia/ui'
import { usePluginStore } from '@/stores/pluginStore'

withDefaults(
  defineProps<{
    showClose?: boolean
  }>(),
  { showClose: false },
)

const emit = defineEmits<{
  close: []
}>()

const store = usePluginStore()
const router = useRouter()
const uninstallOpen = ref(false)

const plugin = computed(() => store.selectedPlugin)

function statusMeta() {
  const p = plugin.value
  if (!p || !p.enabled || p.state === 'disabled') return { label: '已停用', tone: 'stopped' as const }
  if (p.state === 'warning') return { label: '已降级', tone: 'warning' as const }
  if (p.state === 'error') return { label: '异常', tone: 'danger' as const }
  if (p.state === 'idle') return { label: '待命', tone: 'neutral' as const }
  return { label: '运行中', tone: 'running' as const }
}

function openStudio() {
  if (!plugin.value) return
  const gid = plugin.value.studioGraphId
  void router.push(gid !== undefined ? { path: '/studio/graph', query: { graph: String(gid) } } : '/studio/graph')
}

async function confirmUninstall() {
  if (!plugin.value) return
  const id = plugin.value.id
  uninstallOpen.value = false
  await store.uninstallPlugin(id)
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--surface-app)]">
    <div class="flex shrink-0 items-center justify-between gap-2 border-b border-[var(--border-default)] px-4 py-3">
      <div class="flex items-center gap-2">
        <span class="lunia-title lunia-heading-tactile text-[length:var(--font-size-nav-2)] text-[var(--text-primary)]">
          扩展详情
        </span>
        <span v-if="plugin" class="lunia-ink-tactile font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">
          v{{ plugin.version }}
        </span>
      </div>

      <LIconButton
        v-if="showClose"
        label="收起详情"
        tooltip="收起"
        shortcut="Esc"
        size="xs"
        tone="subtle"
        @click="emit('close')"
      >
        <X class="h-4 w-4" />
      </LIconButton>
    </div>

    <LEmptyState v-if="!plugin" title="选择任意已安装扩展查看详情" />

    <div v-else class="min-h-0 flex-1 divide-y divide-[var(--border-default)] overflow-auto">
      <section class="space-y-2.5 bg-[var(--surface-panel)]/70 px-4 py-4">
        <div class="flex items-center justify-between gap-2">
          <h2 class="lunia-title text-[length:var(--font-size-editor)] text-[var(--text-primary)]">
            {{ plugin.name }}
          </h2>
          <LStatusBadge :tone="statusMeta().tone" bordered>{{ statusMeta().label }}</LStatusBadge>
        </div>

        <p class="text-[length:var(--font-size-ui)] leading-[var(--leading-body)] text-[var(--text-secondary)]">
          {{ plugin.summary }}
        </p>

        <div
          v-if="plugin.stateReason"
          class="flex items-start gap-2 rounded-[var(--radius-ctrl)] border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3 py-2 text-[length:var(--font-size-sm)] text-[var(--status-warning)]"
        >
          <AlertTriangle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{{ plugin.stateReason }}</span>
        </div>
      </section>

      <section class="space-y-2 px-4 py-3.5 text-[length:var(--font-size-sm)]">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[var(--text-muted)]">扩展标识</span>
          <span class="lunia-ink-tactile font-mono text-[var(--text-primary)]">{{ plugin.id }}</span>
        </div>
        <div class="flex items-center justify-between gap-2">
          <span class="text-[var(--text-muted)]">来源路径</span>
          <span class="lunia-ink-tactile truncate font-mono text-[var(--text-primary)]">{{ plugin.sourcePath }}</span>
        </div>
        <div class="flex items-center justify-between gap-2">
          <span class="text-[var(--text-muted)]">作者 / 更新</span>
          <span class="text-[var(--text-secondary)]">{{ plugin.author }} · {{ plugin.updatedAt }}</span>
        </div>
        <div class="flex items-center justify-between gap-2">
          <span class="text-[var(--text-muted)]">今日触发 / 均耗</span>
          <span class="lunia-ink-tactile font-mono tabular-nums text-[var(--text-primary)]">
            {{ plugin.callsToday }} 次 · {{ plugin.avgLatencyMs }}ms
          </span>
        </div>
      </section>

      <section class="space-y-2.5 px-4 py-3.5">
        <div class="text-[length:var(--font-size-micro)] font-medium text-[var(--text-muted)]">事件订阅与能力</div>
        <div class="flex flex-wrap gap-1.5">
          <LStatusBadge v-for="ev in plugin.subscribedEvents" :key="ev" tone="accent" mono>
            {{ ev }}
          </LStatusBadge>
          <LStatusBadge v-for="cap in plugin.capabilities" :key="cap" tone="neutral" mono>
            {{ cap }}
          </LStatusBadge>
        </div>
      </section>

      <section class="space-y-2 px-4 py-3.5">
        <div class="text-[length:var(--font-size-micro)] font-medium text-[var(--text-muted)]">运行依赖检查</div>
        <div class="space-y-1.5">
          <div
            v-for="dep in plugin.dependencies"
            :key="dep.name"
            class="flex items-center justify-between gap-2 text-[length:var(--font-size-sm)]"
          >
            <span class="font-mono text-[var(--text-primary)]">{{ dep.name }}</span>
            <span
              class="inline-flex items-center gap-1 font-mono text-[length:var(--font-size-micro)]"
              :class="dep.satisfied ? 'text-[var(--status-success)]' : 'text-[var(--status-warning)]'"
            >
              <Check v-if="dep.satisfied" class="h-3.5 w-3.5" />
              <AlertTriangle v-else class="h-3.5 w-3.5" />
              <span>{{ dep.requirement }}</span>
            </span>
          </div>
        </div>
      </section>

      <section class="space-y-2 px-4 py-4">
        <div class="flex flex-wrap items-center gap-2">
          <LButton
            v-if="plugin.latestVersion"
            variant="primary"
            size="sm"
            :loading="store.busyId === plugin.id"
            @click="store.updatePlugin(plugin.id)"
          >
            <RefreshCw v-if="store.busyId !== plugin.id" class="h-3.5 w-3.5" />
            <span>更新到 v{{ plugin.latestVersion }}</span>
          </LButton>

          <LButton
            v-if="plugin.configurable"
            variant="secondary"
            size="sm"
            @click="store.configDialogId = plugin.id"
          >
            <SlidersHorizontal class="h-3.5 w-3.5" />
            <span>编辑配置</span>
          </LButton>

          <LButton
            v-if="plugin.kind === 'workflow'"
            variant="secondary"
            size="sm"
            @click="openStudio"
          >
            <ArrowUpRight class="h-3.5 w-3.5" />
            <span>在 Studio 打开</span>
          </LButton>
        </div>

        <div class="pt-2">
          <LButton
            variant="danger"
            size="sm"
            :disabled="store.busyId === plugin.id"
            @click="uninstallOpen = true"
          >
            <Trash2 class="h-3.5 w-3.5" />
            <span>卸载扩展</span>
          </LButton>
        </div>
      </section>
    </div>

    <LDialog
      v-model:open="uninstallOpen"
      title="确认卸载扩展"
      :description="plugin ? `卸载「${plugin.name}」后将移除其事件订阅与本地配置快照（原型模拟操作）。` : ''"
      width-class="max-w-md"
    >
      <template #footer>
        <LButton variant="ghost" size="sm" @click="uninstallOpen = false">取消</LButton>
        <LButton variant="danger" size="sm" @click="confirmUninstall">确认卸载</LButton>
      </template>
    </LDialog>
  </div>
</template>
