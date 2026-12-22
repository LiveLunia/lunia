<script setup lang="ts">
import {
  AlertCircle,
  AlertTriangle,
  BookOpen,
  Command,
  Eye,
  GitCompare,
  HelpCircle,
  History,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  RotateCw,
  Trash2,
  Upload,
} from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { openKeys as studioOpenKeys } from '@lunia/studio/shell'
import { LButton, LFloatingToolbar, LIconButton, LPopover, LTooltip } from '@lunia/ui'
import CopyIconButton from '@/components/workspace/CopyIconButton.vue'
import TokenBreakdownPopover from '@/components/workspace/TokenBreakdownPopover.vue'
import { isMockMode } from '@/config/runtimeMode'
import { usePluginStore } from '@/stores/pluginStore'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useSystemStore } from '@/stores/systemStore'
import { useToastStore } from '@/stores/toastStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { ValidationIssue, WorkspaceSection } from '@/types/lunia'

const props = defineProps<{
  section: WorkspaceSection
  inspectorOpen: boolean
}>()

const emit = defineEmits<{
  toggleInspector: []
  jumpConfigIssue: [issue: ValidationIssue]
}>()

const store = useWorkspaceStore()
const pluginStore = usePluginStore()
const system = useSystemStore()
const runtime = useRuntimeStore()
const toast = useToastStore()
const historyOpen = ref(false)
const restartPopoverOpen = ref(false)

const isStudio = computed(() => props.section.startsWith('studio-'))
const logsReady = computed(() => isMockMode || system.capabilities.logs)

const isPromptMode = computed(
  () => props.section === 'actor' && store.activeActorMode === 'prompts',
)

const isConfigMode = computed(
  () =>
    (props.section === 'actor' &&
      (store.activeActorMode === 'profile' || store.activeActorMode === 'context')) ||
    props.section === 'models' ||
    props.section === 'platforms' ||
    (props.section === 'settings' && store.activeSettingsTab === 'application'),
)

const canQuickRestart = computed(
  () =>
    runtime.canControl &&
    (runtime.status === 'running' || runtime.status === 'failed'),
)

async function probeManagement() {
  const ok = await system.probe()
  if (ok) {
    await Promise.all([store.reloadFromBackend(), runtime.refresh()])
  }
}

function openShortcuts() {
  if (isStudio.value) {
    studioOpenKeys.value = true
  } else {
    store.shortcutsOpen = true
  }
}

const promptDirty = computed(() => store.dirtyPromptIds.has(store.activePromptId))
const configErrors = computed(() => store.configValidation.issues.filter((i) => i.severity === 'error'))
const configWarnings = computed(() => store.configValidation.issues.filter((i) => i.severity === 'warning'))
const canSaveConfig = computed(
  () => store.configDirty && store.configValidation.valid && !store.hasLocalYamlErrors,
)

function savePrompt() {
  if (store.activePromptDoc) void store.savePromptDoc(store.activePromptDoc.id)
  else void store.saveInjections()
}

function revertPrompt() {
  if (store.activePromptDoc) store.revertPromptDoc(store.activePromptDoc.id)
  else store.revertInjections()
}

async function saveConfig() {
  if (!store.configValidation.valid || store.hasLocalYamlErrors) {
    toast.push({
      title: '存在未修复的配置错误',
      detail: store.hasLocalYamlErrors ? '请先修正局部 YAML 语法错误' : configErrors.value[0]?.message,
      tone: 'error',
    })
    return
  }
  await store.saveConfig()
}

function onClickConfigStatus() {
  const first = configErrors.value[0] ?? configWarnings.value[0]
  if (first) emit('jumpConfigIssue', first)
}

async function onRestartFromBanner() {
  restartPopoverOpen.value = false
  await runtime.control('restart')
}
</script>

