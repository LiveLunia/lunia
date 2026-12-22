<script setup lang="ts">
import { HelpCircle } from 'lucide-vue-next'
import LPopover from './LPopover.vue'

const open = defineModel<boolean>('open', { default: false })

const props = withDefaults(
  defineProps<{
    label: string
    title?: string
    side?: 'top' | 'right' | 'bottom' | 'left'
    align?: 'start' | 'center' | 'end'
    widthClass?: string
    size?: 'xs' | 'sm'
  }>(),
  {
    side: 'bottom',
    align: 'end',
    widthClass: 'w-80',
    size: 'xs',
  },
)
</script>

<template>
  <LPopover
    v-model:open="open"
    :side="props.side"
    :align="props.align"
    :width-class="props.widthClass"
    focus-container-on-open
  >
    <template #trigger>
      <button
        type="button"
        :aria-label="props.label"
        :aria-expanded="open"
        :title="props.label"
        class="lunia-press inline-flex shrink-0 items-center justify-center rounded-[var(--radius-ctrl)] text-[var(--text-subtle)] transition-colors hover:bg-[var(--surface-recess)] hover:text-[var(--accent-primary)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--accent-primary)]"
        :class="props.size === 'sm' ? 'h-7 w-7' : 'h-6 w-6'"
      >
        <HelpCircle :class="props.size === 'sm' ? 'h-4 w-4' : 'h-3.5 w-3.5'" :stroke-width="1.8" />
      </button>
    </template>

    <div class="space-y-2 text-[length:var(--font-size-sm)] leading-[var(--leading-body)] text-[var(--text-secondary)]">
      <div
        v-if="props.title"
        class="lunia-title text-[length:var(--font-size-ui)] text-[var(--text-primary)]"
      >
        {{ props.title }}
      </div>
      <slot />
    </div>
  </LPopover>
</template>
