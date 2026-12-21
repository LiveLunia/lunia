import type { Directive } from 'vue'

/** Keeps the painted range track aligned with native keyboard and pointer input. */
function fillRange(el: HTMLInputElement) {
  const min = Number(el.min || 0)
  const width = Number(el.max || 100) - min
  el.style.setProperty('--progress', (width > 0 ? ((el.valueAsNumber - min) / width) * 100 : 0) + '%')
}

export const vFill: Directive<HTMLInputElement> = (el) => {
  // v-model may update el.value later in the same render flush.
  queueMicrotask(() => fillRange(el))
}
