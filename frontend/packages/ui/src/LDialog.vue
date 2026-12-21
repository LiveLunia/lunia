<script setup lang="ts">
import { X } from 'lucide-vue-next'
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from 'reka-ui'

const open = defineModel<boolean>('open', { required: true })

withDefaults(
  defineProps<{
    title: string
    description?: string
    widthClass?: string
  }>(),
  { widthClass: 'max-w-lg' },
)
</script>

<template>
  <DialogRoot v-model:open="open">
    <DialogPortal>
      <DialogOverlay class="lunia-scrim lunia-ui-scrim fixed inset-0 z-[var(--z-scrim)] bg-[var(--scrim)] backdrop-blur-[2px]" />
      <DialogContent
        class="lunia-modal lunia-ui-dialog fixed top-1/2 left-1/2 z-[var(--z-dialog)] w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--surface-panel)] p-6 text-[var(--text-primary)] shadow-[var(--shadow-modal)] outline-none"
        :class="widthClass"
      >
        <div class="flex items-start justify-between gap-4">
          <div>
            <DialogTitle class="lunia-title text-[length:var(--font-size-h2)] text-[var(--text-primary)]">
              {{ title }}
            </DialogTitle>
            <DialogDescription
              v-if="description"
              class="mt-1 text-[length:var(--font-size-ui)] leading-relaxed text-[var(--text-secondary)]"
            >
              {{ description }}
            </DialogDescription>
          </div>
          <DialogClose
            class="lunia-press rounded-[var(--radius-ctrl)] p-1.5 text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
            aria-label="关闭"
          >
            <X class="h-4 w-4" />
          </DialogClose>
        </div>

        <div class="mt-4">
          <slot />
        </div>

        <div v-if="$slots.footer" class="mt-6 flex items-center justify-end gap-2">
          <slot name="footer" />
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
