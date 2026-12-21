<script setup lang="ts">
import { Check, Copy } from 'lucide-vue-next'
import { ref } from 'vue'
import { LTooltip } from '@lunia/ui'
import { copyText } from '@/lib/utils'
import { useToastStore } from '@/stores/toastStore'

const props = withDefaults(
  defineProps<{
    text: string
    label?: string
    tooltip?: string
    toastTitle?: string
    showLabel?: boolean
    size?: 'sm' | 'md'
  }>(),
  {
    label: '复制',
    tooltip: '复制',
    toastTitle: '已复制到剪贴板',
    showLabel: false,
    size: 'md',
  },
)

const toast = useToastStore()
const copied = ref(false)
let timer: number | null = null

async function onCopy() {
  const ok = await copyText(props.text)
  if (!ok) {
    toast.push({ title: '复制失败', tone: 'error' })
    return
  }
  copied.value = true
  toast.push({ title: props.toastTitle, tone: 'success' })
  if (timer) window.clearTimeout(timer)
  timer = window.setTimeout(() => {
    copied.value = false
  }, 1800)
}
</script>

<template>
  <LTooltip :text="copied ? '已复制' : tooltip">
    <button
      type="button"
      :aria-label="copied ? '已复制' : tooltip"
      :data-copied="copied ? 'true' : 'false'"
      class="lunia-press inline-flex shrink-0 items-center justify-center gap-1.5 rounded-[var(--radius-ctrl)] font-medium select-none"
      :class="[
        showLabel
          ? size === 'sm'
            ? 'h-[var(--ctrl-xs)] px-2.5 text-[length:var(--font-size-sm)]'
            : 'h-[var(--ctrl-sm)] px-3 text-[length:var(--font-size-ui)]'
          : size === 'sm'
            ? 'h-[var(--ctrl-xs)] w-[var(--ctrl-xs)]'
            : 'h-[var(--ctrl-sm)] w-[var(--ctrl-sm)]',
        copied
          ? 'bg-[var(--status-success-bg)] text-[var(--status-success)]'
          : 'text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]',
      ]"
      @click.stop="onCopy"
    >
      <Check v-if="copied" class="h-3.5 w-3.5 shrink-0" />
      <Copy v-else class="h-3.5 w-3.5 shrink-0" />
      <span v-if="showLabel">{{ copied ? '已复制' : label }}</span>
    </button>
  </LTooltip>
</template>