<template>
  <LFloatingToolbar>
    <!-- Persistent Studio Teleport Slot (mounted via v-show so lazy Studio views never hit missing targets) -->
    <div v-show="isStudio" id="primary" class="studio-scope flex items-center gap-1" />

    <Transition v-if="!isStudio" name="lunia-swap" mode="out-in">
      <!-- PROMPTS ACTIONS (under 角色 → 提示词) -->
      <div v-if="isPromptMode" key="prompts" class="flex items-center gap-1">
        <template v-if="store.activePromptDoc || isMockMode">
          <TokenBreakdownPopover side="bottom" align="center" />

          <LPopover
            v-if="store.restartRequired"
            v-model:open="restartPopoverOpen"
            side="bottom"
            align="center"
            width-class="w-72"
          >
            <template #trigger>
              <button
                type="button"
                data-restart-required-pill="true"
                class="lunia-press inline-flex h-[30px] items-center gap-1 rounded-[var(--radius-tag)] bg-[var(--status-warning-bg)] px-2.5 text-[length:var(--font-size-sm)] font-medium text-[var(--status-warning)] hover:opacity-90"
              >
                <RotateCw class="h-3 w-3" />
                <span>需重启生效</span>
              </button>
            </template>
            <div class="space-y-2.5 text-[length:var(--font-size-sm)] leading-[var(--leading-body)] text-[var(--text-secondary)]">
              <div class="lunia-title text-[length:var(--font-size-ui)] text-[var(--text-primary)]">
                变更待重启生效
              </div>
              <p>提示词或配置已写入磁盘，需重启正在运行的角色子进程以加载最新内容。</p>
              <div v-if="canQuickRestart" class="flex justify-end pt-1">
                <LButton
                  variant="primary"
                  size="sm"
                  :loading="runtime.controlBusy"
                  @click="onRestartFromBanner"
                >
                  <RotateCw v-if="!runtime.controlBusy" class="h-3.5 w-3.5" />
                  <span>立即重启角色</span>
                </LButton>
              </div>
              <p v-else class="text-[var(--text-muted)]">角色当前未运行，下次启动时将自动加载最新内容。</p>
            </div>
          </LPopover>

          <span class="mx-0.5 h-4 w-px bg-[var(--border-default)]" />

          <template v-if="store.activePromptDoc">
            <LIconButton
              label="导入提示词文件"
              tooltip="导入 .md / .txt 到草稿"
              @click="store.requestPromptImport()"
            >
              <Upload class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
            </LIconButton>

            <LIconButton
              v-if="store.activeOfficialPromptDefault !== null"
              label="对比或恢复官方默认"
              tooltip="官方默认模板"
              @click="store.promptDefaultDialogOpen = true"
            >
              <BookOpen class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
            </LIconButton>

            <LIconButton
              label="修改对比"
              tooltip="修改对比"
              shortcut="Ctrl+D"
              :active="store.promptDiffOpen"
              @click="store.promptDiffOpen = !store.promptDiffOpen"
            >
              <GitCompare class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
            </LIconButton>

            <LPopover
              v-if="store.activePromptDoc.versions.length > 0"
              v-model:open="historyOpen"
              side="bottom"
              align="center"
              width-class="w-80"
            >
              <template #trigger>
                <span>
                  <LIconButton label="历史版本" tooltip="历史版本">
                    <History class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
                  </LIconButton>
                </span>
              </template>
              <div class="space-y-2.5">
                <div class="lunia-title text-[length:var(--font-size-nav-2)] text-[var(--text-primary)]">历史版本</div>
                <div class="divide-y divide-[var(--border-subtle)]">
                  <button
                    v-for="ver in store.activePromptDoc.versions"
                    :key="ver.id"
                    type="button"
                    class="lunia-surface-tactile flex w-full items-center justify-between gap-2 rounded-[var(--radius-xs)] px-1.5 py-2.5 text-left"
                    @click="
                      () => {
                        store.restorePromptVersion(store.activePromptDoc!.id, ver.id)
                        historyOpen = false
                      }
                    "
                  >
                    <div class="min-w-0">
                      <div class="truncate text-[length:var(--font-size-ui)] font-medium text-[var(--text-primary)]">
                        {{ ver.label }}
                      </div>
                      <div class="font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">
                        {{ ver.savedAt }}
                      </div>
                    </div>
                    <span class="shrink-0 font-mono text-[length:var(--font-size-micro)] text-[var(--text-subtle)]">
                      {{ ver.charCount }} 字
                    </span>
                  </button>
                </div>
              </div>
            </LPopover>

            <CopyIconButton :text="store.activePromptDoc.content" tooltip="复制" toast-title="已复制" />
          </template>

          <LIconButton label="撤销修改" tooltip="撤销" :disabled="!promptDirty" @click="revertPrompt">
            <RotateCcw class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
          </LIconButton>

          <LTooltip :text="promptDirty ? '保存' : '已保存'" shortcut="Ctrl+S">
            <LButton
              :variant="promptDirty ? 'primary' : 'secondary'"
              size="sm"
              :loading="store.savingPrompt"
              :disabled="!promptDirty"
              @click="savePrompt"
            >
              {{ store.savingPrompt ? '保存中…' : promptDirty ? '保存' : '已保存' }}
            </LButton>
          </LTooltip>

          <span class="mx-0.5 h-4 w-px bg-[var(--border-default)]" />

          <LTooltip :text="props.inspectorOpen ? '收起预览' : '上下文预览'" shortcut="Ctrl+\\">
            <button
              type="button"
              :aria-pressed="props.inspectorOpen"
              class="lunia-press inline-flex h-[var(--ctrl-sm)] items-center gap-1.5 rounded-[var(--radius-ctrl)] px-3 text-[length:var(--font-size-ui)] font-medium"
              :class="
                props.inspectorOpen
                  ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                  : 'text-[var(--text-secondary)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
              "
              @click="emit('toggleInspector')"
            >
              <Eye class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
              <span>上下文预览</span>
            </button>
          </LTooltip>
        </template>

        <LButton v-else variant="secondary" size="sm" :loading="store.loadingPrompts" @click="store.reloadFromBackend()">
          <RefreshCw v-if="!store.loadingPrompts" class="h-3.5 w-3.5" />
          <span>重新加载</span>
        </LButton>
      </div>

      <!-- CONFIG-BACKED ACTIONS (角色基本与回应 / 模型服务 / 平台接入 / 设置运行限制) -->
      <div v-else-if="isConfigMode" key="config" class="flex items-center gap-1">
        <template v-if="store.draftConfig">
          <button
            v-if="configErrors.length > 0 || store.hasLocalYamlErrors"
            type="button"
            class="lunia-press inline-flex h-[30px] items-center gap-1.5 rounded-[var(--radius-tag)] bg-[var(--status-danger-bg)] px-2.5 text-[length:var(--font-size-sm)] font-medium text-[var(--status-danger)]"
            @click="onClickConfigStatus"
          >
            <AlertCircle class="h-3.5 w-3.5" />
            <span>{{ store.hasLocalYamlErrors ? 'YAML 有误' : `${configErrors.length} 项错误` }}</span>
          </button>

          <button
            v-else-if="configWarnings.length > 0"
            type="button"
            class="lunia-press inline-flex h-[30px] items-center gap-1.5 rounded-[var(--radius-tag)] bg-[var(--status-warning-bg)] px-2.5 text-[length:var(--font-size-sm)] font-medium text-[var(--status-warning)]"
            @click="onClickConfigStatus"
          >
            <AlertTriangle class="h-3.5 w-3.5" />
            <span>{{ configWarnings.length }} 项提示</span>
          </button>

          <LPopover
            v-if="store.restartRequired"
            v-model:open="restartPopoverOpen"
            side="bottom"
            align="center"
            width-class="w-72"
          >
            <template #trigger>
              <button
                type="button"
                data-restart-required-pill="true"
                class="lunia-press inline-flex h-[30px] items-center gap-1 rounded-[var(--radius-tag)] bg-[var(--status-warning-bg)] px-2.5 text-[length:var(--font-size-sm)] font-medium text-[var(--status-warning)] hover:opacity-90"
              >
                <RotateCw class="h-3 w-3" />
                <span>需重启生效</span>
              </button>
            </template>
            <div class="space-y-2.5 text-[length:var(--font-size-sm)] leading-[var(--leading-body)] text-[var(--text-secondary)]">
              <div class="lunia-title text-[length:var(--font-size-ui)] text-[var(--text-primary)]">
                变更待重启生效
              </div>
              <p>配置或提示词已写入磁盘，需重启正在运行的角色子进程以加载最新内容。</p>
              <div v-if="canQuickRestart" class="flex justify-end pt-1">
                <LButton
                  variant="primary"
                  size="sm"
                  :loading="runtime.controlBusy"
                  @click="onRestartFromBanner"
                >
                  <RotateCw v-if="!runtime.controlBusy" class="h-3.5 w-3.5" />
                  <span>立即重启角色</span>
                </LButton>
              </div>
              <p v-else class="text-[var(--text-muted)]">角色当前未运行，下次启动时将自动加载最新内容。</p>
            </div>
          </LPopover>

          <span
            v-if="configErrors.length > 0 || configWarnings.length > 0 || store.hasLocalYamlErrors || store.restartRequired"
            class="mx-0.5 h-4 w-px bg-[var(--border-default)]"
          />

          <LTooltip text="变更对比" shortcut="Ctrl+D">
            <button
              type="button"
              aria-label="变更对比"
              :aria-pressed="store.configDiffOpen"
              class="lunia-press inline-flex h-[var(--ctrl-sm)] items-center gap-1.5 rounded-[var(--radius-ctrl)] px-3 text-[length:var(--font-size-ui)] font-medium"
              :class="
                store.configDiffOpen
                  ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                  : 'text-[var(--text-secondary)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
              "
              @click="store.configDiffOpen = !store.configDiffOpen"
            >
              <GitCompare class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
              <span>变更对比</span>
            </button>
          </LTooltip>

          <LIconButton
            label="撤销配置修改"
            tooltip="撤销修改"
            :disabled="!store.configDirty && !store.hasLocalYamlErrors"
            @click="store.resetConfigDraft()"
          >
            <RotateCcw class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
          </LIconButton>

          <LTooltip text="保存配置" shortcut="Ctrl+S">
            <LButton
              :variant="store.configDirty ? 'primary' : 'secondary'"
              size="sm"
              :loading="store.savingConfig"
              :disabled="!canSaveConfig"
              @click="saveConfig"
            >
              {{ store.savingConfig ? '保存中…' : store.configDirty ? '保存配置' : '已保存' }}
            </LButton>
          </LTooltip>
        </template>

        <LButton v-else variant="secondary" size="sm" :loading="store.loadingConfig" @click="store.reloadFromBackend()">
          <RefreshCw v-if="!store.loadingConfig" class="h-3.5 w-3.5" />
          <span>重新加载</span>
        </LButton>
      </div>

      <!-- RUNTIME LOGS ACTIONS -->
      <div v-else-if="props.section === 'runtime'" key="runtime" class="flex items-center gap-1">
        <template v-if="logsReady">
          <LTooltip :text="store.logsPaused ? `继续实时流（缓冲 ${store.pausedBuffer.length} 条）` : '暂停实时流'">
            <button
              type="button"
              :aria-label="store.logsPaused ? '继续实时流' : '暂停实时流'"
              class="lunia-press inline-flex h-[var(--ctrl-sm)] items-center gap-1 rounded-[var(--radius-ctrl)] px-2.5 text-[length:var(--font-size-sm)] font-medium"
              :class="
                store.logsPaused
                  ? 'bg-[var(--status-warning-bg)] text-[var(--status-warning)]'
                  : 'text-[var(--text-secondary)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
              "
              @click="store.toggleLogsPaused()"
            >
              <Play v-if="store.logsPaused" class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
              <Pause v-else class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
              <span v-if="store.logsPaused && store.pausedBuffer.length" class="font-mono text-[length:var(--font-size-micro)]">
                +{{ store.pausedBuffer.length }}
              </span>
            </button>
          </LTooltip>

          <LIconButton
            v-if="isMockMode"
            label="模拟正常轮次"
            tooltip="模拟对话轮次"
            @click="store.triggerSimulatedTurn()"
          >
            <Plus class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
          </LIconButton>

          <LButton v-if="isMockMode" variant="danger" size="sm" @click="store.triggerSimulatedError()">
            模拟异常
          </LButton>

          <LIconButton label="清空当前日志显示" tooltip="清空当前显示" @click="store.clearLogs()">
            <Trash2 class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
          </LIconButton>

          <span class="mx-0.5 h-4 w-px bg-[var(--border-default)]" />

          <LTooltip :text="props.inspectorOpen ? '收起检查器' : '轮次检查'" shortcut="Ctrl+\\">
            <button
              type="button"
              :aria-pressed="props.inspectorOpen"
              class="lunia-press inline-flex h-[var(--ctrl-sm)] items-center gap-1.5 rounded-[var(--radius-ctrl)] px-3 text-[length:var(--font-size-ui)] font-medium"
              :class="
                props.inspectorOpen
                  ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                  : 'text-[var(--text-secondary)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
              "
              @click="emit('toggleInspector')"
            >
              <Eye class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
              <span>轮次检查</span>
            </button>
          </LTooltip>
        </template>

        <LButton v-else variant="secondary" size="sm" :loading="system.checking" @click="probeManagement">
          <RefreshCw v-if="!system.checking" class="h-3.5 w-3.5" />
          <span>重新探测能力</span>
        </LButton>
      </div>

      <!-- SETTINGS ACTIONS (Security / Application status) -->
      <div v-else-if="props.section === 'settings'" key="settings" class="flex items-center gap-1.5">
        <span
          class="inline-flex h-[30px] items-center rounded-[var(--radius-tag)] px-2.5 text-[length:var(--font-size-sm)] font-medium"
          :class="
            system.isConnected
              ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
              : 'bg-[var(--status-danger-bg)] text-[var(--status-danger)]'
          "
        >
          {{ system.isConnected ? '管理服务已连接' : '管理服务离线' }}
        </span>

        <LButton variant="secondary" size="sm" :loading="system.checking" @click="probeManagement">
          <RefreshCw v-if="!system.checking" class="h-3.5 w-3.5" />
          <span>重新探测</span>
        </LButton>
      </div>

      <!-- PLUGINS ACTIONS -->
      <div v-else key="plugins" class="flex items-center gap-1">
        <LButton variant="secondary" size="sm" :loading="pluginStore.reloading" @click="pluginStore.reloadAll()">
          <RefreshCw v-if="!pluginStore.reloading" class="h-3.5 w-3.5" />
          <span>热重载扩展</span>
        </LButton>

        <span class="mx-0.5 h-4 w-px bg-[var(--border-default)]" />

        <LTooltip :text="props.inspectorOpen ? '收起详情' : '扩展详情'" shortcut="Ctrl+\\">
          <button
            type="button"
            :aria-pressed="props.inspectorOpen"
            class="lunia-press inline-flex h-[var(--ctrl-sm)] items-center gap-1.5 rounded-[var(--radius-ctrl)] px-3 text-[length:var(--font-size-ui)] font-medium"
            :class="
              props.inspectorOpen
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
            "
            @click="emit('toggleInspector')"
          >
            <Eye class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
            <span>扩展详情</span>
          </button>
        </LTooltip>
      </div>
    </Transition>

    <span class="mx-0.5 h-4 w-px bg-[var(--border-default)]" />

    <LIconButton label="命令面板" tooltip="命令面板" shortcut="Ctrl+K" tone="subtle" @click="store.commandOpen = true">
      <Command class="h-[15px] w-[15px]" :stroke-width="1.8" />
    </LIconButton>

    <LIconButton
      label="快捷键"
      :tooltip="isStudio ? '键盘与鼠标设置' : '快捷键'"
      :shortcut="isStudio ? 'F1' : '?'"
      tone="subtle"
      @click="openShortcuts"
    >
      <HelpCircle class="h-[var(--icon-sm)] w-[var(--icon-sm)]" :stroke-width="1.8" />
    </LIconButton>
  </LFloatingToolbar>
</template>
