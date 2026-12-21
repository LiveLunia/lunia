import { ref, shallowRef } from 'vue'
import { useWorkspaceLifecycle } from '../composables/useLifecycle'
import type { Editor } from './useDocument'
import { sample } from '../mocks/graphs'
import { notify } from '../stores/studio'
import type { Unit } from '../domain/graph'
export function useTrace(doc: Editor) {
  const state = ref<'idle' | 'running' | 'paused' | 'done'>('idle')
  const queue = shallowRef<Unit[]>([])
  const logs = ref<{ id: string; title: string; text: string; ms: number }[]>([])
  const visible = ref(false)
  const current = ref('')
  let timer = 0
  function stop() {
    clearTimeout(timer)
    state.value = 'idle'
    current.value = ''
  }
  function start(single = false) {
    const { g, ids } = doc.snapshot()
    let todo = g.nodes.filter((n) => !n.data.muted && (!single || ids.includes(n.id)))
    if (!todo.length) {
      notify(single ? '请先选择要运行的节点' : '没有可运行的节点')
      return false
    }
    const steps: Unit[] = []
    while (todo.length) {
      const pending = new Set(todo.map((n) => n.id))
      const next =
        todo.find((n) => !g.edges.some((e) => e.target === n.id && pending.has(e.source))) ?? todo[0]
      steps.push(next)
      todo = todo.filter((n) => n !== next)
    }
    queue.value = steps
    logs.value = []
    visible.value = true
    return true
  }
  function advance(step = false) {
    clearTimeout(timer)
    const n = queue.value[logs.value.length]
    if (!n) {
      state.value = 'done'
      current.value = ''
      return
    }
    current.value = n.id
    logs.value.push({
      id: n.id,
      title: n.data.title,
      text: sample(n.data),
      ms: n.data.kind === 'LLM' ? 862 : 4 + (logs.value.length % 14),
    })
    if (step || n.data.break) {
      state.value = 'paused'
      return
    }
    state.value = 'running'
    timer = window.setTimeout(() => advance(), queue.value.length > 40 ? 65 : 440)
  }
  function run(mode: 'single' | 'run' | 'pause' | 'debug' | 'stop' | 'step') {
    if (mode === 'stop') {
      stop()
      return
    }
    if (mode === 'pause' && state.value === 'running') {
      clearTimeout(timer)
      state.value = 'paused'
      return
    }
    if (mode === 'pause' && state.value !== 'paused') return
    if (mode === 'single' || mode === 'run' || state.value === 'idle' || state.value === 'done') {
      stop()
      if (!start(mode === 'single')) return
    }
    advance(mode === 'step')
  }
  useWorkspaceLifecycle(() => {}, stop)
  return { state, logs, visible, current, run, stop }
}
