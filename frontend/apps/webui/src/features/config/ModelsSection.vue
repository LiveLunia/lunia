<script setup lang="ts">
import { ArrowUpRight, ChevronDown, ChevronRight, Trash2 } from 'lucide-vue-next'
import { ref, toRaw, watch } from 'vue'
import { LIconButton, LInput, LSelect, LStatusBadge } from '@lunia/ui'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { ModelAliasConfig } from '@/types/lunia'

const store = useWorkspaceStore()
const expandedRowKeys = ref<Set<number>>(new Set())

// Stable per-object row keys so editing, clearing, duplicating, or reordering aliases never detaches DOM or loses focus
const rowKeyMap = new WeakMap<ModelAliasConfig, number>()
let rowKeySeq = 1
function modelRowKey(m: ModelAliasConfig): number {
  const raw = toRaw(m)
  let key = rowKeyMap.get(raw)
  if (!key) {
    key = rowKeySeq++
    rowKeyMap.set(raw, key)
  }
  return key
}

watch(
  () => store.draftConfig?.llm.models,
  (models) => {
    if (!models) {
      expandedRowKeys.value = new Set()
      return
    }
    const liveKeys = new Set(models.map((m) => modelRowKey(m)))
    let stale = false
    for (const key of expandedRowKeys.value) {
      if (!liveKeys.has(key)) {
        stale = true
        break
      }
    }
    if (stale) {
      expandedRowKeys.value = new Set([...expandedRowKeys.value].filter((k) => liveKeys.has(k)))
    }
  },
)

function isExpanded(m: ModelAliasConfig): boolean {
  return expandedRowKeys.value.has(modelRowKey(m))
}

