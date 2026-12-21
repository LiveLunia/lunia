<script setup lang="ts">
import { ArrowUpRight, Blocks, RefreshCw, SlidersHorizontal, Workflow } from 'lucide-vue-next'
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { LEmptyState } from '@lunia/ui'
import { LIconButton } from '@lunia/ui'
import { LSearchInput } from '@lunia/ui'
import { LStatusBadge } from '@lunia/ui'
import { LSwitch } from '@lunia/ui'
import PluginConfigDialog from '@/features/plugins/PluginConfigDialog.vue'
import { usePluginStore } from '@/stores/pluginStore'
import type { PluginItem } from '@/types/plugin'

const emit = defineEmits<{
  openDetail: []
}>()

const store = usePluginStore()
const router = useRouter()

onMounted(() => {
  void store.init()
})

function statusMeta(item: PluginItem) {
  if (!item.enabled || item.state === 'disabled') return { label: '已停用', tone: 'stopped' as const }
  if (item.state === 'warning') return { label: '已降级', tone: 'warning' as const }
  if (item.state === 'error') return { label: '异常', tone: 'danger' as const }
  if (item.state === 'idle') return { label: '待命', tone: 'neutral' as const }
  return { label: '运行中', tone: 'running' as const }
}

function selectRow(item: PluginItem) {
  store.selectedId = item.id
  emit('openDetail')
}

function openInStudio(item: PluginItem) {
  void router.push(
    item.studioGraphId !== undefined
      ? { path: '/studio/graph', query: { graph: String(item.studioGraphId) } }
      : '/studio/graph',
  )
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--surface-panel)]">
    <div class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] px-8 py-4">
      <div class="flex flex-wrap items-center gap-3">
        <h1 class="lunia-title lunia-heading-tactile text-[length:var(--font-size-h1)] leading-[var(--leading-tight)] text-[var(--text-primary)]">
          插件与扩展
        </h1>

        <LSearchInput
          v-model="store.query"
          placeholder="搜索名称、ID 或订阅事件…"
          aria-label="搜索插件与扩展"
          width-class="w-64"
        />

        <button
          type="button"
          class="lunia-press h-[var(--ctrl-xs)] rounded-[var(--radius-ctrl)] px-2.5 text-[length:var(--font-size-sm)] font-medium"
          :class="
            store.onlyUpdatable
              ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
              : 'text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
          "
          @click="store.onlyUpdatable = !store.onlyUpdatable"
        >
          可更新（{{ store.updatableCount }}）
        </button>
      </div>

      <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] tabular-nums text-[var(--text-muted)]">
        已启用 {{ store.enabledCount }} / {{ store.plugins.length }}
      </span>
    </div>

    <div class="min-h-0 flex-1 overflow-auto">
      <LEmptyState
        v-if="store.filteredPlugins.length === 0"
        title="当前筛选条件下暂无已安装扩展"
        detail="可清空搜索关键字或切换左侧分类查看全部工作流与代码扩展。"
      />

      <div v-else class="divide-y divide-[var(--border-subtle)]">
        <article
          v-for="item in store.filteredPlugins"
          :key="item.id"
          :data-selected="store.selectedPlugin?.id === item.id ? 'true' : 'false'"
          class="lunia-surface-tactile group relative cursor-pointer px-8 py-4.5"
          :class="[
            store.selectedPlugin?.id === item.id ? 'bg-[var(--surface-hover)]' : '',
            !item.enabled ? 'opacity-72' : '',
          ]"
          @click="selectRow(item)"
        >
          <span
            v-if="store.selectedPlugin?.id === item.id"
            class="pointer-events-none absolute inset-y-0 left-0 w-[2.5px] bg-[var(--accent-soft)]"
          />

          <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="min-w-0 flex-1 space-y-1.5">
              <div class="flex flex-wrap items-center gap-2">
                <span class="lunia-title lunia-heading-tactile text-[length:var(--font-size-editor)] text-[var(--text-primary)]">
                  {{ item.name }}
                </span>

                <LStatusBadge :tone="item.kind === 'workflow' ? 'accent' : 'info'" size="xs">
                  <Workflow v-if="item.kind === 'workflow'" class="h-3 w-3" />
                  <Blocks v-else class="h-3 w-3" />
                  <span>{{ item.kind === 'workflow' ? '工作流' : '代码插件' }}</span>
                </LStatusBadge>

                <LStatusBadge :tone="statusMeta(item).tone" size="xs" bordered>
                  {{ statusMeta(item).label }}
                </LStatusBadge>

                <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">
                  v{{ item.version }}
                </span>

                <button
                  v-if="item.latestVersion"
                  type="button"
                  class="lunia-press inline-flex items-center gap-1 rounded-[var(--radius-xs)] bg-[var(--accent-wash)] px-1.5 py-0.5 font-mono text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)] hover:bg-[var(--accent-wash-hover)]"
                  @click.stop="store.updatePlugin(item.id)"
                >
                  <RefreshCw class="h-3 w-3" :class="store.busyId === item.id ? 'animate-spin' : ''" />
                  <span>→ v{{ item.latestVersion }}</span>
                </button>
              </div>

              <p class="text-[length:var(--font-size-ui)] leading-[var(--leading-body)] text-[var(--text-secondary)]">
                {{ item.summary }}
              </p>

              <div class="flex flex-wrap items-center gap-x-3 gap-y-1 pt-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">
                <span class="lunia-ink-tactile">{{ item.id }}</span>
                <span v-if="item.subscribedEvents.length">
                  订阅 {{ item.subscribedEvents.join(', ') }}
                </span>
                <span v-if="item.routingPolicy">
                  {{ item.routingPolicy }} · P{{ item.priority }}
                </span>
                <span v-if="item.stateReason" class="font-sans text-[var(--status-warning)]">
                  {{ item.stateReason }}
                </span>
              </div>
            </div>

            <div class="flex shrink-0 items-center gap-1.5 pt-0.5" @click.stop>
              <LIconButton
                v-if="item.kind === 'workflow'"
                label="在 Studio 中打开"
                tooltip="在 Studio 中编辑工作流"
                tone="subtle"
                @click="openInStudio(item)"
              >
                <ArrowUpRight class="h-4 w-4" :stroke-width="1.8" />
              </LIconButton>

              <LIconButton
                v-if="item.configurable"
                label="配置插件"
                tooltip="插件配置"
                tone="subtle"
                @click="store.configDialogId = item.id"
              >
                <SlidersHorizontal class="h-4 w-4" :stroke-width="1.8" />
              </LIconButton>

              <LSwitch
                :model-value="item.enabled"
                :aria-label="`切换启用 ${item.name}`"
                :disabled="store.busyId === item.id"
                @update:model-value="(val) => store.toggleEnabled(item.id, val)"
              />
            </div>
          </div>
        </article>
      </div>
    </div>

    <PluginConfigDialog />
  </div>
</template>
