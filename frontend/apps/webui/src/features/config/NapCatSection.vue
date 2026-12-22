<script setup lang="ts">
import { AlertTriangle, ArrowUpRight, Eye, EyeOff } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { LButton, LHelpPopover, LInput, LSelect, LStatusBadge } from '@lunia/ui'
import { isMockMode } from '@/config/runtimeMode'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'

type FilterMode = 'all' | 'allowlist' | 'block_all'
const QQ_ID_RE = /^[1-9][0-9]*$/

const store = useWorkspaceStore()
const runtime = useRuntimeStore()
const router = useRouter()
const replacingToken = ref(false)
const showToken = ref(false)
const groupIdInput = ref('')
const privateIdInput = ref('')
const groupInputError = ref<string | null>(null)
const privateInputError = ref<string | null>(null)
const uiFilterMode = ref<{ groups: FilterMode; private: FilterMode }>({
  groups: 'all',
  private: 'all',
})

function deriveFilterMode(list: string[] | null | undefined): FilterMode {
  if (list === null || list === undefined) return 'all'
  if (list.length === 0) return 'block_all'
  return 'allowlist'
}

function syncFilterModesFromDraft() {
  const filter = store.draftConfig?.napcat.eventFilter
  uiFilterMode.value = {
    groups: deriveFilterMode(filter?.groups),
    private: deriveFilterMode(filter?.private),
  }
}

watch(
  () => [store.configRevision, store.draftConfig] as const,
  () => {
    syncFilterModesFromDraft()
  },
  { immediate: true },
)

watch(
  () => [store.draftConfig?.napcat.eventFilter?.groups, store.draftConfig?.napcat.eventFilter?.private] as const,
  ([groups, priv]) => {
    for (const [kind, list] of [
      ['groups', groups],
      ['private', priv],
    ] as const) {
      if (list === null || list === undefined) {
        uiFilterMode.value[kind] = 'all'
      } else if (list.length > 0) {
        uiFilterMode.value[kind] = 'allowlist'
      } else if (uiFilterMode.value[kind] === 'all') {
        uiFilterMode.value[kind] = 'block_all'
      }
    }
  },
)

watch(
  () => [store.configRevision, store.hasPendingSecretMutations] as const,
  ([, pending]) => {
    if (!pending) {
      replacingToken.value = false
      showToken.value = false
    }
  },
)

const SECRET_KEY = 'napcat:token'

const tokenMutation = computed(() => store.getSecretMutation(SECRET_KEY))
const tokenInputValue = computed(() =>
  tokenMutation.value.action === 'replace' ? tokenMutation.value.value : '',
)

function fieldError(path: string): string | null {
  return store.configValidation.issues.find((i) => i.path === path && i.severity === 'error')?.message ?? null
}

function secretSourceLabel(source?: 'local' | 'environment' | 'none') {
  if (source === 'local') return '本地密钥'
  if (source === 'environment') return '环境变量'
  return '未配置'
}

const connectionBadge = computed(() => {
  if (runtime.status === 'stopped' || runtime.status === 'unavailable') {
    return { label: '角色未运行', tone: 'stopped' as const }
  }
  if (runtime.status === 'starting') {
    return { label: '连接建立中', tone: 'starting' as const }
  }
  if (runtime.status === 'failed') {
    return { label: '运行异常', tone: 'error' as const }
  }
  const nap = runtime.platforms.find((p) => p.name.toLowerCase().includes('napcat')) ?? runtime.platforms[0]
  if (!nap) return { label: '未上报连接状态', tone: 'neutral' as const }
  return nap.connected
    ? { label: '已连接', tone: 'running' as const }
    : { label: '未连接', tone: 'warning' as const }
})

const isLegacyUnfiltered = computed(
  () => store.draftConfig?.napcat.eventFilter === null,
)

function getFilterMode(kind: 'groups' | 'private'): FilterMode {
  return uiFilterMode.value[kind]
}

function enableEventFilter() {
  if (!store.draftConfig) return
  // Explicitly preserve unrestricted reception (`null`) until user chooses allowlist or block_all
  uiFilterMode.value = { groups: 'all', private: 'all' }
  store.draftConfig.napcat.eventFilter = {
    groups: null,
    private: null,
  }
}

function clearEventFilterToLegacy() {
  if (!store.draftConfig) return
  uiFilterMode.value = { groups: 'all', private: 'all' }
  store.draftConfig.napcat.eventFilter = null
}

