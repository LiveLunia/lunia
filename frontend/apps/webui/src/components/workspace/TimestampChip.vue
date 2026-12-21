<script setup lang="ts">
import { Check } from 'lucide-vue-next'
import { ref } from 'vue'
import { LTooltip } from '@lunia/ui'
import { copyText } from '@/lib/utils'
import { useToastStore } from '@/stores/toastStore'

const props = defineProps<{
  value: string
}>()

const toast = useToastStore()
const copied = ref(false)
let timer: number | null = null

async function onCopy() {
  const ok = await copyText(props.value)
  if (!ok) return
  copied.value = true
  toast.push({ title: '已复制时间戳', detail: props.value, tone: 'success' })
  if (timer) window.clearTimeout(timer)
  timer = window.setTimeout(() => {
    copied.value = false
  }, 1500)
}
</script>

<template>
  <LTooltip :text="copied ? '已复制' : '复制时间'">
    <button
      type="button"
      :aria-label="`复制时间戳 ${value}`"
      :data-copied="copied ? 'true' : 'false'"
      class="lunia-press inline-flex shrink-0 items-center gap-1 rounded-[var(--radius-xs)] px-1 py-0.5 font-mono text-[length:var(--font-size-sm)] tabular-nums"
      :class="
        copied
          ? 'bg-[var(--status-success-bg)] text-[var(--status-success)]'
          : 'text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
      "
      @click.stop="onCopy"
    >
      <Check v-if="copied" class="h-3 w-3 shrink-0" />
      <span>{{ value }}</span>
    </button>
  </LTooltip>
</template>
