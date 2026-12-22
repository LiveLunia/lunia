<script setup lang="ts">
import { Check, Code2, Eye, EyeOff, Play, Plus, Trash2 } from 'lucide-vue-next'
import { ref, toRaw, watch } from 'vue'
import { LButton, LHelpPopover, LIconButton, LInput, LStatusBadge, LSwitch } from '@lunia/ui'
import { isMockMode } from '@/config/runtimeMode'
import LocalYamlFrame from '@/features/config/LocalYamlFrame.vue'
import { luniaService } from '@/services/luniaService'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { ProviderConfig } from '@/types/lunia'

const store = useWorkspaceStore()
const testingProviderId = ref<string | null>(null)
const replacingSecretIds = ref<Set<string>>(new Set())
const visibleSecretIds = ref<Set<string>>(new Set())

// Collapse secret edit inputs cleanly after save / reload / reset
watch(
  () => [store.configRevision, store.hasPendingSecretMutations] as const,
  ([, pending]) => {
    if (!pending) {
      replacingSecretIds.value = new Set()
      visibleSecretIds.value = new Set()
    }
  },
)

// Stable row keys so renaming a provider alias never blurs its input
const rowKeyMap = new WeakMap<ProviderConfig, number>()
let rowKeySeq = 1
function providerRowKey(p: ProviderConfig): number {
  const raw = toRaw(p)
  let k = rowKeyMap.get(raw)
  if (!k) {
    k = rowKeySeq++
    rowKeyMap.set(raw, k)
  }
  return k
}

function secretKey(providerId: string) {
  return `provider:${providerId}`
}

function providerDraftKey(providerId: string) {
  return `prov:${providerId}`
}

function providerYamlState(providerId: string) {
  return store.getLocalYamlDraft(providerDraftKey(providerId))
}

function providerYamlText(providerId: string): string {
  if (!store.draftConfig) return ''
  const draft = providerYamlState(providerId)
  if (draft.error) return draft.text
  return luniaService.providerToYaml(store.draftConfig, providerId)
}

function toggleProviderYaml(providerId: string) {
  if (!store.draftConfig) return
  store.openLocalYaml(
    providerDraftKey(providerId),
    luniaService.providerToYaml(store.draftConfig, providerId),
  )
}

function onProviderYamlEdit(providerId: string, val: string) {
  store.updateLocalYaml(providerDraftKey(providerId), val, (s) =>
    store.applyProviderYaml(providerId, s),
  )
}

function revertProviderYaml(providerId: string) {
  if (!store.draftConfig) return
  store.revertLocalYaml(
    providerDraftKey(providerId),
    luniaService.providerToYaml(store.draftConfig, providerId),
  )
}

function modelsUsingProvider(providerId: string) {
  return store.draftConfig?.llm.models.filter((m) => m.provider === providerId) ?? []
}

function isActorChatModel(alias: string) {
  return Boolean(alias) && store.draftConfig?.actor.chatModel === alias
}

function fieldIssue(path: string) {
  return store.configValidation.issues.find((i) => i.path === path && i.severity === 'error')
}

function providerIdError(p: ProviderConfig): string | null {
  const pid = p.id.trim()
  if (!pid) return '服务商标识不能为空'
  const count = (store.draftConfig?.llm.providers ?? []).filter((item) => item.id.trim() === pid).length
  if (count > 1) return `存在重复的服务商标识 "${pid}"`
  return null
}

async function onTestProvider(id: string) {
  testingProviderId.value = id
  await store.testProvider(id)
  testingProviderId.value = null
}

function renameProviderId(p: ProviderConfig, rawNext: string) {
  const prevId = p.id
  const nextId = rawNext
  if (prevId === nextId) return
  const prevMut = store.getSecretMutation(secretKey(prevId))
  p.id = nextId
  if (!isMockMode) p.name = nextId
  if (prevMut.action !== 'keep') {
    store.resetSecretMutation(secretKey(prevId))
    if (prevMut.action === 'replace') store.setSecretReplace(secretKey(nextId), prevMut.value)
    else store.setSecretClear(secretKey(nextId))
  }
  if (replacingSecretIds.value.has(prevId)) {
    const next = new Set(replacingSecretIds.value)
    next.delete(prevId)
    next.add(nextId)
    replacingSecretIds.value = next
  }
}

function removeProvider(target: ProviderConfig) {
  if (!store.draftConfig) return
  const targetRaw = toRaw(target)
  store.resetSecretMutation(secretKey(target.id))
  store.draftConfig.llm.providers = store.draftConfig.llm.providers.filter((p) => toRaw(p) !== targetRaw)
}