function toggleModelAdvanced(m: ModelAliasConfig) {
  const key = modelRowKey(m)
  const next = new Set(expandedRowKeys.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expandedRowKeys.value = next
}

function removeModel(target: ModelAliasConfig) {
  if (!store.draftConfig) return
  const targetRaw = toRaw(target)
  const targetKey = modelRowKey(target)
  store.draftConfig.llm.models = store.draftConfig.llm.models.filter((m) => toRaw(m) !== targetRaw)
  if (expandedRowKeys.value.has(targetKey)) {
    const next = new Set(expandedRowKeys.value)
    next.delete(targetKey)
    expandedRowKeys.value = next
  }
}

function aliasError(m: ModelAliasConfig): string | null {
  const alias = m.alias.trim()
  if (!alias) return '模型别名不能为空'
  const models = store.draftConfig?.llm.models ?? []
  let count = 0
  for (const item of models) {
    if (item.alias.trim() === alias) count += 1
    if (count > 1) return `存在重复的模型别名 "${alias}"`
  }
  return null
}

function fieldError(path: string): string | null {
  return store.configValidation.issues.find((i) => i.path === path && i.severity === 'error')?.message ?? null
}

function isActorChatModel(m: ModelAliasConfig): boolean {
  const alias = m.alias.trim()
  return Boolean(alias) && store.draftConfig?.actor.chatModel === alias
}

function providerMeta(providerId: string) {
  return store.draftConfig?.llm.providers.find((p) => p.id === providerId) ?? null
}

function generationSummary(m: ModelAliasConfig): string | null {
  const parts: string[] = []
  if (m.contextWindow !== undefined && m.contextWindow !== null) {
    parts.push(`ctx=${m.contextWindow.toLocaleString()}`)
  }
  if (m.generation.temperature !== null) parts.push(`T=${m.generation.temperature}`)
  if (m.generation.max_tokens !== null) parts.push(`${m.generation.max_tokens} tok`)
  if (m.generation.reasoning_effort) parts.push(`effort=${m.generation.reasoning_effort}`)
  return parts.length > 0 ? parts.join(' · ') : null
}
</script>

<template>
  <div v-if="store.draftConfig" class="divide-y divide-[var(--border-subtle)]">
    <div
      v-for="m in store.draftConfig.llm.models"
      :key="modelRowKey(m)"
      :data-model-row-key="modelRowKey(m)"
      :data-model-alias="m.alias"
      class="lunia-surface-tactile -mx-4 rounded-[var(--radius-md)] px-4 py-5 transition-colors first:pt-3"
      :class="store.highlightedModelAlias && store.highlightedModelAlias === m.alias ? 'bg-[var(--accent-wash)]/55' : ''"
    >
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-1.5">
          <LStatusBadge v-if="isActorChatModel(m)" tone="accent" size="xs">
            角色主模型
          </LStatusBadge>
          <span
            v-if="generationSummary(m) && !isExpanded(m)"
            class="rounded-[var(--radius-tag)] bg-[var(--surface-app)] px-2 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
          >
            {{ generationSummary(m) }}
          </span>
        </div>

        <button
          v-if="providerMeta(m.provider)"
          type="button"
          class="lunia-press inline-flex items-center gap-1 rounded-[var(--radius-xs)] px-2 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--accent-primary)]"
          @click="store.focusProviderInCatalog(m.provider)"
        >
          <span>服务商：{{ m.provider }}</span>
          <ArrowUpRight class="h-3 w-3" :stroke-width="1.8" />
        </button>
      </div>

      <div class="grid grid-cols-1 items-start gap-4 sm:grid-cols-[132px_180px_1fr_auto]">
        <label class="lunia-field block space-y-2">
          <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">别名</span>
          <LInput
            v-model="m.alias"
            mono
            aria-label="模型别名"
            :data-field-path="m.alias.trim() ? `llm.models.${m.alias.trim()}` : 'llm.models'"
            :invalid="Boolean(aliasError(m))"
          />
          <p v-if="aliasError(m)" role="alert" class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
            {{ aliasError(m) }}
          </p>
        </label>

        <label class="lunia-field block space-y-2">
          <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">服务商</span>
          <LSelect
            v-model="m.provider"
            :data-field-path="`llm.models.${m.alias}.provider`"
            :invalid="Boolean(fieldError(`llm.models.${m.alias}.provider`))"
          >
            <option v-if="!providerMeta(m.provider)" :value="m.provider" disabled>
              {{ m.provider || '未选择' }}（未声明）
            </option>
            <option
              v-for="(p, pIdx) in store.draftConfig.llm.providers"
              :key="`${pIdx}-${p.id}`"
              :value="p.id"
            >
              {{ p.enabled === false ? `${p.id}（已禁用）` : p.id }}
            </option>
          </LSelect>
          <p
            v-if="fieldError(`llm.models.${m.alias}.provider`)"
            role="alert"
            class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
          >
            {{ fieldError(`llm.models.${m.alias}.provider`) }}
          </p>
        </label>

        <label class="lunia-field block space-y-2">
          <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">模型 ID</span>
          <LInput
            v-model="m.modelId"
            mono
            placeholder="例如 deepseek-chat"
            :data-field-path="`llm.models.${m.alias}.model_id`"
            :invalid="Boolean(fieldError(`llm.models.${m.alias}.model_id`))"
          />
          <p
            v-if="fieldError(`llm.models.${m.alias}.model_id`)"
            role="alert"
            class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
          >
            {{ fieldError(`llm.models.${m.alias}.model_id`) }}
          </p>
        </label>

        <div class="flex items-center gap-1 pt-0 sm:pt-[30px]">
          <button
            type="button"
            :aria-expanded="isExpanded(m)"
            class="lunia-press inline-flex h-[var(--ctrl-md)] items-center gap-1 rounded-[var(--radius-ctrl)] px-2.5 text-[length:var(--font-size-ui)] font-normal text-[var(--text-secondary)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
            @click="toggleModelAdvanced(m)"
          >
            <ChevronDown v-if="isExpanded(m)" class="h-4 w-4" :stroke-width="1.8" />
            <ChevronRight v-else class="h-4 w-4" :stroke-width="1.8" />
            <span>模型参数</span>
          </button>

          <LIconButton label="删除模型别名" tooltip="删除" danger @click="removeModel(m)">
            <Trash2 class="h-4 w-4" :stroke-width="1.8" />
          </LIconButton>
        </div>
      </div>

      <div
        v-if="isExpanded(m)"
        class="mt-4 grid grid-cols-1 gap-4 rounded-[var(--radius-md)] bg-[var(--surface-app)] px-4 py-4 sm:grid-cols-2 lg:grid-cols-4"
      >
        <label class="lunia-field block space-y-1.5">
          <span class="block text-[length:var(--font-size-ui)] font-normal text-[var(--text-secondary)]">Context Window</span>
          <LInput
            :model-value="m.contextWindow ?? ''"
            type="number"
            size="md"
            mono
            step="4096"
            min="1"
            placeholder="可选，如 65536"
            :data-field-path="`llm.models.${m.alias}.context_window`"
            :invalid="Boolean(fieldError(`llm.models.${m.alias}.context_window`))"
            @update:model-value="(v) => (m.contextWindow = v === '' ? null : Math.trunc(Number(v)))"
          />
          <p
            v-if="fieldError(`llm.models.${m.alias}.context_window`)"
            role="alert"
            class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
          >
            {{ fieldError(`llm.models.${m.alias}.context_window`) }}
          </p>
        </label>

        <label class="lunia-field block space-y-1.5">
          <span class="block text-[length:var(--font-size-ui)] font-normal text-[var(--text-secondary)]">Temperature</span>
          <LInput
            :model-value="m.generation.temperature ?? ''"
            type="number"
            size="md"
            mono
            step="0.05"
            min="0"
            max="2"
            placeholder="留空使用默认"
            :data-field-path="`llm.models.${m.alias}.generation.temperature`"
            :invalid="Boolean(fieldError(`llm.models.${m.alias}.generation.temperature`))"
            @update:model-value="(v) => (m.generation.temperature = v === '' ? null : Number(v))"
          />
          <p
            v-if="fieldError(`llm.models.${m.alias}.generation.temperature`)"
            role="alert"
            class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
          >
            {{ fieldError(`llm.models.${m.alias}.generation.temperature`) }}
          </p>
        </label>

        <label class="lunia-field block space-y-1.5">
          <span class="block text-[length:var(--font-size-ui)] font-normal text-[var(--text-secondary)]">Max Tokens</span>
          <LInput
            :model-value="m.generation.max_tokens ?? ''"
            type="number"
            size="md"
            mono
            step="128"
            min="1"
            placeholder="留空使用默认"
            :data-field-path="`llm.models.${m.alias}.generation.max_tokens`"
            :invalid="Boolean(fieldError(`llm.models.${m.alias}.generation.max_tokens`))"
            @update:model-value="(v) => (m.generation.max_tokens = v === '' ? null : Math.trunc(Number(v)))"
          />
          <p
            v-if="fieldError(`llm.models.${m.alias}.generation.max_tokens`)"
            role="alert"
            class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
          >
            {{ fieldError(`llm.models.${m.alias}.generation.max_tokens`) }}
          </p>
        </label>

        <label class="lunia-field block space-y-1.5">
          <span class="block text-[length:var(--font-size-ui)] font-normal text-[var(--text-secondary)]">Reasoning Effort</span>
          <LSelect
            :model-value="m.generation.reasoning_effort ?? ''"
            size="md"
            mono
            @update:model-value="
              (v) => (m.generation.reasoning_effort = v ? (v as 'low' | 'medium' | 'high') : null)
            "
          >
            <option value="">默认不开启</option>
            <option value="low">low</option>
            <option value="medium">medium</option>
            <option value="high">high</option>
          </LSelect>
        </label>
      </div>
    </div>
  </div>
</template>
