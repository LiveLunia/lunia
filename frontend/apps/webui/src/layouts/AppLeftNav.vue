<script setup lang="ts">
import {
  Blocks,
  Layers,
  Link2,
  LockKeyhole,
  LogOut,
  PanelLeftClose,
  Settings,
  Terminal,
  UserRound,
  Workflow,
} from 'lucide-vue-next'
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { LFloatingPanel, LTooltip } from '@lunia/ui'
import { isMockMode } from '@/config/runtimeMode'
import CharacterStatusCard from '@/layouts/CharacterStatusCard.vue'
import { useAuthStore } from '@/stores/authStore'
import { usePluginStore } from '@/stores/pluginStore'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type {
  LogChannel,
  ModelsSubSection,
  PlatformSubSection,
  PromptModuleId,
  SettingsSubSection,
  StudioSection,
  WorkspaceSection,
} from '@/types/lunia'
import type { PluginFilter } from '@/types/plugin'

const props = withDefaults(
  defineProps<{
    section: WorkspaceSection
    canCollapse?: boolean
  }>(),
  { canCollapse: false },
)

const emit = defineEmits<{
  navigate: [next: WorkspaceSection]
  collapse: []
  preloadGraph: []
}>()

const store = useWorkspaceStore()
const pluginStore = usePluginStore()
const auth = useAuthStore()
const runtime = useRuntimeStore()
const router = useRouter()

const isStudio = computed(() => props.section.startsWith('studio-'))

const promptItems = computed<Array<{ id: PromptModuleId; label: string }>>(() => {
  const base: Array<{ id: PromptModuleId; label: string }> = [
    { id: 'system', label: 'System' },
    { id: 'personality', label: 'Personality' },
    { id: 'perception', label: 'Perception' },
    { id: 'xmlite', label: 'XMLite' },
  ]
  if (isMockMode) {
    base.push({ id: 'injections', label: 'Injections' })
  }
  return base
})

const modelItems: Array<{ id: ModelsSubSection; label: string }> = [
  { id: 'providers', label: '服务商' },
  { id: 'models', label: '模型目录' },
]

const platformItems: Array<{ id: PlatformSubSection; label: string }> = [
  { id: 'napcat', label: 'QQ · NapCat' },
]

const logItems: Array<{ id: 'all' | LogChannel; label: string }> = [
  { id: 'all', label: '全部日志' },
  { id: 'perception', label: '感知' },
  { id: 'llm', label: 'LLM' },
  { id: 'runtime', label: '运行' },
  { id: 'error', label: '异常' },
]

const settingsItems: Array<{ id: SettingsSubSection; label: string }> = [
  { id: 'security', label: '安全与认证' },
  { id: 'application', label: '显示与服务' },
]

const pluginItems: Array<{ id: PluginFilter; label: string }> = [
  { id: 'all', label: '全部扩展' },
  { id: 'workflow', label: '工作流' },
  { id: 'code', label: '代码插件' },
  { id: 'disabled', label: '已停用' },
]

const studioItems: Array<{ id: StudioSection; label: string }> = [
  { id: 'studio-graph', label: '节点编辑器' },
  { id: 'studio-lab', label: 'Lab' },
  { id: 'studio-benchmark', label: 'Benchmark' },
]

function selectActorProfile() {
  store.selectActorProfile()
  if (props.section !== 'actor') emit('navigate', 'actor')
}

function selectActorContext() {
  store.selectActorContext()
  if (props.section !== 'actor') emit('navigate', 'actor')
}

function selectPrompt(id: PromptModuleId) {
  store.selectPromptModule(id)
  if (props.section !== 'actor') emit('navigate', 'actor')
}

function selectModelsTab(id: ModelsSubSection) {
  store.selectModelsTab(id)
  if (props.section !== 'models') emit('navigate', 'models')
}

function selectPlatformTab(id: PlatformSubSection) {
  store.selectPlatformTab(id)
  if (props.section !== 'platforms') emit('navigate', 'platforms')
}

function selectLogChannel(id: 'all' | LogChannel) {
  store.logChannel = id
  if (props.section !== 'runtime') emit('navigate', 'runtime')
}

function selectSettingsTab(id: SettingsSubSection) {
  store.selectSettingsTab(id)
  if (props.section !== 'settings') emit('navigate', 'settings')
}

function selectPluginFilter(id: PluginFilter) {
  pluginStore.filter = id
  if (props.section !== 'plugins') emit('navigate', 'plugins')
}

function openStudioPrimary() {
  if (!isStudio.value) emit('navigate', 'studio-graph')
}

async function openLogin() {
  if (auth.isAuthenticated) {
    await auth.logout()
    runtime.reset()
    store.resetSessionState()
  }
  void router.push('/login')
}
</script>

