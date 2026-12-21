<script setup lang="ts">
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'

const open = defineModel<boolean>('open', { default: false })

withDefaults(
  defineProps<{
    side?: 'top' | 'right' | 'bottom' | 'left'
    align?: 'start' | 'center' | 'end'
    widthClass?: string
  }>(),
  { side: 'bottom', align: 'end', widthClass: 'w-80' },
)
</script>

<template>
  <PopoverRoot v-model:open="open">
    <PopoverTrigger as-child>
      <slot name="trigger" />
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        :side="side"
        :align="align"
        :side-offset="7"
        :collision-padding="14"
        class="lunia-popover lunia-ui-popover z-[var(--z-popover)] rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--surface-panel)] p-3.5 text-[var(--text-primary)] shadow-[var(--shadow-float)] outline-none"
        :class="widthClass"
      >
        <slot />
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
