<script setup lang="ts">
const model = defineModel<string>({ default: '' })

withDefaults(
  defineProps<{
    mono?: boolean
    invalid?: boolean
    size?: 'sm' | 'md' | 'lg'
    disabled?: boolean
  }>(),
  {
    mono: false,
    invalid: false,
    size: 'lg',
    disabled: false,
  },
)

const emit = defineEmits<{
  change: [e: Event]
}>()

function onChange(e: Event) {
  model.value = (e.target as HTMLSelectElement).value
  emit('change', e)
}
</script>

<template>
  <select
    :value="model"
    :disabled="disabled"
    class="w-full rounded-[var(--radius-ctrl)] border bg-[var(--surface-panel)] text-[var(--text-primary)] focus:border-[var(--border-focus)] focus:outline-none disabled:opacity-50"
    :class="[
      size === 'sm'
        ? 'h-[var(--ctrl-sm)] px-2.5 text-[length:var(--font-size-ui)]'
        : size === 'md'
          ? 'h-[var(--ctrl-md)] px-3 text-[length:var(--font-size-ui)]'
          : 'h-[var(--ctrl-lg)] px-3.5 text-[length:var(--font-size-body)]',
      mono ? 'font-mono text-[length:var(--font-size-code)]' : '',
      invalid ? 'border-[var(--status-danger)]' : 'border-[var(--border-default)]',
    ]"
    @change="onChange"
  >
    <slot />
  </select>
</template>
