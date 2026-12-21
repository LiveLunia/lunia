import { ref, computed, shallowRef, onUnmounted } from 'vue'
import { tick, sum, type Plan, type Job, type Trial } from '../domain/benchmark'
import { datasets, simulate } from '../mocks/benchmark'
import { clone, restore, stash, models, prompts, graphNames } from '../stores/studio'
const base: Plan = {
  dataset: datasets[0],
  repeats: 3,
  parallel: 8,
  budget: 5,
  seed: 83,
  groups: models.map((model) => ({
    model,
    prompt: prompts[0],
    graph: graphNames[0],
    temperature: 0.75,
    topP: 0.92,
  })),
}
function initial(): Job {
  const rows = simulate(base)
  return { plan: base, state: '已完成', done: rows.length, spent: sum(rows, 'cost') }
}
export function useJob() {
  const saved = restore('job', initial())
  if (saved.state === '运行中') saved.state = '已暂停'
  const job = ref(saved)
  const draft = ref(clone(saved.plan))
  const archive = shallowRef(restore<Job[]>('experiments', []))
  function remember() {
    const others = archive.value.filter((j) => j.started !== job.value.started)
    archive.value = [clone(job.value), ...others].slice(0, 8)
    stash('experiments', archive.value)
  }
  function reopen(index: number) {
    const selected = archive.value[index]
    if (!selected || active.value) return
    remember()
    archive.value = archive.value.filter((j) => j.started !== selected.started)
    stash('experiments', archive.value)
    job.value = clone(selected)
    queue.value = simulate(job.value.plan)
    draft.value = clone(selected.plan)
    budget.value = selected.plan.budget
    checkpoint()
  }
  const queue = shallowRef<Trial[]>(simulate(job.value.plan))
  const rows = computed(() => queue.value.slice(0, job.value.done))
  const active = computed(() => job.value.state === '运行中')
  const budget = ref(job.value.plan.budget)
  function checkpoint() {
    stash('job', job.value)
  }
  function start() {
    const plan = clone(draft.value)
    remember()
    job.value = { started: Date.now(), plan, done: 0, state: '运行中', spent: 0 }
    budget.value = plan.budget
    queue.value = simulate(plan)
    checkpoint()
  }
  function control(state: '运行中' | '已暂停' | '已取消') {
    if (state === '运行中') {
      if (!budget.value || budget.value < job.value.spent) return
      job.value.plan.budget = budget.value
    }
    job.value.state = state
    checkpoint()
  }
  const timer = window.setInterval(() => {
    if (!active.value) return
    tick(job.value, queue.value)
    checkpoint()
  }, 350)
  onUnmounted(() => clearInterval(timer))
  return { job, draft, archive, reopen, queue, rows, active, budget, start, control }
}
