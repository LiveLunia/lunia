<script setup lang="ts">
import { SwitchRoot, SwitchThumb } from 'reka-ui'

const model = defineModel<boolean>({ required: true })

withDefaults(
  defineProps<{
    ariaLabel?: string
    disabled?: boolean
  }>(),
  { ariaLabel: '开关', disabled: false },
)
</script>

<template>
  <SwitchRoot
    v-model="model"
    :disabled="disabled"
    :aria-label="ariaLabel"
    class="relative inline-flex h-[20px] w-[36px] shrink-0 cursor-pointer items-center rounded-[var(--radius-tag)] border p-[2px] outline-none transition-[background-color,border-color] duration-150 disabled:cursor-not-allowed disabled:opacity-45"
    :class="
      model
        ? 'border-[var(--accent-primary)] bg-[var(--accent-primary)]'
        : 'border-[var(--border-strong)] bg-[var(--surface-recess)]'
    "
  >
    <SwitchThumb
      class="block h-[14px] w-[14px] rounded-[var(--radius-xs)] bg-[var(--surface-panel)] shadow-[var(--shadow-xs)] transition-transform duration-[170ms] ease-[var(--ease-spring)]"
      :class="model ? 'translate-x-[16px]' : 'translate-x-0'"
    />
  </SwitchRoot>
</template>
