<script setup lang="ts">
import { ArrowUpRight, Lock, Trash2 } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { LButton, LHelpPopover, LIconButton, LInput, LSelect, LStatusBadge } from '@lunia/ui'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { ActorPolicyMode } from '@/types/lunia'

const store = useWorkspaceStore()
const router = useRouter()
const allowlistInput = ref('')
const policyKind = ref<'groups' | 'private'>('groups')
const policyTargetId = ref('')
const policyTargetMode = ref<ActorPolicyMode>('listen')
const ignorePrefixInput = ref('')
const ignorePatternInput = ref('')
const patternInputError = ref<string | null>(null)

const chatModelMissing = computed(() => {
  const cfg = store.draftConfig
  if (!cfg || !cfg.actor.chatModel) return false
  return !cfg.llm.models.some((m) => m.alias === cfg.actor.chatModel)
})

function fieldError(path: string): string | null {
  return store.configValidation.issues.find((i) => i.path === path && i.severity === 'error')?.message ?? null
}

const selectedModelDetail = computed(() => {
  const cfg = store.draftConfig
  if (!cfg) return null
  return cfg.llm.models.find((m) => m.alias === cfg.actor.chatModel) ?? null
})

const policyEntries = computed(() => {
  const pol = store.draftConfig?.actor.policy
  if (!pol) return []
  return [
    ...Object.entries(pol.groups).map(([id, mode]) => ({ kind: 'groups' as const, id, mode })),
    ...Object.entries(pol.private).map(([id, mode]) => ({ kind: 'private' as const, id, mode })),
  ]
})

function addAllowlistEntry() {
  if (!store.draftConfig) return
  const val = allowlistInput.value.trim()
  if (!val) return
  if (!store.draftConfig.actor.response.privateAllowlist.includes(val)) {
    store.draftConfig.actor.response.privateAllowlist.push(val)
  }
  allowlistInput.value = ''
}

function removeAllowlistEntry(val: string) {
  if (!store.draftConfig) return
  store.draftConfig.actor.response.privateAllowlist =
    store.draftConfig.actor.response.privateAllowlist.filter((v) => v !== val)
}

function addPolicyOverride() {
  if (!store.draftConfig) return
  const id = policyTargetId.value.trim()
  if (!id) return
  store.draftConfig.actor.policy[policyKind.value][id] = policyTargetMode.value
  policyTargetId.value = ''
}

function updatePolicyMode(kind: 'groups' | 'private', id: string, mode: ActorPolicyMode) {
  if (!store.draftConfig) return
  store.draftConfig.actor.policy[kind][id] = mode
}

function removePolicyOverride(kind: 'groups' | 'private', id: string) {
  if (!store.draftConfig) return
  delete store.draftConfig.actor.policy[kind][id]
}

function addIgnorePrefix() {
  if (!store.draftConfig) return
  const val = ignorePrefixInput.value
  if (!val.trim()) return
  if (!store.draftConfig.actor.policy.ignorePrefixes.includes(val)) {
    store.draftConfig.actor.policy.ignorePrefixes.push(val)
  }
  ignorePrefixInput.value = ''
}

function removeIgnorePrefix(val: string) {
  if (!store.draftConfig) return
  store.draftConfig.actor.policy.ignorePrefixes =
    store.draftConfig.actor.policy.ignorePrefixes.filter((v) => v !== val)
}

function addIgnorePattern() {
  if (!store.draftConfig) return
  const val = ignorePatternInput.value.trim()
  if (!val) return
  try {
    new RegExp(val)
  } catch {
    patternInputError.value = '正则表达式语法无效，请检查后重试'
    return
  }
  patternInputError.value = null
  if (!store.draftConfig.actor.policy.ignorePatterns.includes(val)) {
    store.draftConfig.actor.policy.ignorePatterns.push(val)
  }
  ignorePatternInput.value = ''
}

function removeIgnorePattern(val: string) {
  if (!store.draftConfig) return
  store.draftConfig.actor.policy.ignorePatterns =
    store.draftConfig.actor.policy.ignorePatterns.filter((v) => v !== val)
}

function openModelsCatalog() {
  if (store.draftConfig?.actor.chatModel) {
    store.focusModelInCatalog(store.draftConfig.actor.chatModel)
  } else {
    store.selectModelsTab('models')
  }
  void router.push('/models')
}
</script>

