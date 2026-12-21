<script setup lang="ts">
import { computed } from 'vue'

export type StatusBadgeTone =
  | 'neutral'
  | 'accent'
  | 'running'
  | 'stopped'
  | 'starting'
  | 'error'
  | 'success'
  | 'warning'
  | 'info'
  | 'danger'

const props = withDefaults(
  defineProps<{
    tone?: StatusBadgeTone
    size?: 'xs' | 'sm'
    mono?: boolean
    bordered?: boolean
    tactile?: boolean
  }>(),
  {
    tone: 'neutral',
    size: 'sm',
    mono: false,
    bordered: false,
    tactile: true,
  },
)

const toneClass = computed(() => {
  switch (props.tone) {
    case 'accent':
      return props.bordered
        ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)] border border-[var(--accent-border)]'
        : 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
    case 'running':
      return props.bordered
        ? 'bg-[var(--status-running-bg)] text-[var(--status-running-text)] border border-[var(--status-running-border)]'
        : 'bg-[var(--status-running-bg)] text-[var(--status-running-text)]'
    case 'stopped':
      return props.bordered
        ? 'bg-[var(--status-stopped-bg)] text-[var(--status-stopped-text)] border border-[var(--status-stopped-border)]'
        : 'bg-[var(--status-stopped-bg)] text-[var(--status-stopped-text)]'
    case 'starting':
      return props.bordered
        ? 'bg-[var(--status-starting-bg)] text-[var(--status-starting-text)] border border-[var(--status-starting-border)]'
        : 'bg-[var(--status-starting-bg)] text-[var(--status-starting-text)]'
    case 'error':
    case 'danger':
      return props.bordered
        ? 'bg-[var(--status-danger-bg)] text-[var(--status-danger)] border border-[var(--status-danger-border)]'
        : 'bg-[var(--status-danger-bg)] text-[var(--status-danger)]'
    case 'success':
      return props.bordered
        ? 'bg-[var(--status-success-bg)] text-[var(--status-success)] border border-[var(--status-success-border)]'
        : 'bg-[var(--status-success-bg)] text-[var(--status-success)]'
    case 'warning':
      return props.bordered
        ? 'bg-[var(--status-warning-bg)] text-[var(--status-warning)] border border-[var(--status-warning-border)]'
        : 'bg-[var(--status-warning-bg)] text-[var(--status-warning)]'
    case 'info':
      return props.bordered
        ? 'bg-[var(--status-info-bg)] text-[var(--status-info)] border border-[var(--status-info-border)]'
        : 'bg-[var(--status-info-bg)] text-[var(--status-info)]'
    default:
      return props.bordered
        ? 'bg-[var(--surface-muted)] text-[var(--text-secondary)] border border-[var(--border-default)]'
        : 'bg-[var(--surface-muted)] text-[var(--text-muted)]'
  }
})
</script>

<template>
  <span
    class="inline-flex shrink-0 items-center gap-1 font-medium"
    :class="[
      tactile ? 'lunia-chip-tactile' : '',
      size === 'xs'
        ? 'rounded-[var(--radius-xs)] px-1.5 py-0.5 text-[length:var(--font-size-micro)]'
        : 'rounded-[var(--radius-tag)] px-2 py-0.5 text-[length:var(--font-size-micro)]',
      mono ? 'font-mono' : '',
      toneClass,
    ]"
  >
    <slot />
  </span>
</template>
