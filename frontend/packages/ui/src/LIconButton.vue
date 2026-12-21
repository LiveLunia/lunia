<script setup lang="ts">
import { computed } from 'vue'
import LTooltip from './LTooltip.vue'

defineOptions({ inheritAttrs: false })

const props = withDefaults(
  defineProps<{
    label: string
    tooltip?: string
    shortcut?: string
    active?: boolean
    danger?: boolean
    disabled?: boolean
    size?: 'xs' | 'sm'
    tone?: 'default' | 'subtle'
  }>(),
  {
    active: false,
    danger: false,
    disabled: false,
    size: 'sm',
    tone: 'default',
  },
)

const sizeClass = computed(() =>
  props.size === 'xs'
    ? 'h-[var(--ctrl-xs)] w-[var(--ctrl-xs)]'
    : 'h-[var(--ctrl-sm)] w-[var(--ctrl-sm)]',
)

const stateClass = computed(() => {
  if (props.active) {
    return 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
  }
  if (props.danger) {
    return 'text-[var(--text-muted)] hover:bg-[var(--status-danger-bg)] hover:text-[var(--status-danger)]'
  }
  return props.tone === 'subtle'
    ? 'text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
    : 'text-[var(--text-secondary)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
})
</script>

<template>
  <LTooltip v-if="tooltip" :text="tooltip" :shortcut="shortcut">
    <button
      v-bind="$attrs"
      type="button"
      :aria-label="label"
      :aria-pressed="active ? true : undefined"
      :disabled="disabled"
      class="lunia-press inline-flex shrink-0 items-center justify-center rounded-[var(--radius-ctrl)] disabled:opacity-35"
      :class="[sizeClass, stateClass]"
    >
      <slot />
    </button>
  </LTooltip>

  <button
    v-else
    v-bind="$attrs"
    type="button"
    :aria-label="label"
    :aria-pressed="active ? true : undefined"
    :disabled="disabled"
    class="lunia-press inline-flex shrink-0 items-center justify-center rounded-[var(--radius-ctrl)] disabled:opacity-35"
    :class="[sizeClass, stateClass]"
  >
    <slot />
  </button>
</template>
