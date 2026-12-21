<script setup lang="ts">
import { Loader2 } from 'lucide-vue-next'
</script>

<template>
  <div
    class="flex h-full w-full items-center justify-center bg-[var(--surface-app)] text-[var(--text-muted)]"
    role="status"
    aria-live="polite"
  >
    <div
      class="inline-flex items-center gap-2.5 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--surface-panel)] px-4 py-2.5 text-[length:var(--font-size-ui)] shadow-[var(--shadow-card)]"
    >
      <Loader2 class="h-4 w-4 animate-spin text-[var(--accent-primary)]" :stroke-width="1.8" />
      <span>正在加载工作区…</span>
    </div>
  </div>
</template>
