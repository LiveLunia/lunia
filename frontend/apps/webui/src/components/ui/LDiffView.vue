<script setup lang="ts">
import { computed } from 'vue'
import { LEmptyState } from '@lunia/ui'
import { computeLineDiff } from '@/lib/utils'

const props = withDefaults(
  defineProps<{
    before: string
    after: string
    label?: string
  }>(),
  { label: '变更对比' },
)

const lines = computed(() => computeLineDiff(props.before, props.after))
const stats = computed(() => {
  let added = 0
  let removed = 0
  for (const l of lines.value) {
    if (l.type === 'add') added++
    else if (l.type === 'remove') removed++
  }
  return { added, removed }
})
</script>

<template>
  <div class="flex h-full flex-col bg-[var(--surface-panel)]">
    <div
      class="flex items-center justify-between border-b border-[var(--border-subtle)] px-6 py-2.5 text-[length:var(--font-size-sm)]"
    >
      <span class="text-[var(--text-muted)]">{{ label }}</span>
      <div class="flex items-center gap-3 font-mono text-[length:var(--font-size-sm)] tabular-nums">
        <span class="text-[var(--status-success)]">+{{ stats.added }}</span>
        <span class="text-[var(--status-danger)]">-{{ stats.removed }}</span>
      </div>
    </div>

    <LEmptyState
      v-if="stats.added === 0 && stats.removed === 0"
      title="当前草稿与已保存版本一致"
    />

    <div v-else class="flex-1 overflow-auto py-2 font-mono text-[length:var(--font-size-code)] leading-[var(--leading-code)]">
      <div
        v-for="(line, idx) in lines"
        :key="idx"
        class="grid grid-cols-[44px_44px_22px_minmax(0,1fr)] px-3 py-0.5"
        :class="{
          'bg-[var(--status-success-bg)] text-[var(--text-primary)]': line.type === 'add',
          'bg-[var(--status-danger-bg)] text-[var(--status-danger)]': line.type === 'remove',
          'text-[var(--text-secondary)]': line.type === 'same',
        }"
      >
        <span class="select-none pr-2 text-right text-[length:var(--font-size-micro)] text-[var(--text-subtle)] tabular-nums">
          {{ line.oldLine ?? '' }}
        </span>
        <span class="select-none pr-2 text-right text-[length:var(--font-size-micro)] text-[var(--text-subtle)] tabular-nums">
          {{ line.newLine ?? '' }}
        </span>
        <span
          class="select-none font-semibold"
          :class="{
            'text-[var(--status-success)]': line.type === 'add',
            'text-[var(--status-danger)]': line.type === 'remove',
            'text-[var(--text-subtle)]': line.type === 'same',
          }"
        >
          {{ line.type === 'add' ? '+' : line.type === 'remove' ? '-' : ' ' }}
        </span>
        <span class="whitespace-pre-wrap break-words">{{ line.text || ' ' }}</span>
      </div>
    </div>
  </div>
</template>