function setFilterMode(kind: 'groups' | 'private', mode: FilterMode) {
  if (!store.draftConfig) return
  uiFilterMode.value[kind] = mode
  if (store.draftConfig.napcat.eventFilter === null) {
    store.draftConfig.napcat.eventFilter = { groups: null, private: null }
  }
  if (mode === 'all') {
    store.draftConfig.napcat.eventFilter[kind] = null
  } else if (mode === 'block_all') {
    store.draftConfig.napcat.eventFilter[kind] = []
  } else {
    const prev = store.draftConfig.napcat.eventFilter[kind]
    store.draftConfig.napcat.eventFilter[kind] = prev ? [...prev] : []
  }
}

function addFilterId(kind: 'groups' | 'private') {
  if (!store.draftConfig) return
  const raw = (kind === 'groups' ? groupIdInput.value : privateIdInput.value).trim()
  if (!raw) return
  if (!QQ_ID_RE.test(raw)) {
    const msg = `${kind === 'groups' ? '群号' : 'QQ 号'}必须为非零开头的纯数字`
    if (kind === 'groups') groupInputError.value = msg
    else privateInputError.value = msg
    return
  }
  if (kind === 'groups') groupInputError.value = null
  else privateInputError.value = null

  if (store.draftConfig.napcat.eventFilter === null) {
    store.draftConfig.napcat.eventFilter = { groups: null, private: null }
  }
  const cur = store.draftConfig.napcat.eventFilter[kind] ?? []
  if (!cur.includes(raw)) {
    store.draftConfig.napcat.eventFilter[kind] = [...cur, raw]
  }
  if (kind === 'groups') groupIdInput.value = ''
  else privateIdInput.value = ''
}

function removeFilterId(kind: 'groups' | 'private', id: string) {
  if (!store.draftConfig?.napcat.eventFilter) return
  const cur = store.draftConfig.napcat.eventFilter[kind]
  if (!cur) return
  store.draftConfig.napcat.eventFilter[kind] = cur.filter((v) => v !== id)
}

function startReplace() {
  store.resetSecretMutation(SECRET_KEY)
  replacingToken.value = true
}

function cancelReplace() {
  store.resetSecretMutation(SECRET_KEY)
  replacingToken.value = false
  showToken.value = false
}

function markClear() {
  replacingToken.value = false
  showToken.value = false
  store.setSecretClear(SECRET_KEY)
}

function undoClear() {
  store.resetSecretMutation(SECRET_KEY)
}

function goToActorResponseRules() {
  store.selectActorProfile()
  void router.push('/actor')
}
</script>

