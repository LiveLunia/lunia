<script setup lang="ts">
import { AlertCircle, AlertTriangle, Check, Info, X } from 'lucide-vue-next'

export type ToastTone = 'success' | 'warning' | 'error' | 'neutral'

export interface ToastItem {
  id: string
  tone: ToastTone
  title: string
  detail?: string
}

defineProps<{
  items: ToastItem[]
}>()

const emit = defineEmits<{
  dismiss: [id: string]
  pause: []
  resume: []
}>()
</script>

<template>
  <div
    class="pointer-events-none fixed right-5 bottom-12 z-[var(--z-toast)] flex w-[min(92vw,368px)] flex-col items-end gap-2"
    aria-live="polite"
    @mouseenter="emit('pause')"
    @mouseleave="emit('resume')"
  >
    <TransitionGroup name="lunia-toast">
      <div
        v-for="item in items"
        :key="item.id"
        class="pointer-events-auto flex w-full items-start gap-2.5 rounded-[var(--radius-md)] border bg-[var(--surface-panel)] px-4 py-3 text-[var(--text-primary)] shadow-[var(--shadow-float)]"
        :class="{
          'border-[var(--status-success-border)]': item.tone === 'success',
          'border-[var(--status-warning-border)]': item.tone === 'warning',
          'border-[var(--status-danger-border)]': item.tone === 'error',
          'border-[var(--border-default)]': item.tone === 'neutral',
        }"
      >
        <Check v-if="item.tone === 'success'" class="mt-0.5 h-4 w-4 shrink-0 text-[var(--status-success)]" />
        <AlertTriangle
          v-else-if="item.tone === 'warning'"
          class="mt-0.5 h-4 w-4 shrink-0 text-[var(--status-warning)]"
        />
        <AlertCircle v-else-if="item.tone === 'error'" class="mt-0.5 h-4 w-4 shrink-0 text-[var(--status-danger)]" />
        <Info v-else class="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent-primary)]" />

        <div class="min-w-0 flex-1">
          <p class="text-[length:var(--font-size-ui)] font-medium leading-snug">{{ item.title }}</p>
          <p v-if="item.detail" class="mt-0.5 text-[length:var(--font-size-sm)] leading-relaxed text-[var(--text-secondary)]">
            {{ item.detail }}
          </p>
        </div>

        <button
          type="button"
          class="lunia-press rounded-[var(--radius-xs)] p-1 text-[var(--text-subtle)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
          aria-label="关闭通知"
          @click="emit('dismiss', item.id)"
        >
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
    </TransitionGroup>
  </div>
</template>
