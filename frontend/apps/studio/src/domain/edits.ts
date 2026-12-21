import { ports } from './catalog.ts'
import { index, compatible, uid, type Graph, type Unit, type Port, type Wire } from './graph.ts'

export function port(g: Graph, id: string, h: string) {
  const node = g.nodes.find((n) => n.id === id)
  if (node) return ports(node.data, h.startsWith('o') ? 'outputs' : 'inputs')[index(h)]
}
export function valid(g: Graph, w: Omit<Wire, 'id'>) {
  const a = port(g, w.source, w.sourceHandle),
    b = port(g, w.target, w.targetHandle)
  return w.source !== w.target && !!a && !!b && compatible(a.type, b.type)
}
export function wire(g: Graph, w: Wire) {
  if (!valid(g, w)) return false
  g.edges = g.edges.filter((e) => e.target !== w.target || e.targetHandle !== w.targetHandle)
  g.edges.push(w)
  return true
}
export function groupNodes(g: Graph, ids: string[]) {
  const nodes = g.nodes.filter((n) => ids.includes(n.id))
  if (!nodes.length) return
  const edges = g.edges.filter((e) => ids.includes(e.source) && ids.includes(e.target))
  g.edges = g.edges.filter((e) => !edges.includes(e))
  const id = uid()
  const inputs: Port[] = [],
    outputs: Port[] = []
  const expose = (n: Unit, out: boolean) => {
    const list = out ? outputs : inputs
    ports(n.data, out ? 'outputs' : 'inputs').forEach((p, i) => {
      const key = (out ? 'o' : 'i') + i
      const match = (e: Wire) =>
        out ? e.source === n.id && e.sourceHandle === key : e.target === n.id && e.targetHandle === key
      const external = g.edges.filter(match)
      if (!external.length && edges.some(match)) return
      for (const e of external) {
        if (out) {
          e.source = id
          e.sourceHandle = 'o' + list.length
        } else {
          e.target = id
          e.targetHandle = 'i' + list.length
        }
      }
      list.push({ ...p, internal: [n.id, i] })
    })
  }
  for (const n of nodes) {
    expose(n, false)
    expose(n, true)
  }
  const position = {
    x: Math.min(...nodes.map((n) => n.position.x)),
    y: Math.min(...nodes.map((n) => n.position.y)),
  }
  g.nodes = g.nodes.filter((n) => !ids.includes(n.id))
  g.nodes.push({
    id,
    position,
    data: {
      kind: 'Subgraph',
      title: '新建子图',
      params: {},
      inputs,
      outputs,
      graph: { nodes, edges, frames: g.frames.slice() },
    },
  })
  return id
}
export function unpack(g: Graph, n: Unit) {
  const sub = n.data.graph
  if (!sub || !sub.nodes.length) return []
  const dx = n.position.x - Math.min(...sub.nodes.map((u) => u.position.x))
  const dy = n.position.y - Math.min(...sub.nodes.map((u) => u.position.y))
  const rename = new Map(sub.nodes.map((u) => [u.id, uid()]))
  for (const u of sub.nodes) {
    u.position.x += dx
    u.position.y += dy
    u.id = rename.get(u.id)!
    g.nodes.push(u)
  }
  g.frames.push(...sub.frames.filter((f) => !g.frames.some((t) => t.id === f.id)))
  g.nodes = g.nodes.filter((u) => u !== n)
  for (const e of g.edges) {
    if (e.source === n.id) {
      const p = n.data.outputs![index(e.sourceHandle)].internal!
      e.source = rename.get(p[0])!
      e.sourceHandle = 'o' + p[1]
    }
    if (e.target === n.id) {
      const p = n.data.inputs![index(e.targetHandle)].internal!
      e.target = rename.get(p[0])!
      e.targetHandle = 'i' + p[1]
    }
  }
  g.edges.push(
    ...sub.edges.map((e) => ({
      ...e,
      id: uid(),
      source: rename.get(e.source)!,
      target: rename.get(e.target)!,
    })),
  )
  return [...rename.values()]
}
export function swap(g: Graph, ids: string[]) {
  const copy = g.edges.map((e) => ({ ...e }))
  if (ids.length === 1) {
    const inputs = copy.filter((e) => e.target === ids[0])
    if (inputs.length !== 2) return false
    const [a, b] = inputs
    ;[a.targetHandle, b.targetHandle] = [b.targetHandle, a.targetHandle]
  } else if (ids.length === 2) {
    for (const e of copy) if (ids.includes(e.source)) e.source = ids[1 - ids.indexOf(e.source)]
  } else return false
  if (!copy.every((e) => valid(g, e)) || JSON.stringify(copy) === JSON.stringify(g.edges)) return false
  g.edges = copy
  return true
}
export function walk(g: Graph, ids: string[], down = true) {
  const seen = new Set(ids)
  for (const id of seen)
    for (const e of g.edges) if ((down ? e.source : e.target) === id) seen.add(down ? e.target : e.source)
  return [...seen]
}
// Kahn layers, with a final lane for cycles.
export function layout(g: Graph, ids: string[], heightOf: (id: string) => number = () => 276) {
  let left = g.nodes.filter((n) => !ids.length || ids.includes(n.id))
  let x = Math.min(...left.map((n) => n.position.x))
  const y = Math.min(...left.map((n) => n.position.y))
  const lanes: Unit[][] = []
  while (left.length) {
    const pending = new Set(left.map((n) => n.id))
    const targets = new Set(g.edges.filter((e) => pending.has(e.source)).map((e) => e.target))
    let lane = left.filter((n) => !targets.has(n.id))
    if (!lane.length) lane = left
    lanes.push(lane.sort((a, b) => a.position.y - b.position.y))
    left = left.filter((n) => !lane.includes(n))
  }
  const heights = lanes.map((lane) => lane.reduce((h, n) => h + heightOf(n.id) + 84, 0))
  const tallest = Math.max(...heights)
  lanes.forEach((lane, i) => {
    let top = y + (tallest - heights[i]) / 2
    for (const n of lane) {
      n.position = { x, y: Math.round(top) }
      top += heightOf(n.id) + 84
    }
    x += 340
  })
  // A frame spans its shortest and tallest lanes. Keep neighbouring loose nodes outside that band.
  const placed = lanes.flat()
  for (const frame of g.frames) {
    const members = placed.filter((n) => n.data.frame === frame.id)
    if (!members.length) continue
    const firstX = Math.min(...members.map((n) => n.position.x))
    const lastX = Math.max(...members.map((n) => n.position.x))
    const top = Math.min(...members.map((n) => n.position.y))
    const bottom = Math.max(...members.map((n) => n.position.y + heightOf(n.id)))
    for (const lane of lanes) {
      if (lane[0].position.x < firstX || lane[0].position.x > lastX) continue
      let floor = bottom + 76,
        ceiling = top - 98
      const loose = lane.filter((n) => !n.data.frame)
      for (const n of loose.filter((n) => n.position.y >= top)) {
        n.position.y = Math.max(floor, n.position.y)
        floor = n.position.y + heightOf(n.id) + 76
      }
      for (const n of loose.filter((n) => n.position.y < top).reverse()) {
        n.position.y = Math.min(ceiling - heightOf(n.id), n.position.y)
        ceiling = n.position.y - 76
      }
    }
  }
}
