<script setup lang="ts">
withDefaults(
  defineProps<{
    as?: 'div' | 'main' | 'aside' | 'section'
    surface?: 'panel' | 'app'
    elevation?: 'card' | 'float'
  }>(),
  {
    as: 'div',
    surface: 'panel',
    elevation: 'card',
  },
)
</script>

<template>
  <component
    :is="as"
    class="rounded-[var(--radius-card)] border border-[var(--border-default)]"
    :class="[
      surface === 'app' ? 'bg-[var(--surface-app)]' : 'bg-[var(--surface-panel)]',
      elevation === 'float' ? 'shadow-[var(--shadow-float)]' : 'shadow-[var(--shadow-card)]',
    ]"
  >
    <slot />
  </component>
</template>