<template>
  <div v-if="store.draftConfig" class="space-y-6">
    <!-- Identity & Model Reference -->
    <div class="grid grid-cols-1 gap-6 sm:grid-cols-2">
      <label class="lunia-field block space-y-2">
        <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">角色名称</span>
        <LInput
          v-model="store.draftConfig.actor.name"
          placeholder="例如 Lunia"
          data-field-path="actor.name"
          :invalid="Boolean(fieldError('actor.name'))"
        />
        <p v-if="fieldError('actor.name')" role="alert" class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
          {{ fieldError('actor.name') }}
        </p>
      </label>

      <div class="lunia-field space-y-2">
        <div class="flex items-center justify-between gap-2">
          <div class="inline-flex items-center gap-1">
            <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">角色标识</span>
            <LHelpPopover label="查看角色标识说明" title="角色标识（actor.id）" side="top" align="start">
              <p>新角色默认名称为 <code class="font-mono text-[var(--text-primary)]">Lunia</code>、标识为 <code class="font-mono text-[var(--text-primary)]">default</code>。</p>
              <p>首次正式保存后角色 ID 即固定为只读，用于稳定隔离本地历史与资源域；显示名称随时可改。</p>
            </LHelpPopover>
          </div>
          <LStatusBadge v-if="store.actorIdLocked" tone="neutral" size="xs">
            <Lock class="h-3 w-3" :stroke-width="1.8" />
            <span>已固定</span>
          </LStatusBadge>
        </div>

        <LInput
          v-model="store.draftConfig.actor.id"
          mono
          :readonly="store.actorIdLocked"
          :disabled="store.actorIdLocked"
          placeholder="default"
          data-field-path="actor.id"
          :invalid="Boolean(fieldError('actor.id'))"
        />
        <p v-if="fieldError('actor.id')" role="alert" class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
          {{ fieldError('actor.id') }}
        </p>
      </div>

      <div class="lunia-field space-y-2">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">主对话模型</span>
          <button
            type="button"
            class="lunia-press inline-flex items-center gap-0.5 rounded-[var(--radius-xs)] px-1.5 py-0.5 text-[length:var(--font-size-micro)] font-medium text-[var(--accent-primary)] hover:bg-[var(--accent-wash)]"
            @click="openModelsCatalog"
          >
            <span>管理模型目录</span>
            <ArrowUpRight class="h-3 w-3" :stroke-width="1.8" />
          </button>
        </div>

        <LSelect
          v-model="store.draftConfig.actor.chatModel"
          mono
          data-field-path="actor.chat_model"
          :invalid="Boolean(fieldError('actor.chat_model'))"
        >
          <option
            v-if="chatModelMissing"
            :value="store.draftConfig.actor.chatModel"
            disabled
          >
            {{ store.draftConfig.actor.chatModel }}（未声明）
          </option>
          <option
            v-for="(m, idx) in store.draftConfig.llm.models"
            :key="`${idx}-${m.alias}`"
            :value="m.alias"
          >
            {{ m.alias || '未命名' }} → {{ m.modelId || '未填写模型 ID' }} ({{ m.provider }})
          </option>
        </LSelect>
        <p
          v-if="fieldError('actor.chat_model')"
          role="alert"
          class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
        >
          {{ fieldError('actor.chat_model') }}
        </p>
        <p
          v-else-if="selectedModelDetail"
          class="font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
        >
          服务商 {{ selectedModelDetail.provider }} · {{ selectedModelDetail.modelId }}
        </p>
      </div>

      <div class="lunia-field space-y-2">
        <div class="inline-flex items-center gap-1">
          <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">群聊唤醒词</span>
          <LHelpPopover label="查看群聊唤醒词说明" title="群聊回应触发条件" side="top" align="start">
            <p>会话处于「互动（interact）」模式时，群消息命中该唤醒词才会触发角色回复。</p>
            <p class="text-[var(--text-muted)]">如需完全拒收非目标群消息，请在「平台接入」配置平台级消息过滤。</p>
          </LHelpPopover>
        </div>
        <LInput v-model="store.draftConfig.actor.response.groupTrigger" mono placeholder="例如 lunia" />
      </div>
    </div>

    <!-- Response Rules: Private Allowlist -->
    <div class="space-y-2.5 border-t border-[var(--border-subtle)] pt-6">
      <div class="flex items-center gap-1">
        <span class="lunia-heading-tactile inline-block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">
          私聊回应白名单
        </span>
        <LHelpPopover label="查看私聊白名单说明" title="私聊回应白名单（actor.response）" side="top" align="start">
          <p>在「互动（interact）」模式下，仅列出的私聊账号会触发角色主动回复。</p>
          <p class="text-[var(--text-muted)]">平台级私聊收取控制请前往「平台接入 → QQ · NapCat」。</p>
        </LHelpPopover>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <span
          v-for="uid in store.draftConfig.actor.response.privateAllowlist"
          :key="uid"
          class="lunia-chip-tactile inline-flex items-center gap-1.5 rounded-[var(--radius-tag)] border border-[var(--border-default)] bg-[var(--surface-app)] px-2.5 py-1 font-mono text-[length:var(--font-size-ui)] text-[var(--text-primary)]"
        >
          <span>{{ uid }}</span>
          <button
            type="button"
            :aria-label="`移除 ${uid}`"
            class="text-[var(--text-subtle)] hover:text-[var(--status-danger)]"
            @click="removeAllowlistEntry(uid)"
          >
            ×
          </button>
        </span>
        <div class="inline-flex items-center gap-1.5">
          <div class="w-44">
            <LInput
              v-model="allowlistInput"
              size="md"
              mono
              placeholder="输入 QQ 号回车"
              @keydown.enter.prevent="addAllowlistEntry"
            />
          </div>
          <LButton variant="ghost" size="sm" @click="addAllowlistEntry">添加</LButton>
        </div>
      </div>
    </div>

    <!-- Real DEC-006 Actor Perception & Conversation Policy (actor.policy) -->
    <div class="space-y-5 border-t border-[var(--border-subtle)] pt-6">
      <div class="inline-flex items-center gap-1.5">
        <h2 class="lunia-title text-[length:var(--font-size-h2)] text-[var(--text-primary)]">
          感知与会话策略
        </h2>
        <LHelpPopover label="查看感知策略说明" title="角色级感知与会话策略（actor.policy）" side="top" align="start">
          <p>默认所有通过平台过滤的会话均为 <strong>互动（interact）</strong>，并遵循上方唤醒词与私聊回应规则。</p>
          <p>可对特定群聊或私聊单独设为 <strong>仅旁听（listen，入库不回复）</strong> 或 <strong>屏蔽（blocked，角色忽略）</strong>；命中忽略前缀或正则的整条消息将被屏蔽。</p>
        </LHelpPopover>
      </div>

      <!-- Per-Conversation Mode Overrides -->
      <div class="space-y-2.5">
        <span class="block text-[length:var(--font-size-ui)] text-[var(--text-secondary)]">
          指定会话模式覆盖（未列出默认互动）
        </span>

        <div
          v-if="policyEntries.length > 0"
          class="divide-y divide-[var(--border-subtle)] rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--surface-app)]"
        >
          <div
            v-for="entry in policyEntries"
            :key="`${entry.kind}-${entry.id}`"
            class="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5"
          >
            <div class="flex items-center gap-2">
              <LStatusBadge tone="neutral" size="xs">
                {{ entry.kind === 'groups' ? '群聊' : '私聊' }}
              </LStatusBadge>
              <span class="font-mono text-[length:var(--font-size-ui)] text-[var(--text-primary)]">
                {{ entry.id }}
              </span>
            </div>

            <div class="flex items-center gap-1.5">
              <div class="w-36">
                <LSelect
                  :model-value="entry.mode"
                  size="sm"
                  :aria-label="`设置 ${entry.id} 会话模式`"
                  @update:model-value="(val) => updatePolicyMode(entry.kind, entry.id, val as ActorPolicyMode)"
                >
                  <option value="interact">互动（interact）</option>
                  <option value="listen">仅旁听（listen）</option>
                  <option value="blocked">屏蔽（blocked）</option>
                </LSelect>
              </div>
              <LIconButton
                :label="`移除策略 ${entry.id}`"
                tooltip="移除"
                size="xs"
                danger
                @click="removePolicyOverride(entry.kind, entry.id)"
              >
                <Trash2 class="h-3.5 w-3.5" :stroke-width="1.8" />
              </LIconButton>
            </div>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <div class="w-24">
            <LSelect v-model="policyKind" size="md" aria-label="会话类型">
              <option value="groups">群聊</option>
              <option value="private">私聊</option>
            </LSelect>
          </div>
          <div class="w-40">
            <LInput
              v-model="policyTargetId"
              size="md"
              mono
              placeholder="群号或 QQ 号"
              @keydown.enter.prevent="addPolicyOverride"
            />
          </div>
          <div class="w-36">
            <LSelect v-model="policyTargetMode" size="md" aria-label="策略模式">
              <option value="listen">仅旁听（listen）</option>
              <option value="blocked">屏蔽（blocked）</option>
              <option value="interact">互动（interact）</option>
            </LSelect>
          </div>
          <LButton variant="ghost" size="sm" @click="addPolicyOverride">添加规则</LButton>
        </div>
      </div>

      <!-- Message Ignore Prefixes & Regex Patterns -->
      <div class="grid grid-cols-1 gap-5 sm:grid-cols-2">
        <div class="space-y-2">
          <span class="block text-[length:var(--font-size-ui)] text-[var(--text-secondary)]">忽略消息前缀</span>
          <div class="flex flex-wrap items-center gap-1.5">
            <span
              v-for="prefix in store.draftConfig.actor.policy.ignorePrefixes"
              :key="prefix"
              class="lunia-chip-tactile inline-flex items-center gap-1.5 rounded-[var(--radius-tag)] border border-[var(--border-default)] bg-[var(--surface-app)] px-2 py-0.5 font-mono text-[length:var(--font-size-sm)] text-[var(--text-primary)]"
            >
              <span>{{ prefix }}</span>
              <button
                type="button"
                :aria-label="`移除前缀 ${prefix}`"
                class="text-[var(--text-subtle)] hover:text-[var(--status-danger)]"
                @click="removeIgnorePrefix(prefix)"
              >
                ×
              </button>
            </span>
          </div>
          <div class="flex items-center gap-1.5">
            <LInput
              v-model="ignorePrefixInput"
              size="md"
              mono
              placeholder="例如 / 或 .bot"
              @keydown.enter.prevent="addIgnorePrefix"
            />
            <LButton variant="ghost" size="sm" @click="addIgnorePrefix">添加</LButton>
          </div>
        </div>

        <div class="space-y-2">
          <span class="block text-[length:var(--font-size-ui)] text-[var(--text-secondary)]">忽略正则规则</span>
          <div class="flex flex-wrap items-center gap-1.5">
            <span
              v-for="pat in store.draftConfig.actor.policy.ignorePatterns"
              :key="pat"
              class="lunia-chip-tactile inline-flex items-center gap-1.5 rounded-[var(--radius-tag)] border border-[var(--border-default)] bg-[var(--surface-app)] px-2 py-0.5 font-mono text-[length:var(--font-size-sm)] text-[var(--text-primary)]"
            >
              <span>{{ pat }}</span>
              <button
                type="button"
                :aria-label="`移除正则 ${pat}`"
                class="text-[var(--text-subtle)] hover:text-[var(--status-danger)]"
                @click="removeIgnorePattern(pat)"
              >
                ×
              </button>
            </span>
          </div>
          <div class="flex items-center gap-1.5">
            <LInput
              v-model="ignorePatternInput"
              size="md"
              mono
              placeholder="例如 ^\[系统通知\]"
              data-field-path="actor.policy.ignore_patterns"
              :invalid="Boolean(patternInputError || fieldError('actor.policy.ignore_patterns'))"
              @input="patternInputError = null"
              @keydown.enter.prevent="addIgnorePattern"
            />
            <LButton variant="ghost" size="sm" @click="addIgnorePattern">添加</LButton>
          </div>
          <p
            v-if="patternInputError || fieldError('actor.policy.ignore_patterns')"
            role="alert"
            class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
          >
            {{ patternInputError || fieldError('actor.policy.ignore_patterns') }}
          </p>
        </div>
      </div>
    </div>
  </div>
</template>
