<script setup lang="ts">
const model = defineModel<string | number>({ default: '' })

withDefaults(
  defineProps<{
    type?: string
    placeholder?: string
    mono?: boolean
    invalid?: boolean
    size?: 'sm' | 'md' | 'lg'
    disabled?: boolean
    autocomplete?: string
    min?: number | string
    max?: number | string
    step?: number | string
  }>(),
  {
    type: 'text',
    mono: false,
    invalid: false,
    size: 'lg',
    disabled: false,
  },
)

const emit = defineEmits<{
  input: [e: Event]
}>()

let composing = false

function syncValue(el: HTMLInputElement, e: Event) {
  model.value = el.type === 'number' ? (el.value === '' ? '' : Number(el.value)) : el.value
  emit('input', e)
}

function onCompositionStart() {
  composing = true
}

function onCompositionEnd(e: CompositionEvent) {
  if (!composing) return
  composing = false
  syncValue(e.target as HTMLInputElement, e)
}

function onInput(e: Event) {
  if (composing || (e as InputEvent).isComposing) return
  syncValue(e.target as HTMLInputElement, e)
}
</script>

<template>
  <input
    :value="model"
    :type="type"
    :placeholder="placeholder"
    :disabled="disabled"
    :autocomplete="autocomplete"
    :min="min"
    :max="max"
    :step="step"
    class="lunia-input w-full rounded-[var(--radius-ctrl)] border bg-[var(--surface-panel)] text-[var(--text-primary)] placeholder:text-[var(--text-subtle)] focus:border-[var(--border-focus)] focus:outline-none disabled:opacity-50"
    :class="[
      size === 'sm'
        ? 'h-[var(--ctrl-sm)] px-2.5 text-[length:var(--font-size-ui)]'
        : size === 'md'
          ? 'h-[var(--ctrl-md)] px-3 text-[length:var(--font-size-ui)]'
          : 'h-[var(--ctrl-lg)] px-3.5 text-[length:var(--font-size-body)]',
      mono ? 'font-mono text-[length:var(--font-size-code)]' : '',
      invalid ? 'border-[var(--status-danger)]' : 'border-[var(--border-default)]',
    ]"
    @compositionstart="onCompositionStart"
    @compositionend="onCompositionEnd"
    @input="onInput"
  />
</template>

<style scoped>
/* Keep vendor pseudo-elements in separate rules so each engine applies the ones it supports */
.lunia-input::-ms-reveal {
  display: none;
}
.lunia-input::-ms-clear {
  display: none;
}
.lunia-input::-webkit-search-decoration {
  display: none;
  -webkit-appearance: none;
  appearance: none;
}
.lunia-input::-webkit-search-cancel-button {
  display: none;
  -webkit-appearance: none;
  appearance: none;
}
.lunia-input::-webkit-search-results-button {
  display: none;
  -webkit-appearance: none;
  appearance: none;
}
.lunia-input::-webkit-search-results-decoration {
  display: none;
  -webkit-appearance: none;
  appearance: none;
}
</style>
