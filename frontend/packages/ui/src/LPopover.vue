<script setup lang="ts">
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { ref } from 'vue'

const open = defineModel<boolean>('open', { default: false })

const props = withDefaults(
  defineProps<{
    side?: 'top' | 'right' | 'bottom' | 'left'
    align?: 'start' | 'center' | 'end'
    widthClass?: string
    focusContainerOnOpen?: boolean
  }>(),
  { side: 'bottom', align: 'end', widthClass: 'w-80', focusContainerOnOpen: false },
)

const containerRef = ref<HTMLElement | null>(null)

function onOpenAutoFocus(event: Event) {
  if (!props.focusContainerOnOpen) return
  event.preventDefault()
  containerRef.value?.focus({ preventScroll: true })
}
</script>

<template>
  <PopoverRoot v-model:open="open">
    <PopoverTrigger as-child>
      <slot name="trigger" />
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        :side="props.side"
        :align="props.align"
        :side-offset="7"
        :collision-padding="14"
        class="lunia-popover lunia-ui-popover z-[var(--z-popover)] rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--surface-panel)] p-3.5 text-[var(--text-primary)] shadow-[var(--shadow-float)] outline-none"
        :class="props.widthClass"
        @open-auto-focus="onOpenAutoFocus"
      >
        <div ref="containerRef" tabindex="-1" class="outline-none">
          <slot />
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
