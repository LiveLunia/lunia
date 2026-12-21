<script setup lang="ts">
defineProps<{
  title: string
  detail?: string
}>()
</script>

<template>
  <div class="flex h-full flex-col items-center justify-center gap-2 p-10 text-center">
    <p class="text-[length:var(--font-size-ui)] font-medium text-[var(--text-muted)]">{{ title }}</p>
    <p v-if="detail" class="max-w-sm text-[length:var(--font-size-sm)] text-[var(--text-subtle)]">
      {{ detail }}
    </p>
    <div v-if="$slots.action" class="mt-2">
      <slot name="action" />
    </div>
  </div>
</template>
