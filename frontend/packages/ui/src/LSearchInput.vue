<script setup lang="ts">
import { Search, X } from 'lucide-vue-next'

const model = defineModel<string>({ default: '' })

withDefaults(
  defineProps<{
    placeholder?: string
    ariaLabel?: string
    widthClass?: string
  }>(),
  {
    placeholder: '搜索…',
    ariaLabel: '搜索',
    widthClass: 'w-60',
  },
)
</script>

<template>
  <div class="relative" :class="widthClass">
    <Search
      class="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-subtle)]"
    />
    <input
      v-model="model"
      type="search"
      :placeholder="placeholder"
      :aria-label="ariaLabel"
      class="lunia-search-input h-[34px] w-full rounded-[var(--radius-ctrl)] border border-[var(--border-default)] bg-[var(--surface-app)] pr-8 pl-8 text-[length:var(--font-size-ui)] text-[var(--text-primary)] placeholder:text-[var(--text-subtle)] focus:border-[var(--border-focus)] focus:bg-[var(--surface-panel)] focus:outline-none"
    />
    <button
      v-if="model"
      type="button"
      aria-label="清空搜索"
      class="lunia-press absolute top-1/2 right-1.5 inline-flex h-5 w-5 -translate-y-1/2 items-center justify-center rounded-[var(--radius-xs)] text-[var(--text-subtle)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
      @click="model = ''"
    >
      <X class="h-3 w-3" />
    </button>
  </div>
</template>

<style scoped>
.lunia-search-input {
  appearance: none;
  -webkit-appearance: none;
}

/* Keep vendor pseudo-elements in separate rules so Chromium/Safari never invalidate the list on unknown ::-ms-* */
.lunia-search-input::-webkit-search-decoration {
  display: none;
  -webkit-appearance: none;
  appearance: none;
}
.lunia-search-input::-webkit-search-cancel-button {
  display: none;
  -webkit-appearance: none;
  appearance: none;
}
.lunia-search-input::-webkit-search-results-button {
  display: none;
  -webkit-appearance: none;
  appearance: none;
}
.lunia-search-input::-webkit-search-results-decoration {
  display: none;
  -webkit-appearance: none;
  appearance: none;
}
.lunia-search-input::-ms-clear {
  display: none;
}
</style>
