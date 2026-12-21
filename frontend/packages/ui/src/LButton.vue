<script setup lang="ts">
import { Loader2 } from 'lucide-vue-next'
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    variant?: 'primary' | 'secondary' | 'ghost' | 'danger'
    size?: 'sm' | 'md' | 'lg' | 'icon'
    loading?: boolean
    disabled?: boolean
    type?: 'button' | 'submit' | 'reset'
  }>(),
  {
    variant: 'secondary',
    size: 'md',
    loading: false,
    disabled: false,
    type: 'button',
  },
)

const sizeClass = computed(() => {
  switch (props.size) {
    case 'icon':
      return 'h-[var(--ctrl-sm)] w-[var(--ctrl-sm)] p-0'
    case 'sm':
      return 'h-[var(--ctrl-sm)] px-3 text-[length:var(--font-size-ui)] gap-1.5'
    case 'lg':
      return 'h-[var(--ctrl-lg)] px-4 text-[length:var(--font-size-body)] gap-2'
    default:
      return 'h-[var(--ctrl-md)] px-3.5 text-[length:var(--font-size-ui)] gap-1.5'
  }
})

const variantClass = computed(() => {
  switch (props.variant) {
    case 'primary':
      return 'bg-[var(--accent-primary)] text-[var(--text-inverse)] border border-transparent hover:bg-[var(--accent-hover)] shadow-[var(--shadow-xs)]'
    case 'danger':
      return 'bg-[var(--status-danger-bg)] text-[var(--status-danger)] border border-[var(--status-danger-border)] hover:bg-[var(--status-danger-bg-hover)]'
    case 'ghost':
      return 'bg-transparent text-[var(--text-secondary)] border border-transparent hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
    default:
      return 'bg-[var(--surface-panel)] text-[var(--text-primary)] border border-[var(--border-default)] hover:border-[var(--border-strong)] hover:bg-[var(--surface-app)]'
  }
})
</script>

<template>
  <button
    :type="type"
    :disabled="disabled || loading"
    class="lunia-press inline-flex shrink-0 items-center justify-center whitespace-nowrap rounded-[var(--radius-ctrl)] font-medium select-none disabled:opacity-40"
    :class="[sizeClass, variantClass]"
  >
    <Loader2 v-if="loading" class="h-4 w-4 shrink-0 animate-spin" />
    <slot />
  </button>
</template>