<template>
  <div v-if="store.draftConfig" class="space-y-6">
    <!-- Connection Status Strip -->
    <div class="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--surface-app)] px-4 py-3">
      <div class="flex flex-wrap items-center gap-2">
        <span class="lunia-title text-[length:var(--font-size-ui)] text-[var(--text-primary)]">QQ · NapCat</span>
        <LStatusBadge tone="neutral" size="xs" mono>OneBot v11 · 正向 WebSocket</LStatusBadge>
        <LStatusBadge :tone="connectionBadge.tone" size="xs" bordered>
          {{ connectionBadge.label }}
        </LStatusBadge>
      </div>
      <span class="font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">
        {{ store.draftConfig.napcat.adapterId || '未命名适配器' }}
      </span>
    </div>

    <!-- Connection Settings -->
    <div class="grid grid-cols-1 gap-6 sm:grid-cols-2">
      <label class="lunia-field block space-y-2 sm:col-span-2">
        <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">WebSocket 地址</span>
        <LInput
          v-model="store.draftConfig.napcat.url"
          mono
          placeholder="ws://127.0.0.1:3001"
          data-field-path="napcat.url"
          :invalid="Boolean(fieldError('napcat.url'))"
        />
        <p v-if="fieldError('napcat.url')" role="alert" class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
          {{ fieldError('napcat.url') }}
        </p>
      </label>

      <label class="lunia-field block space-y-2">
        <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">适配器标识</span>
        <LInput
          v-model="store.draftConfig.napcat.adapterId"
          mono
          data-field-path="napcat.adapter_id"
          :invalid="Boolean(fieldError('napcat.adapter_id'))"
        />
        <p
          v-if="fieldError('napcat.adapter_id')"
          role="alert"
          class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
        >
          {{ fieldError('napcat.adapter_id') }}
        </p>
      </label>

      <!-- Expected Login Account ID (DEC-008 / DEC-006) -->
      <div class="lunia-field space-y-2">
        <div class="inline-flex items-center gap-1">
          <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">预期登录 QQ 号</span>
          <LHelpPopover label="查看预期登录账号说明" title="预期登录账号（napcat.account_id）" side="top" align="start">
            <p>可选字段；填写后用于绑定该 NapCat 连接预期的机器人 QQ 账号，用于隔离不同账号的历史与媒体资源域。</p>
            <p class="text-[var(--text-muted)]">留空表示不显式校验登录账号；填写时必须为非零开头的纯数字。</p>
          </LHelpPopover>
        </div>
        <LInput
          v-model="store.draftConfig.napcat.accountId"
          mono
          placeholder="可选，例如 123456789"
          data-field-path="napcat.account_id"
          :invalid="Boolean(fieldError('napcat.account_id'))"
        />
        <p
          v-if="fieldError('napcat.account_id')"
          role="alert"
          class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
        >
          {{ fieldError('napcat.account_id') }}
        </p>
      </div>

      <!-- Direct NapCat Token UX -->
      <div class="lunia-field space-y-2 sm:col-span-2">
        <div class="flex items-center justify-between gap-2">
          <div class="inline-flex items-center gap-1">
            <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">接入鉴权 Token</span>
            <LHelpPopover label="查看 NapCat Token 与环境变量说明" title="鉴权 Token 与环境变量" side="top" align="start">
              <p>
                当前来源：<span class="font-mono text-[var(--text-primary)]">{{ secretSourceLabel(store.draftConfig.napcat.secretSource) }}</span>。
              </p>
              <p v-if="!isMockMode">
                外部环境变量引用（<code class="font-mono text-[var(--text-primary)]">token_env</code>）仅在磁盘
                <code class="font-mono text-[var(--text-primary)]">config.yaml</code> 中维护；修改 WebSocket 地址或适配器标识将自动解绑旧环境变量引用。
              </p>
              <label v-else class="lunia-field block space-y-1.5 pt-1">
                <span class="block text-[var(--text-secondary)]">鉴权环境变量（token_env）</span>
                <LInput v-model="store.draftConfig.napcat.tokenEnv" size="md" mono placeholder="NAPCAT_TOKEN" />
              </label>
            </LHelpPopover>
          </div>
          <span
            class="font-mono text-[length:var(--font-size-micro)]"
            :class="store.draftConfig.napcat.tokenConfigured ? 'text-[var(--text-muted)]' : 'text-[var(--status-warning)]'"
          >
            {{ secretSourceLabel(store.draftConfig.napcat.secretSource) }}
          </span>
        </div>

        <div
          v-if="tokenMutation.action === 'clear'"
          class="flex h-[var(--ctrl-lg)] items-center justify-between gap-2 rounded-[var(--radius-ctrl)] border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3 text-[length:var(--font-size-sm)] text-[var(--status-warning)]"
        >
          <span class="truncate">保存后将清除本地 Token</span>
          <button type="button" class="shrink-0 font-medium underline hover:opacity-80" @click="undoClear">
            撤销
          </button>
        </div>

        <div
          v-else-if="store.draftConfig.napcat.tokenConfigured && !replacingToken"
          class="flex h-[var(--ctrl-lg)] items-center justify-between gap-2 rounded-[var(--radius-ctrl)] border border-[var(--border-default)] bg-[var(--surface-app)] px-3"
        >
          <span class="truncate font-mono text-[length:var(--font-size-code)] text-[var(--text-primary)]">
            {{ store.draftConfig.napcat.tokenMasked }}
          </span>
          <div class="flex shrink-0 items-center gap-1">
            <button
              type="button"
              class="lunia-press rounded-[var(--radius-xs)] px-2 py-1 text-[length:var(--font-size-sm)] font-medium text-[var(--accent-primary)] hover:bg-[var(--accent-wash)]"
              @click="startReplace"
            >
              替换
            </button>
            <button
              v-if="store.draftConfig.napcat.secretSource === 'local' || isMockMode"
              type="button"
              class="lunia-press rounded-[var(--radius-xs)] px-2 py-1 text-[length:var(--font-size-sm)] font-medium text-[var(--status-danger)] hover:bg-[var(--status-danger-bg)]"
              @click="markClear"
            >
              清除
            </button>
          </div>
        </div>

        <div v-else class="flex items-center gap-1.5">
          <div class="relative min-w-0 flex-1">
            <LInput
              :model-value="tokenInputValue"
              :type="showToken ? 'text' : 'password'"
              mono
              autocomplete="off"
              placeholder="输入 NapCat Token（保存后自动清空）"
              class="!pr-10"
              @update:model-value="(val) => store.setSecretReplace(SECRET_KEY, String(val))"
            />
            <button
              type="button"
              :aria-label="showToken ? '隐藏 Token' : '显示 Token'"
              class="lunia-press absolute top-1/2 right-1.5 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-[var(--radius-xs)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
              @click="showToken = !showToken"
            >
              <EyeOff v-if="showToken" class="h-4 w-4" :stroke-width="1.8" />
              <Eye v-else class="h-4 w-4" :stroke-width="1.8" />
            </button>
          </div>
          <LButton v-if="store.draftConfig.napcat.tokenConfigured" variant="ghost" size="sm" @click="cancelReplace">
            取消
          </LButton>
        </div>
      </div>
    </div>

    <!-- Real DEC-006 Platform-Level Admission Filter (napcat.event_filter) -->
    <div class="space-y-4 border-t border-[var(--border-subtle)] pt-6">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="inline-flex items-center gap-1.5">
          <h2 class="lunia-title text-[length:var(--font-size-h2)] text-[var(--text-primary)]">
            平台级消息过滤
          </h2>
          <LHelpPopover label="查看平台级过滤说明" title="平台级消息过滤（napcat.event_filter）" side="top" align="start">
            <p>由 NapCat 适配器在事件进入总线前执行，决定哪些 QQ 群聊和私聊消息允许被接收并入库（对所有订阅者生效）。</p>
            <p class="text-[var(--text-muted)]">「不限」对应 <code class="font-mono text-[var(--text-secondary)]">null</code>，「拒收全部」对应空数组 <code class="font-mono text-[var(--text-secondary)]">[]</code>；角色是否回复仍由「角色 → 基本与回应」中的策略控制。</p>
          </LHelpPopover>
        </div>

        <button
          type="button"
          class="lunia-press inline-flex items-center gap-1 rounded-[var(--radius-xs)] px-2 py-1 text-[length:var(--font-size-sm)] font-medium text-[var(--accent-primary)] hover:bg-[var(--accent-wash)]"
          @click="goToActorResponseRules"
        >
          <span>角色感知与回应规则</span>
          <ArrowUpRight class="h-3.5 w-3.5" />
        </button>
      </div>

      <!-- Legacy unfiltered explicit warning (DEC-006 / legacy_filter) -->
      <div
        v-if="isLegacyUnfiltered"
        role="status"
        data-legacy-filter-warning="true"
        class="space-y-3 rounded-[var(--radius-md)] border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-4 py-3.5 text-[length:var(--font-size-sm)] text-[var(--status-warning)]"
      >
        <div class="flex items-start gap-2">
          <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0" />
          <div class="space-y-1">
            <p class="font-medium">当前平台连接未设置收取过滤，将接收全部 QQ 群聊与私聊消息。</p>
            <p class="opacity-90">
              旧版私聊白名单仅控制角色是否回复，不阻止非目标群消息与媒体入库。未明确配置前不会自动改写为空名单。
            </p>
          </div>
        </div>
        <div>
          <LButton variant="secondary" size="sm" @click="enableEventFilter">
            配置平台收取范围
          </LButton>
        </div>
      </div>

      <!-- Explicit Platform EventFilter Editor -->
      <div v-else class="space-y-5">
        <div class="grid grid-cols-1 gap-5 sm:grid-cols-2">
          <!-- Group Admission -->
          <div class="space-y-3 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--surface-app)] p-4">
            <div class="flex items-center justify-between gap-2">
              <span class="text-[length:var(--font-size-body)] font-medium text-[var(--text-primary)]">群聊收取范围</span>
              <span class="font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">event_filter.groups</span>
            </div>

            <LSelect
              :model-value="getFilterMode('groups')"
              size="md"
              aria-label="群聊收取模式"
              @update:model-value="(val) => setFilterMode('groups', val as FilterMode)"
            >
              <option value="all">不限（接收全部群聊）</option>
              <option value="allowlist">仅接收指定群号</option>
              <option value="block_all">拒收全部群聊</option>
            </LSelect>

            <div v-if="getFilterMode('groups') === 'allowlist'" class="space-y-2 pt-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span
                  v-for="gid in store.draftConfig.napcat.eventFilter?.groups ?? []"
                  :key="gid"
                  class="lunia-chip-tactile inline-flex items-center gap-1.5 rounded-[var(--radius-tag)] border border-[var(--border-default)] bg-[var(--surface-panel)] px-2 py-0.5 font-mono text-[length:var(--font-size-sm)] text-[var(--text-primary)]"
                >
                  <span>{{ gid }}</span>
                  <button
                    type="button"
                    :aria-label="`移除群号 ${gid}`"
                    class="text-[var(--text-subtle)] hover:text-[var(--status-danger)]"
                    @click="removeFilterId('groups', gid)"
                  >
                    ×
                  </button>
                </span>
                <span
                  v-if="(store.draftConfig.napcat.eventFilter?.groups ?? []).length === 0"
                  class="text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
                >
                  尚未添加群号（保存时为空列表将拒收全部群聊）
                </span>
              </div>

              <div class="flex items-center gap-1.5">
                <LInput
                  v-model="groupIdInput"
                  size="md"
                  mono
                  placeholder="输入群号回车"
                  data-field-path="napcat.event_filter.groups"
                  :invalid="Boolean(groupInputError || fieldError('napcat.event_filter.groups'))"
                  @input="groupInputError = null"
                  @keydown.enter.prevent="addFilterId('groups')"
                />
                <LButton variant="ghost" size="sm" @click="addFilterId('groups')">添加</LButton>
              </div>
              <p
                v-if="groupInputError || fieldError('napcat.event_filter.groups')"
                role="alert"
                class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
              >
                {{ groupInputError || fieldError('napcat.event_filter.groups') }}
              </p>
            </div>
          </div>

          <!-- Private Admission -->
          <div class="space-y-3 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--surface-app)] p-4">
            <div class="flex items-center justify-between gap-2">
              <span class="text-[length:var(--font-size-body)] font-medium text-[var(--text-primary)]">私聊收取范围</span>
              <span class="font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">event_filter.private</span>
            </div>

            <LSelect
              :model-value="getFilterMode('private')"
              size="md"
              aria-label="私聊收取模式"
              @update:model-value="(val) => setFilterMode('private', val as FilterMode)"
            >
              <option value="all">不限（接收全部私聊）</option>
              <option value="allowlist">仅接收指定 QQ 号</option>
              <option value="block_all">拒收全部私聊</option>
            </LSelect>

            <div v-if="getFilterMode('private') === 'allowlist'" class="space-y-2 pt-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span
                  v-for="uid in store.draftConfig.napcat.eventFilter?.private ?? []"
                  :key="uid"
                  class="lunia-chip-tactile inline-flex items-center gap-1.5 rounded-[var(--radius-tag)] border border-[var(--border-default)] bg-[var(--surface-panel)] px-2 py-0.5 font-mono text-[length:var(--font-size-sm)] text-[var(--text-primary)]"
                >
                  <span>{{ uid }}</span>
                  <button
                    type="button"
                    :aria-label="`移除私聊 QQ ${uid}`"
                    class="text-[var(--text-subtle)] hover:text-[var(--status-danger)]"
                    @click="removeFilterId('private', uid)"
                  >
                    ×
                  </button>
                </span>
                <span
                  v-if="(store.draftConfig.napcat.eventFilter?.private ?? []).length === 0"
                  class="text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
                >
                  尚未添加 QQ 号（保存时为空列表将拒收全部私聊）
                </span>
              </div>

              <div class="flex items-center gap-1.5">
                <LInput
                  v-model="privateIdInput"
                  size="md"
                  mono
                  placeholder="输入 QQ 号回车"
                  data-field-path="napcat.event_filter.private"
                  :invalid="Boolean(privateInputError || fieldError('napcat.event_filter.private'))"
                  @input="privateInputError = null"
                  @keydown.enter.prevent="addFilterId('private')"
                />
                <LButton variant="ghost" size="sm" @click="addFilterId('private')">添加</LButton>
              </div>
              <p
                v-if="privateInputError || fieldError('napcat.event_filter.private')"
                role="alert"
                class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
              >
                {{ privateInputError || fieldError('napcat.event_filter.private') }}
              </p>
            </div>
          </div>
        </div>

        <div class="flex justify-end">
          <button
            type="button"
            class="text-[length:var(--font-size-sm)] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:underline"
            @click="clearEventFilterToLegacy"
          >
            暂不配置平台过滤（恢复未限制接收）
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