<template>
  <!-- Two Independent Stacked Floating Cards: Standalone Character Status Card + Standalone White Navigation Card -->
  <div class="flex w-full flex-col gap-3 select-none">
    <CharacterStatusCard />

    <LFloatingPanel as="aside" aria-label="主导航栏" class="w-full p-3">
      <nav aria-label="工作区导航" class="space-y-1">
        <!-- 1. Character (Identity, Model Selection, Response Rules & Prompts) -->
        <div>
          <button
            type="button"
            :aria-expanded="props.section === 'actor'"
            class="lunia-press lunia-nav-primary flex h-[var(--ctrl-lg)] w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 text-[length:var(--font-size-nav-1)]"
            :class="
              props.section === 'actor'
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)] hover:text-[var(--text-primary)]'
            "
            @click="emit('navigate', 'actor')"
          >
            <UserRound class="h-[var(--icon-md)] w-[var(--icon-md)] shrink-0" :stroke-width="1.8" />
            <span>角色</span>
            <span
              v-if="store.hasActorDirty"
              class="ml-auto font-sans text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
            >
              已改
            </span>
          </button>

          <div class="lunia-accordion" :data-open="props.section === 'actor'">
            <div>
              <div class="mt-1 space-y-0.5 pb-1">
                <button
                  type="button"
                  class="lunia-press lunia-nav-secondary flex h-[34px] w-full items-center justify-between rounded-[var(--radius-sm)] pr-3 pl-9 text-left text-[length:var(--font-size-nav-2)]"
                  :class="
                    store.activeActorMode === 'profile'
                      ? 'bg-[var(--surface-app)] text-[var(--accent-primary)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]/80 hover:text-[var(--text-primary)]'
                  "
                  @click="selectActorProfile"
                >
                  <span class="truncate">基本与回应</span>
                  <span
                    v-if="store.dirtyConfigSections.has('actor')"
                    class="text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
                  >
                    •
                  </span>
                </button>

                <button
                  type="button"
                  class="lunia-press lunia-nav-secondary flex h-[34px] w-full items-center justify-between rounded-[var(--radius-sm)] pr-3 pl-9 text-left text-[length:var(--font-size-nav-2)]"
                  :class="
                    store.activeActorMode === 'context'
                      ? 'bg-[var(--surface-app)] text-[var(--accent-primary)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]/80 hover:text-[var(--text-primary)]'
                  "
                  @click="selectActorContext"
                >
                  <span class="truncate">上下文</span>
                  <span
                    v-if="store.dirtyConfigSections.has('actor_context')"
                    class="text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
                  >
                    •
                  </span>
                </button>

                <div class="px-9 pt-1.5 pb-0.5 text-[length:var(--font-size-micro)] text-[var(--text-subtle)]">
                  提示词
                </div>

                <button
                  v-for="item in promptItems"
                  :key="item.id"
                  type="button"
                  class="lunia-press lunia-nav-secondary flex h-[34px] w-full items-center justify-between rounded-[var(--radius-sm)] pr-3 pl-9 text-left text-[length:var(--font-size-nav-2)]"
                  :class="
                    store.activeActorMode === 'prompts' && store.activePromptId === item.id
                      ? 'bg-[var(--surface-app)] text-[var(--accent-primary)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]/80 hover:text-[var(--text-primary)]'
                  "
                  @click="selectPrompt(item.id)"
                >
                  <span class="truncate">{{ item.label }}</span>
                  <span
                    v-if="store.dirtyPromptIds.has(item.id)"
                    class="text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
                  >
                    •
                  </span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- 2. Model Services (Providers & Model Catalog) -->
        <div>
          <button
            type="button"
            :aria-expanded="props.section === 'models'"
            class="lunia-press lunia-nav-primary flex h-[var(--ctrl-lg)] w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 text-[length:var(--font-size-nav-1)]"
            :class="
              props.section === 'models'
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)] hover:text-[var(--text-primary)]'
            "
            @click="emit('navigate', 'models')"
          >
            <Layers class="h-[var(--icon-md)] w-[var(--icon-md)] shrink-0" :stroke-width="1.8" />
            <span>模型服务</span>
            <span
              v-if="store.hasModelsDirty"
              class="ml-auto font-sans text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
            >
              已改
            </span>
          </button>

          <div class="lunia-accordion" :data-open="props.section === 'models'">
            <div>
              <div class="mt-1 space-y-0.5 pb-1">
                <button
                  v-for="item in modelItems"
                  :key="item.id"
                  type="button"
                  class="lunia-press lunia-nav-secondary flex h-[34px] w-full items-center justify-between rounded-[var(--radius-sm)] pr-3 pl-9 text-left text-[length:var(--font-size-nav-2)]"
                  :class="
                    !store.configDiffOpen && store.activeModelsTab === item.id
                      ? 'bg-[var(--surface-app)] text-[var(--accent-primary)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]/80 hover:text-[var(--text-primary)]'
                  "
                  @click="selectModelsTab(item.id)"
                >
                  <span class="truncate">{{ item.label }}</span>
                  <span
                    v-if="store.dirtyConfigSections.has(item.id)"
                    class="text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
                  >
                    •
                  </span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- 3. Platform Access (Platform-neutral top level; NapCat is concrete connection entry) -->
        <div>
          <button
            type="button"
            :aria-expanded="props.section === 'platforms'"
            class="lunia-press lunia-nav-primary flex h-[var(--ctrl-lg)] w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 text-[length:var(--font-size-nav-1)]"
            :class="
              props.section === 'platforms'
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)] hover:text-[var(--text-primary)]'
            "
            @click="emit('navigate', 'platforms')"
          >
            <Link2 class="h-[var(--icon-md)] w-[var(--icon-md)] shrink-0" :stroke-width="1.8" />
            <span>平台接入</span>
            <span
              v-if="store.hasPlatformsDirty"
              class="ml-auto font-sans text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
            >
              已改
            </span>
          </button>

          <div class="lunia-accordion" :data-open="props.section === 'platforms'">
            <div>
              <div class="mt-1 space-y-0.5 pb-1">
                <button
                  v-for="item in platformItems"
                  :key="item.id"
                  type="button"
                  class="lunia-press lunia-nav-secondary flex h-[34px] w-full items-center justify-between rounded-[var(--radius-sm)] pr-3 pl-9 text-left text-[length:var(--font-size-nav-2)]"
                  :class="
                    !store.configDiffOpen && store.activePlatformTab === item.id
                      ? 'bg-[var(--surface-app)] text-[var(--accent-primary)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]/80 hover:text-[var(--text-primary)]'
                  "
                  @click="selectPlatformTab(item.id)"
                >
                  <span class="truncate">{{ item.label }}</span>
                  <span
                    v-if="store.dirtyConfigSections.has(item.id)"
                    class="text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
                  >
                    •
                  </span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- 4. Runtime Logs -->
        <div>
          <button
            type="button"
            :aria-expanded="props.section === 'runtime'"
            class="lunia-press lunia-nav-primary flex h-[var(--ctrl-lg)] w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 text-[length:var(--font-size-nav-1)]"
            :class="
              props.section === 'runtime'
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)] hover:text-[var(--text-primary)]'
            "
            @click="emit('navigate', 'runtime')"
          >
            <Terminal class="h-[var(--icon-md)] w-[var(--icon-md)] shrink-0" :stroke-width="1.8" />
            <span>运行日志</span>
          </button>

          <div class="lunia-accordion" :data-open="props.section === 'runtime'">
            <div>
              <div class="mt-1 space-y-0.5 pb-1">
                <button
                  v-for="item in logItems"
                  :key="item.id"
                  type="button"
                  class="lunia-press lunia-nav-secondary flex h-[34px] w-full items-center justify-between rounded-[var(--radius-sm)] pr-3 pl-9 text-left text-[length:var(--font-size-nav-2)]"
                  :class="
                    store.logChannel === item.id
                      ? 'bg-[var(--surface-app)] text-[var(--accent-primary)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]/80 hover:text-[var(--text-primary)]'
                  "
                  @click="selectLogChannel(item.id)"
                >
                  <span class="truncate">{{ item.label }}</span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- 5. Settings (Security & Auth, Framework Limits, Application Status) -->
        <div>
          <button
            type="button"
            :aria-expanded="props.section === 'settings'"
            class="lunia-press lunia-nav-primary flex h-[var(--ctrl-lg)] w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 text-[length:var(--font-size-nav-1)]"
            :class="
              props.section === 'settings'
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)] hover:text-[var(--text-primary)]'
            "
            @click="emit('navigate', 'settings')"
          >
            <Settings class="h-[var(--icon-md)] w-[var(--icon-md)] shrink-0" :stroke-width="1.8" />
            <span>设置</span>
            <span
              v-if="store.hasSettingsApplicationDirty"
              class="ml-auto font-sans text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
            >
              已改
            </span>
          </button>

          <div class="lunia-accordion" :data-open="props.section === 'settings'">
            <div>
              <div class="mt-1 space-y-0.5 pb-1">
                <button
                  v-for="item in settingsItems"
                  :key="item.id"
                  type="button"
                  class="lunia-press lunia-nav-secondary flex h-[34px] w-full items-center justify-between rounded-[var(--radius-sm)] pr-3 pl-9 text-left text-[length:var(--font-size-nav-2)]"
                  :class="
                    store.activeSettingsTab === item.id
                      ? 'bg-[var(--surface-app)] text-[var(--accent-primary)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]/80 hover:text-[var(--text-primary)]'
                  "
                  @click="selectSettingsTab(item.id)"
                >
                  <span class="truncate">{{ item.label }}</span>
                  <span
                    v-if="item.id === 'application' && store.hasSettingsApplicationDirty"
                    class="text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)]"
                  >
                    •
                  </span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- Dev Mock Mode only: Plugins & Studio (DEC-005 preserved) -->
        <div v-if="isMockMode">
          <button
            type="button"
            :aria-expanded="props.section === 'plugins'"
            class="lunia-press lunia-nav-primary flex h-[var(--ctrl-lg)] w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 text-[length:var(--font-size-nav-1)]"
            :class="
              props.section === 'plugins'
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)] hover:text-[var(--text-primary)]'
            "
            @click="emit('navigate', 'plugins')"
          >
            <Blocks class="h-[var(--icon-md)] w-[var(--icon-md)] shrink-0" :stroke-width="1.8" />
            <span>插件扩展</span>
          </button>

          <div class="lunia-accordion" :data-open="props.section === 'plugins'">
            <div>
              <div class="mt-1 space-y-0.5 pb-1">
                <button
                  v-for="item in pluginItems"
                  :key="item.id"
                  type="button"
                  class="lunia-press lunia-nav-secondary flex h-[34px] w-full items-center justify-between rounded-[var(--radius-sm)] pr-3 pl-9 text-left text-[length:var(--font-size-nav-2)]"
                  :class="
                    pluginStore.filter === item.id
                      ? 'bg-[var(--surface-app)] text-[var(--accent-primary)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]/80 hover:text-[var(--text-primary)]'
                  "
                  @click="selectPluginFilter(item.id)"
                >
                  <span class="truncate">{{ item.label }}</span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <div v-if="isMockMode">
          <button
            type="button"
            :aria-expanded="isStudio"
            class="lunia-press lunia-nav-primary flex h-[var(--ctrl-lg)] w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 text-[length:var(--font-size-nav-1)]"
            :class="
              isStudio
                ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)] hover:text-[var(--text-primary)]'
            "
            @pointerenter="emit('preloadGraph')"
            @focus="emit('preloadGraph')"
            @click="openStudioPrimary"
          >
            <Workflow class="h-[var(--icon-md)] w-[var(--icon-md)] shrink-0" :stroke-width="1.8" />
            <span>Studio</span>
          </button>

          <div class="lunia-accordion" :data-open="isStudio">
            <div>
              <div class="mt-1 space-y-0.5 pb-1">
                <button
                  v-for="item in studioItems"
                  :key="item.id"
                  type="button"
                  class="lunia-press lunia-nav-secondary flex h-[34px] w-full items-center justify-between rounded-[var(--radius-sm)] pr-3 pl-9 text-left text-[length:var(--font-size-nav-2)]"
                  :class="
                    props.section === item.id
                      ? 'bg-[var(--surface-app)] text-[var(--accent-primary)]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]/80 hover:text-[var(--text-primary)]'
                  "
                  @pointerenter="item.id === 'studio-graph' ? emit('preloadGraph') : undefined"
                  @focus="item.id === 'studio-graph' ? emit('preloadGraph') : undefined"
                  @click="emit('navigate', item.id)"
                >
                  <span class="truncate">{{ item.label }}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </nav>

      <div class="my-3 h-px bg-[var(--border-subtle)]" />

      <!-- Quiet Session Switch & Optional Graph D1->D2 Collapse -->
      <div class="flex items-center gap-1">
        <button
          type="button"
          class="lunia-press flex h-[34px] min-w-0 flex-1 items-center gap-2.5 rounded-[var(--radius-sm)] px-3 text-[length:var(--font-size-sm)] font-medium text-[var(--text-muted)] hover:bg-[var(--surface-app)] hover:text-[var(--text-primary)]"
          @click="openLogin"
        >
          <LogOut v-if="auth.isAuthenticated" class="h-3.5 w-3.5 shrink-0" :stroke-width="1.8" />
          <LockKeyhole v-else class="h-3.5 w-3.5 shrink-0" :stroke-width="1.8" />
          <span class="truncate">{{ auth.isAuthenticated ? '退出登录' : '登录验证' }}</span>
        </button>

        <LTooltip v-if="props.canCollapse" text="收起导航栏">
          <button
            type="button"
            aria-label="收起导航栏"
            class="lunia-press flex h-[34px] w-[34px] shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-[var(--surface-app)] hover:text-[var(--text-primary)]"
            @click="emit('collapse')"
          >
            <PanelLeftClose class="h-4 w-4" :stroke-width="1.8" />
          </button>
        </LTooltip>
      </div>
    </LFloatingPanel>
  </div>
</template>
