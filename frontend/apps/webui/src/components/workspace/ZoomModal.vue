<script setup lang="ts">
import { computed } from 'vue'
import { LDialog } from '@lunia/ui'
import CopyIconButton from '@/components/workspace/CopyIconButton.vue'
import { highlightJson, highlightXmlite } from '@/lib/syntaxHighlight'

const open = defineModel<boolean>('open', { required: true })

const props = withDefaults(
  defineProps<{
    title: string
    meta?: string
    content: string
    mode?: 'prose' | 'code' | 'xmlite' | 'json'
  }>(),
  { mode: 'prose' },
)

const tokens = computed(() => {
  if (props.mode === 'xmlite') return highlightXmlite(props.content)
  if (props.mode === 'json') return highlightJson(props.content)
  return null
})

function tokenClass(kind: string) {
  if (kind === 'plain') return ''
  return `syn-${kind}`
}
</script>

<template>
  <LDialog v-model:open="open" :title="title" width-class="max-w-4xl">
    <div class="mb-3 flex items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-2.5">
      <span v-if="meta" class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] text-[var(--text-muted)]">{{ meta }}</span>
      <span v-else />
      <CopyIconButton :text="content" show-label label="复制全文" toast-title="已复制" />
    </div>

    <div
      class="max-h-[68vh] overflow-auto rounded-[var(--radius-md)] border border-[var(--code-border)] p-5"
      :class="
        mode === 'prose'
          ? 'bg-[var(--surface-app)] text-[var(--text-primary)]'
          : 'bg-[var(--code-surface)] text-[var(--code-text)]'
      "
    >
      <pre
        v-if="tokens"
        class="m-0 whitespace-pre-wrap break-words font-mono text-[length:var(--font-size-code)] leading-[var(--leading-code)] select-text"
      ><span v-for="(tk, i) in tokens" :key="i" :class="tokenClass(tk.kind)">{{ tk.text }}</span></pre>

      <pre
        v-else
        class="m-0 whitespace-pre-wrap break-words select-text"
        :class="
          mode === 'prose'
            ? 'text-[length:var(--font-size-body)] leading-[var(--leading-editor)]'
            : 'font-mono text-[length:var(--font-size-code)] leading-[var(--leading-code)]'
        "
      >{{ content }}</pre>
    </div>
  </LDialog>
</template>
