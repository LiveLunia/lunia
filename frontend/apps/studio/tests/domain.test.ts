import test from 'node:test'
import assert from 'node:assert/strict'
import { examples, unit } from '../src/mocks/graphs.ts'
import { catalog, searchNodes } from '../src/domain/catalog.ts'
import { link, colors } from '../src/domain/graph.ts'
import { cablePath } from '../src/graph/cablePath.ts'
import { valid, wire, groupNodes, unpack, swap, layout } from '../src/domain/edits.ts'
import { dispatch, reload, release, type DispatchPlan, type Task } from '../src/domain/scheduler.ts'
import { parseGraphFile, schema } from '../src/domain/graphFile.ts'
import { arbitrate } from '../src/domain/routing.ts'
import { assemble, usage } from '../src/domain/lab.ts'
import { history, variant } from '../src/mocks/lab.ts'
import { simulate, datasets } from '../src/mocks/benchmark.ts'
import { stats, sum, quantile, tick, type Job } from '../src/domain/benchmark.ts'

test('cables are cubic, continuous across the old routing threshold and finite at overlap', () => {
  const coords = (dx: number, dy: number) => {
    const path = cablePath(0, 0, dx, dy)
    assert.match(path, /^M[^A-Z]+C[^A-Z]+(C[^A-Z]+)?$/)
    const numbers = path
      .split(/[MC ]+/)
      .filter(Boolean)
      .map(Number)
    assert.ok(numbers.every(Number.isFinite))
    assert.deepEqual(numbers.slice(-2), [dx, dy])
    assert.equal(numbers[3], 0)
    assert.equal(numbers.at(-3), dy)
    return numbers
  }
  for (const [x, y] of [
    [0, 0],
    [1, 0],
    [3, 4],
    [-1, -1],
    [-60, 300],
    [10, 600],
    [420, -60],
  ])
    coords(x, y)
  const near = coords(-180, 179.99),
    far = coords(-180, 180.01)
  near.forEach((v, i) => assert.ok(Math.abs(v - far[i]) < 0.05))
  const aligned = coords(-360, 0)
  assert.ok(aligned[7] < 0)
  assert.ok(Math.abs(aligned[6] - aligned[4] - (aligned[8] - aligned[6])) < 1e-6)
})
test('arrangement separates loose nodes from short frame lanes and keeps topology', () => {
  const g = examples[0]()
  const links = structuredClone(g.edges)
  const height = (id: string) => (id === 'curve' ? 295 : 210)
  layout(g, [], height)
  const bottom = Math.max(
    ...g.nodes.filter((n) => n.data.frame === 'feeling').map((n) => n.position.y + height(n.id)),
  )
  assert.ok(g.nodes.find((n) => n.id === 'memory')!.position.y > bottom + 28)
  assert.deepEqual(g.edges, links)
})
test('catalog sockets, templates and nested graphs are valid', () => {
  for (const d of Object.values(catalog))
    for (const p of [...d.inputs, ...d.outputs]) assert.ok(colors[p.type])
  for (const make of examples) {
    const g = make()
    assert.equal(new Set(g.nodes.map((n) => n.id)).size, g.nodes.length)
    for (const e of g.edges) assert.ok(valid(g, e), JSON.stringify(e))
    for (const n of g.nodes)
      if (n.data.graph) for (const e of n.data.graph.edges) assert.ok(valid(n.data.graph, e))
  }
  assert.equal(searchNodes('记忆检索')[0].kind, 'Memory')
  assert.ok(searchNodes('cntxt').some((n) => n.kind === 'Context'))
  assert.ok(searchNodes('focus').some((n) => n.kind === 'Focus'))
})
test('group boundary and unpack preserve external links, mismatches never mutate', () => {
  const g = examples[0](),
    size = g.edges.length
  assert.equal(wire(g, link('feel', 1, 'reply', 0)), false)
  const id = groupNodes(g, ['feel', 'curve', 'tone'])!
  assert.ok(g.edges.every((e) => valid(g, e)))
  unpack(
    g,
    g.nodes.find((n) => n.id === id)!,
  )
  assert.equal(g.edges.length, size)
  assert.ok(g.edges.every((e) => valid(g, e)))
})
test('wire replaces occupied target and swaps atomically', () => {
  const g = examples[0]()
  g.nodes.push(unit('Text', 0, 0, 'text'), unit('Text', 0, 0, 'other'))
  const count = g.edges.length
  assert.ok(wire(g, link('text', 0, 'reply', 0)))
  assert.equal(count, g.edges.length)
  assert.ok(swap(g, ['text', 'other']))
  assert.equal(g.edges.at(-1)!.source, 'other')
  assert.equal(swap(g, ['chat', 'curve']), false)
})
test('exclusive event skips fallback but observers remain', () => {
  const base = { event: 'chat.poke', enabled: true, pattern: '', name: 'poke' }
  const result = arbitrate(
    [
      { ...base, priority: 0, policy: '兜底' },
      { ...base, priority: 1, policy: '旁听' },
      { ...base, priority: 20, policy: '独占' },
    ],
    'chat.poke',
    '',
  )
  assert.deepEqual(
    result.routes.map((r) => r.status),
    ['派发', '仅观察', '已让行'],
  )
  assert.equal(result.conflicts.length, 0)
})
test('scheduler respects version, queue, preemption and cancellation', () => {
  const tasks: Task[] = []
  const plan: DispatchPlan = {
    version: 1,
    mode: '排空旧任务',
    parallel: 1,
    overlap: '排队',
    rules: [{ name: 'x', priority: 10, pattern: '', policy: '独占', enabled: true, event: 'chat.poke' }],
  }
  dispatch(tasks, plan, 'chat.poke', '', 0)
  dispatch(tasks, plan, 'chat.poke', '', 20)
  assert.deepEqual(
    tasks.map((t) => t.status),
    ['运行中', '等待中'],
  )
  plan.version = 2
  reload(tasks, plan, 1000)
  release(tasks, 1, 4500)
  assert.equal(tasks[1].version, 1)
  assert.equal(tasks[1].status, '运行中')
  plan.overlap = '抢占'
  dispatch(tasks, plan, 'chat.poke', '', 5000)
  assert.deepEqual(
    tasks.map((t) => t.status),
    ['完成', '取消', '运行中'],
  )
  reload(tasks, { ...plan, mode: '取消旧任务' }, 6000)
  assert.equal(tasks[2].status, '取消')
})
test('graph file roundtrip and invalid wire rejection', () => {
  const graph = examples[0]()
  const encode = () => JSON.stringify({ name: 'test', schema, graph })
  assert.deepEqual(parseGraphFile(encode()).graph, graph)
  graph.edges[0].targetHandle = 'i77'
  assert.throws(() => parseGraphFile(encode()))
})
test('injections move by whole conversation turns and invalidate prefix cache', () => {
  const v = variant('default'),
    r = assemble(v.parts, history, 'example')
  assert.deepEqual(
    r.map((s) => s.id),
    ['p', 'u0', 'a0', 'm', 'u1', 'a1', 'e', 'u2', 'a2', 's', 'last'],
  )
  const before = usage(r, r)
  v.parts[0].depth = 'd0'
  const after = usage(assemble(v.parts, history, 'example'), r)
  assert.equal(before.total, after.total)
  assert.equal(after.cached, 0)
})
const plan = {
  dataset: datasets[0],
  repeats: 2,
  parallel: 3,
  budget: 1,
  groups: [{ model: 'Qwen3 32B', graph: 'g', prompt: 'p', temperature: 0.6, topP: 0.95 }],
  seed: 15,
}
test('statistics and quantile rules refer to the successful population', () => {
  assert.equal(quantile([2, 4, 6, 8], 0.5), 5)
  const rows = simulate(plan),
    values = rows
      .filter((t) => !t.error)
      .map((t) => t.latency)
      .sort((a, b) => a - b)
  const s = stats(rows, 'latency')
  assert.equal(s.n, values.length)
  assert.equal(s.count, 192)
  assert.equal(s.p95, quantile(values, 0.95))
  assert.ok(s.lower < s.avg && s.upper > s.avg)
  assert.ok(rows.every((t) => t.cached <= t.inputTokens && t.ttft < t.latency))
})
test('budget cutoff, cancel and deterministic checkpoint resume do not double bill', () => {
  const rows = simulate(plan)
  const job: Job = { plan: { ...plan, budget: rows[0].cost }, done: 0, state: '运行中', spent: 0 }
  tick(job, rows)
  assert.equal(job.state, '预算暂停')
  assert.equal(job.done, 1)
  job.state = '已取消'
  tick(job, rows)
  assert.equal(job.done, 1)
  job.plan.budget = 1
  job.state = '运行中'
  const replay = simulate(job.plan)
  assert.deepEqual(rows, replay)
  while (job.state === '运行中') tick(job, replay)
  assert.equal(job.done, rows.length)
  assert.equal(job.spent, sum(rows, 'cost'))
})
