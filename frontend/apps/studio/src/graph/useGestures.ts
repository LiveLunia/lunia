import { computed, ref, shallowRef, type Ref, type ComputedRef } from 'vue'
import type { Connection, OnConnectStartParams, NodeDragEvent } from '@vue-flow/core'
import { useWorkspaceLifecycle } from '../composables/useLifecycle'
import { chord, gestures, type Cmd } from '../commands/keyboard'
import { compatible, index, link, type Point, type Wire } from '../domain/graph'
import { ports } from '../domain/catalog'
import { unit } from '../mocks/graphs'
import { notify } from '../stores/studio'
import type { Menu } from './NodeMenu.vue'
import type { Editor, Pending } from './useDocument'

export type Placement = {
  node: ReturnType<typeof unit>
  slot: number
  pending?: Pending
  cursor: ComputedRef<Point>
  position: ComputedRef<Point>
}

export function useGestures(doc: Editor, area: Ref<HTMLElement | undefined>) {
  const { flow, selected, snapshot, select, action } = doc
  const { viewport, nodes, findNode } = flow
  const menu = ref<Menu>()
  const pending = ref<Pending>()
  const placement = shallowRef<Placement>()
  const pointer = shallowRef<Point>({ x: 0, y: 0 })
  const tool = ref<'cursor' | 'pan' | 'box' | 'cut' | 'relay'>('cursor')
  const pos = { x: innerWidth / 2, y: innerHeight / 2 }
  const bounds = () => area.value!.getBoundingClientRect()
  function world(p: Point): Point {
    const v = viewport.value,
      r = bounds()
    return { x: (p.x - r.left - v.x) / v.zoom, y: (p.y - r.top - v.y) / v.zoom }
  }
  function open(kind: Menu['kind'], point = { ...pos }, items?: Cmd[], hold?: string, connection?: Pending) {
    const v = viewport.value,
      r = bounds()
    const anchor = connection && {
      zoom: v.zoom,
      x: r.left + v.x + connection.anchor.x * v.zoom,
      y: r.top + v.y + connection.anchor.y * v.zoom,
    }
    menu.value = { kind, point, items, hold, anchor, pending: connection }
  }
  const plot = ref<{ start: Point; end: Point; kind: 'box' | 'cut' | 'relay' | 'lazy'; from?: string }>()
  const pan = shallowRef<{ x: number; y: number; view: typeof viewport.value; zoom: boolean }>()
  const grab = shallowRef<{ start: Point; snap: ReturnType<typeof snapshot>; axis?: 'x' | 'y' }>()
  const choice = ref<Wire[]>([])
  const rect = computed(() => {
    const box = plot.value
    if (!box) return
    const a = box.start,
      b = box.end,
      v = viewport.value
    return { x: a.x * v.zoom + v.x, y: a.y * v.zoom + v.y, x2: b.x * v.zoom + v.x, y2: b.y * v.zoom + v.y }
  })
  function point(e: MouseEvent) {
    return { x: e.clientX, y: e.clientY }
  }
  function nodeId(e: MouseEvent) {
    return (e.target as Element).closest<HTMLElement>('.vue-flow__node')?.dataset.id
  }
  function update(e: MouseEvent) {
    Object.assign(pos, point(e))
    if (placement.value) pointer.value = { ...pos }
  }
  let handled = false
  let lastCancelledAt = 0
  function click(e: MouseEvent) {
    if (handled) {
      e.stopPropagation()
      e.preventDefault()
    }
    handled = false
  }
  function start(e: MouseEvent) {
    doc.settle()
    handled = false
    update(e)
    const target = e.target as Element
    if (
      target.closest('input,textarea,select,button,.nodrag:not(.vue-flow__handle)') &&
      !grab.value &&
      !placement.value &&
      tool.value !== 'box'
    )
      return
    const id = nodeId(e),
      key = chord(e, ['左键', '中键', '右键'][e.button])
    const from = world(pos)
    const take = () => {
      handled = true
      e.stopPropagation()
      e.preventDefault()
      area.value?.focus({ preventScroll: true })
    }
    if (placement.value && (e.button === 2 || (e.button === 0 && key !== gestures.pan))) {
      take()
      if (e.button === 2) cancel()
      else {
        const draft = placement.value
        doc.place(draft.node, draft.position.value, draft.pending, draft.slot)
        placement.value = undefined
      }
      return
    }
    if (grab.value) {
      take()
      if (e.button === 2) cancel()
      else finishMove()
      return
    }
    if (e.button === 1 || key === gestures.pan || (tool.value === 'pan' && e.button === 0)) {
      take()
      pan.value = { ...pos, view: { ...viewport.value }, zoom: e.ctrlKey && e.button === 1 }
      return
    }
    if (key === gestures.preview && id) {
      take()
      select([id])
      action('preview')
      return
    }
    if (
      key === gestures.cut ||
      key === gestures.relay ||
      key === gestures.lazy ||
      (['cut', 'relay'].includes(tool.value) && e.button === 0)
    ) {
      take()
      const kind =
        key === gestures.lazy ? 'lazy' : key === gestures.relay || tool.value === 'relay' ? 'relay' : 'cut'
      plot.value = { kind, start: from, end: from, from: id }
      return
    }
    if (e.button === 2) {
      take()
      if (tool.value === 'box' || plot.value) {
        cancel()
        return
      }
      if (id && !selected.value.includes(id)) select([id])
      open(
        'context',
        { ...pos },
        id
          ? [
              'inspector',
              'preview',
              'rename',
              'duplicate',
              'fold',
              'mute',
              'group',
              'enter',
              'frame',
              'unframe',
              'single',
              'break',
              'remove',
            ]
          : ['pie', 'search', 'paste', 'all', 'fit', 'arrange', 'palette'],
      )
      return
    }
    if (e.button === 0 && (tool.value === 'box' || (!id && !target.closest('.vue-flow__edge')))) {
      take()
      if (tool.value === 'box' && plot.value) {
        plot.value.end = from
        finishBox(e)
        tool.value = 'cursor'
      } else plot.value = { kind: 'box', start: from, end: from }
    }
  }
  function move(e: MouseEvent) {
    if (!area.value) return
    update(e)
    const p = pan.value
    if (p) {
      const dy = pos.y - p.y
      if (p.zoom) void flow.zoomTo(p.view.zoom * Math.exp(-dy / 260))
      else void flow.setViewport({ ...p.view, x: p.view.x + pos.x - p.x, y: p.view.y + dy })
      return
    }
    if (plot.value) plot.value.end = world(pos)
    const m = grab.value
    if (m) {
      const target = world(pos)
      for (const n of m.snap.g.nodes)
        if (m.snap.ids.includes(n.id)) {
          const item = findNode(n.id)
          if (item)
            item.position = {
              x: n.position.x + (m.axis === 'y' ? 0 : target.x - m.start.x),
              y: n.position.y + (m.axis === 'x' ? 0 : target.y - m.start.y),
            }
        }
    }
  }
  const boxHits = computed<Set<string>>((previous) => {
    const hits = new Set<string>()
    if (plot.value?.kind !== 'box') return hits
    const { start: a, end: b } = plot.value
    const y = Math.min(a.y, b.y),
      bottom = Math.max(a.y, b.y)
    for (const n of nodes.value) {
      const { x, y: top } = n.position,
        w = n.dimensions.width,
        h = n.dimensions.height
      if (
        a.x > b.x
          ? x + w > b.x && x < a.x && top + h > y && top < bottom
          : x >= a.x && x + w <= b.x && top >= y && top + h <= bottom
      ) {
        hits.add(n.id)
      }
    }
    return previous && hits.size === previous.size && [...hits].every((id) => previous.has(id))
      ? previous
      : hits
  })
  function finishBox(e: MouseEvent) {
    const ids = new Set(e.shiftKey || e.ctrlKey ? selected.value : [])
    for (const id of boxHits.value) {
      if (e.ctrlKey) ids.delete(id)
      else ids.add(id)
    }
    select([...ids])
    plot.value = undefined
  }
  function end(e: MouseEvent) {
    if (pan.value) {
      pan.value = undefined
      doc.recordViewport()
      return
    }
    if (!plot.value || tool.value === 'box') return
    const { kind, start, end, from } = plot.value
    if (kind === 'box') {
      finishBox(e)
      return
    }
    plot.value = undefined
    const { g } = snapshot()
    if (kind === 'lazy') {
      const a = findNode(from ?? ''),
        b = findNode(nodeId(e) ?? '')
      if (!a || !b || a === b) return
      const pairs = ports(a.data, 'outputs').flatMap((out, i) =>
        ports(b.data, 'inputs').flatMap((inp, j) =>
          compatible(out.type, inp.type) ? [link(a.id, i, b.id, j)] : [],
        ),
      )
      if (!pairs.length) notify('两节点没有兼容端口')
      else if (pairs.length === 1) doc.connect(pairs[0])
      else choice.value = pairs
      return
    }
    const touched = intersections(start, end)
    if (!touched.size) return
    if (kind === 'cut') {
      const lines = flow.edges.value.filter((e) => touched.has(e.id))
      for (const l of lines) l.class = 'leaving'
      setTimeout(() => {
        const now = snapshot().g
        now.edges = now.edges.filter((e) => !touched.has(e.id))
        doc.commit(now)
      }, 120)
    } else {
      for (const edge of [...g.edges]) {
        const pt = touched.get(edge.id)
        if (!pt) continue
        const n = unit('Reroute', pt.x - 9, pt.y - 9)
        const type = ports(findNode(edge.source)!.data, 'outputs')[index(edge.sourceHandle)].type
        n.data.inputs = [{ name: '入', type }]
        n.data.outputs = [{ name: '出', type }]
        g.nodes.push(n)
        doc.split(g, edge, n.id)
      }
      doc.commit(g)
    }
  }
  // Sample only visible cable paths, in graph coordinates, on release.
  function intersections(a: Point, b: Point) {
    const hits = new Map<string, Point>()
    const sign = (p: Point) => (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)
    for (const path of area.value!.querySelectorAll<SVGPathElement>('.vue-flow__edge-path')) {
      const length = path.getTotalLength()
      let p = path.getPointAtLength(0)
      for (let i = 1; i <= 40; i++) {
        const q = path.getPointAtLength((length * i) / 40),
          s = sign(p),
          t = sign(q)
        if (s * t <= 0 && s !== t) {
          const f = s / (s - t),
            x = p.x + f * (q.x - p.x),
            y = p.y + f * (q.y - p.y)
          if ((x - a.x) * (x - b.x) + (y - a.y) * (y - b.y) <= 0) {
            hits.set(path.closest('g[data-id]')!.getAttribute('data-id')!, { x, y })
            break
          }
        }
        p = q
      }
    }
    return hits
  }
  function beginMove() {
    if (!selected.value.length) return
    grab.value = { start: world(pos), snap: snapshot() }
  }
  function finishMove() {
    if (grab.value) doc.checkpoint(grab.value.snap)
    grab.value = undefined
  }
  function cancel() {
    if (placement.value || plot.value || grab.value || choice.value.length) {
      lastCancelledAt = Date.now()
    }
    if (grab.value) doc.draw(grab.value.snap)
    plot.value = undefined
    pan.value = undefined
    grab.value = undefined
    menu.value = undefined
    choice.value = []
    tool.value = 'cursor'
    pending.value = undefined
    placement.value = undefined
  }
  function connectStart(p: OnConnectStartParams) {
    if (!p.nodeId || !p.handleId) return
    const from = p.handleType === 'source',
      slot = index(p.handleId)
    const node = findNode(p.nodeId)!
    const { name, type } = ports(node.data, from ? 'outputs' : 'inputs')[slot]
    const handle = node.handleBounds?.[from ? 'source' : 'target']?.find((h) => h.id === p.handleId)
    if (!handle) return
    // Vue Flow attaches a cable to the outer edge of the socket.
    const anchor = {
      x: node.position.x + handle.x + (from ? handle.width : 0),
      y: node.position.y + handle.y + handle.height / 2,
    }
    pending.value = { id: p.nodeId, from, slot, type, name, anchor, radius: handle.width / 2 }
  }
  function connect(c: Connection) {
    if (!pending.value) return
    pending.value = undefined
    doc.connect(c)
  }
  function connectEnd(e?: MouseEvent | TouchEvent) {
    const p = pending.value
    pending.value = undefined
    if (
      p &&
      e instanceof MouseEvent &&
      document.elementFromPoint(e.clientX, e.clientY)?.closest('.vue-flow__pane')
    )
      open('search', point(e), undefined, undefined, p)
  }
  function create(kind: string, slot: number) {
    const { pending } = menu.value!
    const node = unit(kind, 0, 0)
    const reroute = kind === 'Reroute'
    // Keep an ordinary node under its title. A compatible node follows
    // its chosen socket, including when pulled from a downstream input.
    const offset = pending
      ? { x: pending.from ? 0 : reroute ? 18 : 226, y: reroute ? 9 : 57.5 + 25 * slot }
      : { x: reroute ? 9 : 113, y: reroute ? 9 : 18.5 }
    const cursor = computed(() => world(pointer.value))
    const position = computed(() => ({ x: cursor.value.x - offset.x, y: cursor.value.y - offset.y }))
    pointer.value = { ...pos }
    placement.value = { node, pending, slot, cursor, position }
    menu.value = undefined
    tool.value = 'cursor'
    area.value?.focus({ preventScroll: true })
  }
  function dismissOutside(e: MouseEvent) {
    if (!placement.value) return
    const target = e.target as Element
    if (target.closest('.viewport') || (e.button === 0 && target.closest('.zoom, .minimap'))) return
    cancel()
  }
  let drag: ReturnType<typeof snapshot> | undefined
  const dragStart = () => {
    drag = snapshot()
  }
  function dragStop({ node, event }: NodeDragEvent) {
    if (!drag) return
    doc.checkpoint(drag)
    drag = undefined
    if (
      selected.value.length > 1 ||
      flow.edges.value.some((e) => e.source === node.id || e.target === node.id)
    )
      return
    // A node may cover unrelated wires. Splice only on a direct pointer
    // drop on one wire, never just because the node's body crossed it.
    if (!(event instanceof MouseEvent)) return
    const { x, y } = world(point(event))
    const r = 5 / viewport.value.zoom
    const hits = intersections({ x, y: y - r }, { x, y: y + r })
    for (const [id, p] of intersections({ x: x - r, y }, { x: x + r, y })) hits.set(id, p)
    if (hits.size !== 1) return
    const next = snapshot(),
      edge = next.g.edges.find((e) => hits.has(e.id))
    if (edge && doc.split(next.g, edge, node.id)) doc.draw(next, true)
  }
  useWorkspaceLifecycle(
    () => {
      window.addEventListener('mousedown', dismissOutside, true)
      window.addEventListener('mousemove', move)
      window.addEventListener('mouseup', end)
    },
    () => {
      cancel()
      window.removeEventListener('mousedown', dismissOutside, true)
      window.removeEventListener('mousemove', move)
      window.removeEventListener('mouseup', end)
    },
  )
  return {
    menu,
    open,
    start,
    click,
    rect,
    boxHits,
    plot,
    tool,
    pan,
    grab,
    beginMove,
    finishMove,
    cancel,
    justCancelled: () => Date.now() - lastCancelledAt < 250,
    pending,
    connectStart,
    connectEnd,
    connect,
    create,
    placement,
    choice,
    dragStart,
    dragStop,
  }
}
