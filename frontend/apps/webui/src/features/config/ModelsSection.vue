<script setup lang="ts">
import { ChevronDown, ChevronRight, Trash2 } from 'lucide-vue-next'
import { ref, toRaw, watch } from 'vue'
import { LIconButton } from '@lunia/ui'
import { LInput } from '@lunia/ui'
import { LSelect } from '@lunia/ui'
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

function isAliasInvalid(m: ModelAliasConfig): boolean {
  const alias = m.alias.trim()
  if (!alias) return true
  const models = store.draftConfig?.llm.models ?? []
  let count = 0
  for (const item of models) {
    if (item.alias.trim() === alias) count += 1
    if (count > 1) return true
  }
  return false
}
</script>

<template>
  <div v-if="store.draftConfig" class="divide-y divide-[var(--border-subtle)]">
    <div
      v-for="m in store.draftConfig.llm.models"
      :key="modelRowKey(m)"
      :data-model-row-key="modelRowKey(m)"
      class="lunia-surface-tactile -mx-4 rounded-[var(--radius-md)] px-4 py-5 first:pt-3"
    >
      <div class="grid grid-cols-1 items-end gap-4 sm:grid-cols-[120px_180px_1fr_auto]">
        <label class="lunia-field block space-y-2">
          <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">别名</span>
          <LInput
            v-model="m.alias"
            mono
            aria-label="模型别名"
            :data-field-path="m.alias.trim() ? `llm.models.${m.alias.trim()}` : 'llm.models'"
            :invalid="isAliasInvalid(m)"
          />
        </label>

        <label class="lunia-field block space-y-2">
          <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">服务商</span>
          <LSelect v-model="m.provider" :data-field-path="`llm.models.${m.alias}.provider`">
            <option
              v-for="(p, pIdx) in store.draftConfig.llm.providers"
              :key="`${pIdx}-${p.id}`"
              :value="p.id"
            >
              {{ p.enabled === false ? `${p.id}（已禁用）` : p.id }}
            </option>
          </LSelect>
        </label>

        <label class="lunia-field block space-y-2">
          <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">模型 ID</span>
          <LInput v-model="m.modelId" mono :data-field-path="`llm.models.${m.alias}.model_id`" />
        </label>

        <div class="flex items-center gap-1 pb-0.5">
          <button
            type="button"
            class="lunia-press inline-flex h-[var(--ctrl-md)] items-center gap-1 rounded-[var(--radius-ctrl)] px-2.5 text-[length:var(--font-size-ui)] font-normal text-[var(--text-secondary)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
            @click="toggleModelAdvanced(m)"
          >
            <ChevronDown v-if="isExpanded(m)" class="h-4 w-4" />
            <ChevronRight v-else class="h-4 w-4" />
            <span>生成参数</span>
          </button>

          <LIconButton label="删除模型别名" tooltip="删除" danger @click="removeModel(m)">
            <Trash2 class="h-4 w-4" />
          </LIconButton>
        </div>
      </div>

      <div
        v-if="isExpanded(m)"
        class="mt-4 grid grid-cols-1 gap-4 rounded-[var(--radius-md)] bg-[var(--surface-app)] px-4 py-4 sm:grid-cols-3"
      >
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
            :data-field-path="`llm.models.${m.alias}.generation.temperature`"
            @update:model-value="(v) => (m.generation.temperature = v === '' ? null : Number(v))"
          />
        </label>

        <label class="lunia-field block space-y-1.5">
          <span class="block text-[length:var(--font-size-ui)] font-normal text-[var(--text-secondary)]">Max Tokens</span>
          <LInput
            :model-value="m.generation.max_tokens ?? ''"
            type="number"
            size="md"
            mono
            step="128"
            min="64"
            @update:model-value="(v) => (m.generation.max_tokens = v === '' ? null : Math.trunc(Number(v)))"
          />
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
