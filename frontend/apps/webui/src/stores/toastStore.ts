import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface ToastMessage {
  id: string
  title: string
  detail?: string
  tone: 'neutral' | 'success' | 'warning' | 'error'
  remainingMs: number
}

export const useToastStore = defineStore('lunia-toast', () => {
  const items = ref<ToastMessage[]>([])
  const timers = new Map<string, number>()

  function startTimer(id: string, ms: number) {
    stopTimer(id)
    const handle = window.setTimeout(() => dismiss(id), ms)
    timers.set(id, handle)
  }

  function stopTimer(id: string) {
    const existing = timers.get(id)
    if (existing !== undefined) {
      window.clearTimeout(existing)
      timers.delete(id)
    }
  }

  function push(payload: { title: string; detail?: string; tone?: ToastMessage['tone']; durationMs?: number }) {
    const id = `t-${Date.now()}-${Math.random().toString(16).slice(2, 5)}`
    const duration = payload.durationMs ?? 2800
    items.value.push({
      id,
      title: payload.title,
      detail: payload.detail,
      tone: payload.tone ?? 'neutral',
      remainingMs: duration,
    })
    if (items.value.length > 3) {
      const oldest = items.value.shift()
      if (oldest) stopTimer(oldest.id)
    }
    startTimer(id, duration)
  }

  function pauseAll() {
    for (const item of items.value) stopTimer(item.id)
  }

  function resumeAll() {
    for (const item of items.value) startTimer(item.id, 1600)
  }

  function dismiss(id: string) {
    stopTimer(id)
    items.value = items.value.filter((i) => i.id !== id)
  }

  return { items, push, pauseAll, resumeAll, dismiss }
})
