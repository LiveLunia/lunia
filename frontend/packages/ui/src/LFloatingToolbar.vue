<script setup lang="ts">
withDefaults(
  defineProps<{
    ariaLabel?: string
  }>(),
  { ariaLabel: '页面悬浮操作栏' },
)
</script>

<template>
  <div
    role="toolbar"
    :aria-label="ariaLabel"
    class="inline-flex h-[var(--toolbar-height)] max-w-full items-center gap-1 rounded-[var(--radius-toolbar)] border border-[var(--border-float)] bg-[var(--surface-panel)] px-2 shadow-[var(--shadow-toolbar)]"
  >
    <slot />
  </div>
</template>
