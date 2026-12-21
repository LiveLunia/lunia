import type { Fragment } from './lab.ts'
export const labels = {
  persona: '人格一致性',
  natural: '自然度',
  memory: '记忆准确性',
  emotion: '情感贴合度',
  quality: '综合质量',
  latency: '端到端延迟',
  ttft: '首字延迟',
  speed: '生成速度',
  cost: '单次成本',
}
export const dimensions = ['persona', 'natural', 'memory', 'emotion'] as const
export type Metric = keyof typeof labels
export const metrics = Object.keys(labels) as Metric[]
export const unitOf = (m: Metric) =>
  m === 'latency' || m === 'ttft' ? 'ms' : m === 'cost' ? '¥' : m === 'speed' ? 'tok/s' : '分'
export function fmt(n: number, m?: Metric) {
  if (!Number.isFinite(n)) return '—'
  return n.toFixed(m === 'cost' ? 5 : m === 'latency' || m === 'ttft' ? 0 : 2)
}
export const statuses = ['成功', '失败', '超时', '异常'] as const
export interface Scheme {
  model: string
  temperature: number
  topP: number
  graph: string
  prompt: string
  parts?: Fragment[]
}
export interface Plan {
  dataset: string
  repeats: number
  parallel: number
  budget: number
  groups: Scheme[]
  seed: number
}
export interface Trial extends Record<Metric, number> {
  id: string
  group: number
  caseId: number
  scene: string
  turn: number
  rep: number
  status: (typeof statuses)[number]
  input: string
  output: string
  error: string
  inputTokens: number
  outputTokens: number
  cached: number
}
export const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : NaN)
export const sum = (xs: Trial[], k: 'cost' | 'cached' | 'inputTokens' | 'outputTokens') =>
  xs.reduce((a, b) => a + b[k], 0)
export function quantile(sorted: number[], q: number) {
  const i = (sorted.length - 1) * q,
    a = Math.floor(i)
  return sorted.length ? sorted[a] + (i - a) * (sorted[Math.ceil(i)] - sorted[a]) : NaN
}
export function random(seed: number) {
  let x = seed >>> 0
  return () => {
    x = (Math.imul(1664525, x) + 1013904223) >>> 0
    return x / 4294967296
  }
}
export const success = (t: Trial) => t.status === '成功'
// Cluster bootstrap keeps repetitions and turns from one case together.
export function stats(trials: Trial[], metric: Metric) {
  const ok = trials.filter(success)
  const xs = ok.map((t) => t[metric]).sort((a, b) => a - b)
  const avg = mean(xs)
  const sd = xs.length < 2 ? NaN : Math.sqrt(xs.reduce((v, x) => v + (x - avg) ** 2, 0) / (xs.length - 1))
  const cases = new Map<number, number[]>()
  for (const t of ok) {
    if (!cases.has(t.caseId)) cases.set(t.caseId, [])
    cases.get(t.caseId)!.push(t[metric])
  }
  const buckets = [...cases.values()].map((a) => [mean(a) * a.length, a.length])
  const rng = random(809)
  const samples =
    buckets.length < 4
      ? []
      : Array.from({ length: 600 }, () => {
          let total = 0,
            count = 0
          for (let i = 0; i < buckets.length; i++) {
            const [s, n] = buckets[Math.floor(rng() * buckets.length)]
            total += s
            count += n
          }
          return total / count
        }).sort((a, b) => a - b)
  return {
    n: xs.length,
    count: trials.length,
    avg,
    sd,
    p50: quantile(xs, 0.5),
    p95: quantile(xs, 0.95),
    lower: quantile(samples, 0.025),
    upper: quantile(samples, 0.975),
    rate: (xs.length / trials.length) * 100,
    cost: sum(trials, 'cost'),
    hit: (sum(trials, 'cached') / sum(trials, 'inputTokens')) * 100,
  }
}
export type RunState = '已完成' | '运行中' | '已暂停' | '已取消' | '预算暂停'
export interface Job {
  started?: number
  plan: Plan
  done: number
  spent: number
  state: RunState
}
export function tick(job: Job, rows: Trial[]) {
  if (job.state !== '运行中') return
  for (let i = 0; i < job.plan.parallel && job.done < rows.length; i++) {
    const cost = rows[job.done].cost
    if (job.spent + cost > job.plan.budget) {
      job.state = '预算暂停'
      return
    }
    job.spent += cost
    job.done++
  }
  if (job.done === rows.length) job.state = '已完成'
}
