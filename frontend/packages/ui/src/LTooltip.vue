<script setup lang="ts">
import { TooltipContent, TooltipPortal, TooltipRoot, TooltipTrigger } from 'reka-ui'

withDefaults(
  defineProps<{
    text: string
    side?: 'top' | 'right' | 'bottom' | 'left'
    shortcut?: string
  }>(),
  { side: 'bottom' },
)
</script>

<template>
  <TooltipRoot>
    <TooltipTrigger as-child>
      <slot />
    </TooltipTrigger>
    <TooltipPortal>
      <TooltipContent
        :side="side"
        :side-offset="7"
        class="lunia-tooltip z-[var(--z-tooltip)] flex max-w-[320px] items-center gap-2 rounded-[var(--radius-ctrl)] border border-[var(--tooltip-border)] bg-[var(--tooltip-bg)] px-2.5 py-1.5 text-[length:var(--font-size-micro)] leading-snug text-[var(--tooltip-text)] shadow-[var(--shadow-float)]"
      >
        <span>{{ text }}</span>
        <kbd
          v-if="shortcut"
          class="shrink-0 rounded-[var(--radius-xs)] bg-[var(--tooltip-kbd-bg)] px-1.5 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--tooltip-muted)]"
        >
          {{ shortcut }}
        </kbd>
      </TooltipContent>
    </TooltipPortal>
  </TooltipRoot>
</template>