function secretValueFor(providerId: string): string {
  const mut = store.getSecretMutation(secretKey(providerId))
  return mut.action === 'replace' ? mut.value : ''
}

function startReplaceSecret(providerId: string) {
  store.resetSecretMutation(secretKey(providerId))
  const next = new Set(replacingSecretIds.value)
  next.add(providerId)
  replacingSecretIds.value = next
}

function cancelReplaceSecret(providerId: string) {
  store.resetSecretMutation(secretKey(providerId))
  const next = new Set(replacingSecretIds.value)
  next.delete(providerId)
  replacingSecretIds.value = next
  const vis = new Set(visibleSecretIds.value)
  vis.delete(providerId)
  visibleSecretIds.value = vis
}

function markClearSecret(providerId: string) {
  const next = new Set(replacingSecretIds.value)
  next.delete(providerId)
  replacingSecretIds.value = next
  store.setSecretClear(secretKey(providerId))
}

function undoClearSecret(providerId: string) {
  store.resetSecretMutation(secretKey(providerId))
}

function toggleSecretVisible(providerId: string) {
  const next = new Set(visibleSecretIds.value)
  if (next.has(providerId)) next.delete(providerId)
  else next.add(providerId)
  visibleSecretIds.value = next
}

function secretSourceLabel(source?: 'local' | 'environment' | 'none') {
  if (source === 'local') return '本地密钥'
  if (source === 'environment') return '环境变量'
  return '未配置'
}
</script>

