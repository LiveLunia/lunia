import { arbitrate, type Rule } from './routing.ts'
export interface DispatchPlan {
  version: number
  rules: Rule[]
  mode: string
  parallel: number
  overlap: '排队' | '抢占' | '丢弃'
}
export type Task = {
  id: number
  name: string
  event: string
  version: number
  status: '等待中' | '运行中' | '完成' | '取消' | '跳过'
  until: number
}
export function release(tasks: Task[], parallel: number, now: number) {
  let free = parallel
  for (const t of tasks) {
    if (t.status === '运行中' && t.until <= now) t.status = '完成'
    if (t.status === '运行中') free--
  }
  for (const t of tasks) {
    if (free > 0 && t.status === '等待中') {
      t.status = '运行中'
      t.until = now + 4200
      free--
    }
  }
}
export function dispatch(tasks: Task[], plan: DispatchPlan, event: string, text: string, now: number) {
  release(tasks, plan.parallel, now)
  const { routes } = arbitrate(plan.rules, event, text)
  for (const { rule, status } of routes) {
    if (!['派发', '仅观察'].includes(status)) continue
    const same = tasks.filter((t) => t.name === rule.name && (t.status === '等待中' || t.status === '运行中'))
    if (plan.overlap === '抢占') same.forEach((t) => (t.status = '取消'))
    tasks.push({
      id: (tasks.at(-1)?.id ?? 0) + 1,
      name: rule.name,
      event,
      version: plan.version,
      status: plan.overlap === '丢弃' && same.length ? '跳过' : '等待中',
      until: 0,
    })
  }
  release(tasks, plan.parallel, now)
}
export function reload(tasks: Task[], next: DispatchPlan, now: number) {
  if (next.mode === '取消旧任务')
    for (const task of tasks) if (task.status === '运行中' || task.status === '等待中') task.status = '取消'
  release(tasks, next.parallel, now)
}
