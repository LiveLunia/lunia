<script setup lang="ts">
import { RotateCcw } from 'lucide-vue-next'
import LCodeEditor from '@/components/ui/LCodeEditor.vue'

withDefaults(
  defineProps<{
    modelValue: string
    yamlPath: string
    error?: string | null
    showFolding?: boolean
    comfortablePadding?: boolean
    heightClass?: string
  }>(),
  {
    error: null,
    showFolding: true,
    comfortablePadding: true,
    heightClass: 'min-h-[380px] flex-1',
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
  revert: []
}>()
</script>

<template>
  <div class="flex flex-col overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--surface-panel)]">
    <div
      class="flex shrink-0 items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-[var(--surface-app)] px-4 py-2 text-[length:var(--font-size-sm)]"
    >
      <span v-if="error" class="font-medium text-[var(--status-danger)]">
        {{ error }}
      </span>
      <span v-else class="lunia-ink-tactile font-mono text-[var(--text-muted)]">
        {{ yamlPath }}
      </span>

      <button
        v-if="error"
        type="button"
        class="lunia-press inline-flex h-[var(--ctrl-xs)] items-center gap-1 rounded-[var(--radius-ctrl)] px-2 text-[length:var(--font-size-sm)] text-[var(--text-secondary)] hover:bg-[var(--surface-recess)]"
        @click="emit('revert')"
      >
        <RotateCcw class="h-3.5 w-3.5" />
        <span>撤销</span>
      </button>
    </div>

    <div class="min-h-0" :class="heightClass">
      <LCodeEditor
        :model-value="modelValue"
        language="yaml"
        :show-folding="showFolding"
        :show-line-numbers="true"
        :comfortable-padding="comfortablePadding"
        @update:model-value="(val) => emit('update:modelValue', val)"
      />
    </div>
  </div>
</template>