<template>
  <div v-if="store.draftConfig" class="divide-y divide-[var(--border-subtle)]">
    <div
      v-for="p in store.draftConfig.llm.providers"
      :key="providerRowKey(p)"
      :data-provider-id="p.id"
      class="lunia-surface-tactile -mx-4 rounded-[var(--radius-md)] px-4 py-5 transition-[opacity,background-color] first:pt-3"
      :class="[
        p.enabled === false ? 'opacity-70' : '',
        store.highlightedProviderId === p.id ? 'bg-[var(--accent-wash)]/55' : '',
      ]"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <LSwitch
            :model-value="p.enabled !== false"
            :aria-label="`启用服务商 ${p.id}`"
            @update:model-value="(val) => (p.enabled = val)"
          />

          <input
            v-if="isMockMode"
            v-model="p.name"
            type="text"
            aria-label="服务商名称"
            class="lunia-title lunia-heading-tactile h-[34px] w-48 rounded-[var(--radius-ctrl)] border border-transparent bg-transparent px-1.5 text-[length:var(--font-size-editor)] text-[var(--text-primary)] transition-[border-color,background-color,color] duration-[135ms] hover:border-[var(--border-default)] hover:bg-[var(--surface-panel)] focus:border-[var(--border-focus)] focus:bg-[var(--surface-panel)] focus:text-[var(--text-primary)] focus:outline-none"
          />
          <input
            v-else
            :value="p.id"
            type="text"
            aria-label="服务商标识"
            placeholder="provider_alias"
            :data-field-path="p.id.trim() ? `llm.providers.${p.id.trim()}` : 'llm.providers'"
            class="lunia-title lunia-heading-tactile h-[34px] w-44 rounded-[var(--radius-ctrl)] border bg-transparent px-1.5 font-mono text-[length:var(--font-size-nav-1)] text-[var(--text-primary)] transition-[border-color,background-color,color] duration-[135ms] hover:bg-[var(--surface-panel)] focus:bg-[var(--surface-panel)] focus:outline-none"
            :class="
              providerIdError(p)
                ? 'border-[var(--status-danger)] focus:border-[var(--status-danger)]'
                : 'border-transparent hover:border-[var(--border-default)] focus:border-[var(--border-focus)]'
            "
            @input="(e) => renameProviderId(p, (e.target as HTMLInputElement).value)"
          />

          <span v-if="isMockMode" class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
            {{ p.id }}
          </span>

          <LStatusBadge tone="neutral" size="xs" mono>OpenAI Compatible</LStatusBadge>
          <LStatusBadge v-if="p.enabled === false" tone="neutral" size="xs">已禁用</LStatusBadge>

          <!-- Direct jump chips to models referencing this provider -->
          <button
            v-for="(m, aliasIdx) in modelsUsingProvider(p.id)"
            :key="`${aliasIdx}-${m.alias}`"
            type="button"
            :title="`前往模型目录查看 ${m.alias || '未命名'} (${m.modelId || '未填写模型 ID'})`"
            class="lunia-press inline-flex items-center gap-1 rounded-[var(--radius-tag)] bg-[var(--accent-wash)] px-2 py-0.5 font-mono text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)] hover:bg-[var(--accent-wash-hover)]"
            @click="store.focusModelInCatalog(m.alias)"
          >
            <span>{{ m.alias || '未命名' }}</span>
            <span v-if="isActorChatModel(m.alias)" class="font-sans text-[10px] opacity-80">· 角色主模型</span>
          </button>
        </div>

        <div class="flex items-center gap-1.5">
          <span
            v-if="p.status === 'ok' && p.lastLatencyMs"
            class="lunia-ink-tactile inline-flex items-center gap-1 font-mono text-[length:var(--font-size-sm)] text-[var(--status-success)]"
          >
            <Check class="h-3.5 w-3.5" :stroke-width="1.8" />
            {{ p.lastLatencyMs }}ms
          </span>
          <span v-else-if="p.status === 'error'" class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
            连通失败
          </span>

          <LIconButton
            :label="`为 ${p.id} 新建模型`"
            tooltip="基于此服务商新建模型"
            tone="subtle"
            :disabled="p.enabled === false"
            @click="store.addModelForProvider(p.id)"
          >
            <Plus class="h-4 w-4" :stroke-width="1.8" />
          </LIconButton>

          <LButton
            variant="secondary"
            size="sm"
            :loading="testingProviderId === p.id"
            :disabled="p.enabled === false"
            @click="onTestProvider(p.id)"
          >
            <Play v-if="testingProviderId !== p.id" class="h-3.5 w-3.5" :stroke-width="1.8" />
            <span>测试连接</span>
          </LButton>

          <LIconButton
            :label="`以 YAML 编辑 ${p.id}`"
            :tooltip="providerYamlState(p.id).open ? '返回表单' : '编辑 YAML'"
            :active="providerYamlState(p.id).open"
            tone="subtle"
            @click="toggleProviderYaml(p.id)"
          >
            <Code2 class="h-4 w-4" :stroke-width="1.8" />
          </LIconButton>

          <LIconButton label="删除服务商" tooltip="删除" danger @click="removeProvider(p)">
            <Trash2 class="h-4 w-4" :stroke-width="1.8" />
          </LIconButton>
        </div>
      </div>

      <p
        v-if="!isMockMode && providerIdError(p)"
        role="alert"
        class="mt-1.5 text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
      >
        {{ providerIdError(p) }}
      </p>

      <Transition name="lunia-swap" mode="out-in">
        <LocalYamlFrame
          v-if="providerYamlState(p.id).open"
          :key="`pyaml-${p.id}`"
          class="mt-4"
          :model-value="providerYamlText(p.id)"
          :yaml-path="`llm.providers.${p.id}`"
          :error="providerYamlState(p.id).error"
          :show-folding="false"
          :comfortable-padding="false"
          height-class="h-[136px]"
          @update:model-value="(val) => onProviderYamlEdit(p.id, val)"
          @revert="revertProviderYaml(p.id)"
        />

        <div v-else :key="`pform-${p.id}`" class="mt-4 space-y-3.5">
          <div class="grid grid-cols-1 gap-5 sm:grid-cols-2">
            <label class="lunia-field block space-y-2">
              <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">接口地址</span>
              <LInput
                v-model="p.baseUrl"
                type="url"
                mono
                placeholder="https://api.openai.com/v1"
                :data-field-path="`llm.providers.${p.id}.base_url`"
                :invalid="Boolean(fieldIssue(`llm.providers.${p.id}.base_url`))"
              />
              <p
                v-if="fieldIssue(`llm.providers.${p.id}.base_url`)"
                role="alert"
                class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
              >
                {{ fieldIssue(`llm.providers.${p.id}.base_url`)?.message }}
              </p>
            </label>

            <!-- Default Direct API Key UX (ephemeral memory-only mutation; NEVER stored in draftConfig) -->
            <div class="lunia-field space-y-2">
              <div class="flex items-center justify-between gap-2">
                <div class="inline-flex items-center gap-1">
                  <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">API Key</span>
                  <LHelpPopover
                    :label="`查看 ${p.id} 密钥来源与环境变量说明`"
                    title="密钥与环境变量优先级"
                    side="top"
                    align="start"
                  >
                    <p>
                      当前来源：<span class="font-mono text-[var(--text-primary)]">{{ secretSourceLabel(p.secretSource) }}</span>。
                    </p>
                    <p v-if="!isMockMode">
                      外部环境变量名（<code class="font-mono text-[var(--text-primary)]">api_key_env</code>）仅在磁盘
                      <code class="font-mono text-[var(--text-primary)]">config.yaml</code> 中维护；本地密钥优先使用，清除本地密钥后可回落至对应进程环境变量。
                    </p>
                    <label v-else class="lunia-field block space-y-1.5 pt-1">
                      <span class="block text-[var(--text-secondary)]">环境变量名称（api_key_env）</span>
                      <LInput
                        v-model="p.apiKeyEnv"
                        size="md"
                        mono
                        placeholder="OPENAI_API_KEY"
                        :data-field-path="`llm.providers.${p.id}.api_key_env`"
                      />
                    </label>
                  </LHelpPopover>
                </div>

                <span
                  class="font-mono text-[length:var(--font-size-micro)]"
                  :class="p.apiKeyConfigured ? 'text-[var(--text-muted)]' : 'text-[var(--status-warning)]'"
                >
                  {{ secretSourceLabel(p.secretSource) }}
                </span>
              </div>

              <!-- Pending clear -->
              <div
                v-if="store.getSecretMutation(secretKey(p.id)).action === 'clear'"
                class="flex h-[var(--ctrl-lg)] items-center justify-between gap-2 rounded-[var(--radius-ctrl)] border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3 text-[length:var(--font-size-sm)] text-[var(--status-warning)]"
              >
                <span class="truncate">保存后将清除本地密钥</span>
                <button
                  type="button"
                  class="shrink-0 font-medium underline hover:opacity-80"
                  @click="undoClearSecret(p.id)"
                >
                  撤销
                </button>
              </div>

              <!-- Configured masked preview + Replace / Clear -->
              <div
                v-else-if="p.apiKeyConfigured && !replacingSecretIds.has(p.id)"
                class="flex h-[var(--ctrl-lg)] items-center justify-between gap-2 rounded-[var(--radius-ctrl)] border border-[var(--border-default)] bg-[var(--surface-app)] px-3"
              >
                <span class="truncate font-mono text-[length:var(--font-size-code)] text-[var(--text-primary)]">
                  {{ p.apiKeyMasked }}
                </span>
                <div class="flex shrink-0 items-center gap-1">
                  <button
                    type="button"
                    class="lunia-press rounded-[var(--radius-xs)] px-2 py-1 text-[length:var(--font-size-sm)] font-medium text-[var(--accent-primary)] hover:bg-[var(--accent-wash)]"
                    @click="startReplaceSecret(p.id)"
                  >
                    替换
                  </button>
                  <button
                    v-if="p.secretSource === 'local' || isMockMode"
                    type="button"
                    class="lunia-press rounded-[var(--radius-xs)] px-2 py-1 text-[length:var(--font-size-sm)] font-medium text-[var(--status-danger)] hover:bg-[var(--status-danger-bg)]"
                    @click="markClearSecret(p.id)"
                  >
                    清除
                  </button>
                </div>
              </div>

              <!-- Direct ephemeral API Key input -->
              <div v-else class="flex items-center gap-1.5">
                <div class="relative min-w-0 flex-1">
                  <LInput
                    :model-value="secretValueFor(p.id)"
                    :type="visibleSecretIds.has(p.id) ? 'text' : 'password'"
                    mono
                    autocomplete="off"
                    placeholder="输入 API Key（保存后自动清空）"
                    class="!pr-10"
                    @update:model-value="(val) => store.setSecretReplace(secretKey(p.id), String(val))"
                  />
                  <button
                    type="button"
                    :aria-label="visibleSecretIds.has(p.id) ? '隐藏 API Key' : '显示 API Key'"
                    class="lunia-press absolute top-1/2 right-1.5 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-[var(--radius-xs)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
                    @click="toggleSecretVisible(p.id)"
                  >
                    <EyeOff v-if="visibleSecretIds.has(p.id)" class="h-4 w-4" :stroke-width="1.8" />
                    <Eye v-else class="h-4 w-4" :stroke-width="1.8" />
                  </button>
                </div>

                <LButton
                  v-if="p.apiKeyConfigured"
                  variant="ghost"
                  size="sm"
                  @click="cancelReplaceSecret(p.id)"
                >
                  取消
                </LButton>
              </div>
            </div>
          </div>
        </div>
      </Transition>
    </div>
  </div>
</template>
