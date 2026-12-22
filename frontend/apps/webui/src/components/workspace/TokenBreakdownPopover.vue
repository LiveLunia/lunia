<script setup lang="ts">
import { ArrowUpRight } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { LPopover } from '@lunia/ui'
import { isMockMode } from '@/config/runtimeMode'
import { estimateTokens } from '@/lib/utils'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { PromptModuleId } from '@/types/lunia'

const props = withDefaults(
  defineProps<{
    side?: 'top' | 'bottom'
    align?: 'start' | 'center' | 'end'
  }>(),
  { side: 'bottom', align: 'end' },
)

const emit = defineEmits<{
  jump: [id: PromptModuleId]
}>()

const store = useWorkspaceStore()
const open = ref(false)

const SERIES_TOKENS = [
  'var(--series-1)',
  'var(--series-2)',
  'var(--series-3)',
  'var(--series-4)',
  'var(--series-5)',
] as const

const rows = computed(() => {
  const list: Array<{ id: PromptModuleId; label: string; path: string; tokens: number; chars: number; color: string }> = []
  store.prompts.forEach((doc, idx) => {
    const active = doc.source !== 'inactive'
    list.push({
      id: doc.id,
      label: doc.shortLabel,
      path: doc.filePath,
      tokens: active ? estimateTokens(doc.content) : 0,
      chars: doc.content.length,
      color: SERIES_TOKENS[idx % SERIES_TOKENS.length],
    })
  })
  if (isMockMode) {
    const activeInjChars = store.injections.filter((i) => i.enabled).reduce((s, i) => s + i.content.length, 0)
    const activeInjTokens = store.injections.filter((i) => i.enabled).reduce((s, i) => s + estimateTokens(i.content), 0)
    list.push({
      id: 'injections',
      label: 'Injections',
      path: `${store.injections.filter((i) => i.enabled).length} 条已启用`,
      tokens: activeInjTokens,
      chars: activeInjChars,
      color: SERIES_TOKENS[4],
    })
  }
  return list
})

const totalPromptTokens = computed(() => rows.value.reduce((s, r) => s + r.tokens, 0))
const totalContextTokens = computed(() => store.assembledPreview.totalTokens)

function jumpTo(id: PromptModuleId) {
  store.activePromptId = id
  emit('jump', id)
  open.value = false
}
</script>

<template>
  <LPopover v-model:open="open" :side="props.side" :align="props.align" width-class="w-[388px]">
    <template #trigger>
      <button
        type="button"
        aria-label="查看本地估算 Token 组成"
        title="本地字符估算，非模型实际计费用量"
        class="lunia-press inline-flex h-[var(--ctrl-sm)] items-center gap-1.5 rounded-[var(--radius-ctrl)] px-2.5 font-mono text-[length:var(--font-size-ui)] tabular-nums text-[var(--text-secondary)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
      >
        <span>~{{ totalContextTokens.toLocaleString() }} tok</span>
      </button>
    </template>

    <div class="space-y-3">
      <div class="flex items-baseline justify-between border-b border-[var(--border-subtle)] pb-2.5">
        <div class="flex items-baseline gap-2">
          <span class="text-[length:var(--font-size-nav-2)] font-semibold text-[var(--text-primary)]">提示词 Token 估算</span>
          <span class="text-[length:var(--font-size-micro)] text-[var(--text-subtle)]">本地估算 · 非实际计费</span>
        </div>
        <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] tabular-nums text-[var(--text-secondary)]">
          ~{{ totalContextTokens.toLocaleString() }} tok
        </span>
      </div>

      <div class="flex h-2 w-full overflow-hidden rounded-[var(--radius-bar)] bg-[var(--surface-muted)]">
        <div
          v-for="row in rows"
          :key="row.id"
          :style="{
            width: `${totalPromptTokens ? Math.max(3, (row.tokens / totalContextTokens) * 100) : 0}%`,
            backgroundColor: row.color,
          }"
        />
      </div>

      <div class="divide-y divide-[var(--border-subtle)]">
        <button
          v-for="row in rows"
          :key="row.id"
          type="button"
          class="lunia-surface-tactile group flex w-full items-center justify-between gap-3 rounded-[var(--radius-xs)] px-1.5 py-2 text-left"
          @click="jumpTo(row.id)"
        >
          <div class="flex min-w-0 items-center gap-2.5">
            <span class="h-2.5 w-2.5 shrink-0 rounded-[var(--radius-bar)]" :style="{ backgroundColor: row.color }" />
            <div class="min-w-0">
              <div class="flex items-center gap-1.5 text-[length:var(--font-size-ui)] font-medium text-[var(--text-primary)]">
                <span>{{ row.label }}</span>
                <ArrowUpRight class="h-3.5 w-3.5 text-[var(--text-subtle)] opacity-0 transition-opacity group-hover:opacity-100" :stroke-width="1.8" />
              </div>
              <div class="font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">{{ row.path }}</div>
            </div>
          </div>
          <div class="shrink-0 text-right font-mono text-[length:var(--font-size-sm)] tabular-nums">
            <div class="text-[var(--text-primary)]">~{{ row.tokens.toLocaleString() }} tok</div>
            <div class="text-[length:var(--font-size-micro)] text-[var(--text-subtle)]">
              {{ totalContextTokens ? Math.round((row.tokens / totalContextTokens) * 100) : 0 }}%
            </div>
          </div>
        </button>

        <div
          v-if="isMockMode"
          class="flex items-center justify-between px-1.5 py-2 text-[length:var(--font-size-sm)] text-[var(--text-muted)]"
        >
          <span>示例会话历史（3 条）</span>
          <span class="lunia-ink-tactile font-mono tabular-nums">
            ~{{ Math.max(0, totalContextTokens - totalPromptTokens).toLocaleString() }} tok
          </span>
        </div>
      </div>
    </div>
  </LPopover>
</template>
