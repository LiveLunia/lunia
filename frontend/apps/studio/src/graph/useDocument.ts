import { computed, nextTick, ref, shallowRef } from 'vue'
import { getTransformForBounds, useVueFlow, type Connection } from '@vue-flow/core'
import { examples } from '../mocks/graphs'
import { ports } from '../domain/catalog'
import {
  compatible,
  colors,
  index,
  link,
  uid,
  type Block,
  type Graph,
  type Point,
  type Unit,
  type Wire,
} from '../domain/graph'
import { groupNodes, layout, port, swap, unpack, valid, walk, wire } from '../domain/edits'
import { clone, graphId, notify, restore, stash, studioEmbedded } from '../stores/studio'
import { studioLayout } from '../stores/layout'
import {
  activeGraphSessions,
  clearGraphDirty,
  dirtyGraphs,
  getSavedViewport,
  markGraphDirty,
  saveViewport,
  sessionDocs,
  type SessionLevel,
  type SessionSnapshot,
  type ViewportState,
} from '../stores/graphSession'
import type { Cmd } from '../commands/keyboard'

export type Pending = {
  id: string
  from: boolean
  type: keyof typeof colors
  slot: number
  name: string
  anchor: Point
  radius: number
}
type Snapshot = SessionSnapshot
type Level = SessionLevel
export function useDocument() {
  const flow = useVueFlow('editor')
  const { nodes, edges, setNodes, setEdges, fitView, findNode, viewport } = flow
  const docs = sessionDocs
  const dirty = dirtyGraphs
  const parents = shallowRef<Level[]>([])
  const frames = ref<Graph['frames']>([])
  const undo = shallowRef<Snapshot[]>([]),
    redo = shallowRef<Snapshot[]>([])
  let activeGraphId = graphId.value
  let pendingViewport: ViewportState | undefined
  let ready = false
  let skipPersistOnExit = false
  const selected = computed(() => nodes.value.filter((n) => n.selected).map((n) => n.id))
  const used = computed(() => {
    const map: Record<string, Set<string>> = {}
    for (const e of edges.value) {
      ;(map[e.source] ??= new Set()).add(e.sourceHandle!)
      ;(map[e.target] ??= new Set()).add(e.targetHandle!)
    }
    return map
  })
  function select(ids: string[]) {
    const set = new Set(ids)
    for (const n of nodes.value) n.selected = set.has(n.id)
    for (const e of edges.value) e.selected = false
  }
  function snapshot(): Snapshot {
    settle()
    return {
      ids: [...selected.value],
      g: clone({
        frames: frames.value,
        nodes: nodes.value.map(({ id, data, position }) => ({ id, data, position })),
        edges: edges.value.map(({ id, source, target, sourceHandle, targetHandle }) => ({
          id,
          source,
          target,
          sourceHandle: sourceHandle!,
          targetHandle: targetHandle!,
        })),
      }),
    }
  }
  function checkpoint(snap = snapshot()) {
    skipPersistOnExit = false
    markGraphDirty(graphId.value)
    undo.value = [...undo.value.slice(-39), snap]
    redo.value = []
  }
  function draw({ g, ids }: Snapshot, animate = false) {
    const old = new Set(edges.value.map((e) => e.id))
    frames.value = g.frames
    setNodes(g.nodes.map((n) => ({ ...n, type: 'studio', selected: ids.includes(n.id) })))
    setEdges(
      g.edges.map((e) => ({
        ...e,
        type: 'cable',
        selected: false,
        class: animate && !old.has(e.id) ? 'new' : '',
        style: { stroke: colors[port(g, e.source, e.sourceHandle)?.type ?? 'any'] },
      })),
    )
  }
  function commit(g: Graph, ids = selected.value) {
    g.frames = g.frames.filter((f) => g.nodes.some((n) => n.data.frame === f.id))
    checkpoint()
    draw({ g, ids }, true)
  }
  function replace(g: Graph, savedView?: ViewportState) {
    draw({ g, ids: [] })
    undo.value = []
    redo.value = []
    nextTick(() =>
      requestAnimationFrame(() =>
        requestAnimationFrame(() => {
          if (savedView) {
            void flow.setViewport(savedView, { duration: 0 })
          } else {
            void fit(false, false)
          }
        }),
      ),
    )
  }
  function persistSession(targetId = activeGraphId): Graph | undefined {
    if (!ready) return undefined
    const view: ViewportState = {
      x: viewport.value.x,
      y: viewport.value.y,
      zoom: viewport.value.zoom,
    }
    if (parents.value.length === 0) {
      saveViewport(targetId, view)
    }
    if (skipPersistOnExit) {
      return undefined
    }
    const currentSnap = snapshot()
    const rootGraph = root(currentSnap.g)
    docs.set(targetId, rootGraph)
    activeGraphSessions.set(targetId, {
      snap: currentSnap,
      parents: clone(parents.value),
      undo: [...undo.value],
      redo: [...redo.value],
      viewport: view,
    })
    return rootGraph
  }
  function hydrate(id: number, applyViewNow = false) {
    activeGraphId = id
    skipPersistOnExit = false
    const session = activeGraphSessions.get(id)
    if (session) {
      parents.value = clone(session.parents)
      undo.value = [...session.undo]
      redo.value = [...session.redo]
      draw(clone(session.snap))
      pendingViewport = { ...session.viewport }
    } else {
      parents.value = []
      undo.value = []
      redo.value = []
      const g =
        docs.get(id) ??
        restore<Graph>('graph.' + id, examples[id]?.() ?? { nodes: [], edges: [], frames: [] })
      draw({ g: clone(g), ids: [] })
      pendingViewport = getSavedViewport(id)
    }
    if (applyViewNow) {
      const targetView = pendingViewport
      pendingViewport = undefined
      nextTick(() =>
        requestAnimationFrame(() =>
          requestAnimationFrame(() => {
            if (targetView) {
              void flow.setViewport(targetView, { duration: 0 })
            } else {
              void fit(false, false)
            }
            ready = true
          }),
        ),
      )
    }
  }
  async function applyInitialView(): Promise<boolean> {
    const targetView = pendingViewport
    pendingViewport = undefined
    if (targetView) {
      await flow.setViewport(targetView, { duration: 0 })
      ready = true
      return true
    }
    await fit(false, false)
    ready = true
    return false
  }
  function recordViewport() {
    if (!ready || parents.value.length > 0) return
    saveViewport(activeGraphId, {
      x: viewport.value.x,
      y: viewport.value.y,
      zoom: viewport.value.zoom,
    })
  }
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
  const motion = (ms: number) => (reduced.matches ? 0 : ms)
  const padding = { x: '95px', y: '94px' } as const
  function fitPadding() {
    if (studioEmbedded.value && !studioLayout.leftTucked) {
      return { x: '250px', y: '96px' } as const
    }
    return padding
  }
  function fit(focus = false, ease = true) {
    if (!nodes.value.length) return flow.setViewport({ x: 0, y: 0, zoom: 1 })
    const ids = focus ? selected.value : []
    return fitView({
      padding: ids.length ? '100px' : fitPadding(),
      nodes: ids.length ? ids : undefined,
      maxZoom: ids.length ? 1.55 : 1.28,
      minZoom: 0.08,
      duration: ease ? motion(235) : 0,
    })
  }
  // Keep Vue Flow's geometry authoritative while nodes, frames and wires move.
  // A new gesture finishes the previous edit before taking a history snapshot.
  let settle = () => {}
  function arrange(g: Graph, ids: string[]) {
    const snap = snapshot()
    const sizes = new Map(nodes.value.map((n) => [n.id, n.dimensions]))
    layout(g, ids, (id) => sizes.get(id)?.height || 260)
    checkpoint(snap)
    const moves = g.nodes.flatMap(({ id, position: to }) => {
      const node = findNode(id)!
      const from = { ...node.position }
      return from.x === to.x && from.y === to.y ? [] : [{ node, from, to }]
    })
    const x = Math.min(...g.nodes.map((n) => n.position.x))
    const y = Math.min(...g.nodes.map((n) => n.position.y))
    const width = Math.max(...g.nodes.map((n) => n.position.x + (sizes.get(n.id)?.width || 226))) - x
    const height = Math.max(...g.nodes.map((n) => n.position.y + (sizes.get(n.id)?.height || 260))) - y
    const start = { ...viewport.value }
    const end = ids.length
      ? start
      : getTransformForBounds(
          { x, y, width, height },
          flow.dimensions.value.width,
          flow.dimensions.value.height,
          0.08,
          1.28,
          padding,
        )
    let frame = 0
    const time = performance.now(),
      duration = motion(295)
    const paint = (k: number) => {
      const mix = (a: number, b: number) => a + (b - a) * k
      for (const { node, from, to } of moves) {
        node.position = { x: mix(from.x, to.x), y: mix(from.y, to.y) }
      }
      if (!ids.length)
        void flow.setViewport({
          x: mix(start.x, end.x),
          y: mix(start.y, end.y),
          zoom: mix(start.zoom, end.zoom),
        })
    }
    settle = () => {
      cancelAnimationFrame(frame)
      settle = () => {}
      paint(1)
    }
    const step = (now: number) => {
      const t = Math.max(0, (now - time) / duration)
      if (t >= 1) return settle()
      paint(t * t * (3 - 2 * t))
      frame = requestAnimationFrame(step)
    }
    if (!duration || moves.length > 80) settle()
    else frame = requestAnimationFrame(step)
  }
  function root(baseGraph?: Graph) {
    let g = baseGraph ? clone(baseGraph) : snapshot().g
    for (const p of [...parents.value].reverse()) {
      const parent = clone(p.snap.g)
      updateSub(parent, p.id, g)
      g = parent
    }
    return g
  }
  function updateSub(parent: Graph, id: string, child: Graph) {
    const data = parent.nodes.find((n) => n.id === id)!.data
    data.graph = child
    for (const side of ['inputs', 'outputs'] as const) {
      const out = side === 'outputs'
      const list = ports(data, side)
      const kept = list.filter(
        (p) => p.internal && port(child, p.internal[0], (out ? 'o' : 'i') + p.internal[1]),
      )
      parent.edges = parent.edges.filter((e) => {
        if ((out ? e.source : e.target) !== id) return true
        const next = kept.indexOf(list[index(out ? e.sourceHandle : e.targetHandle)])
        if (next < 0) return false
        if (out) e.sourceHandle = 'o' + next
        else e.targetHandle = 'i' + next
        return true
      })
      data[side] = kept
    }
  }
  function switchGraph(id: number) {
    if (id === activeGraphId) return
    persistSession(activeGraphId)
    graphId.value = id
    hydrate(id, true)
  }
  function save(): boolean {
    const g = root()
    if (stash('graph.' + graphId.value, g)) {
      skipPersistOnExit = false
      docs.set(graphId.value, clone(g))
      clearGraphDirty(graphId.value)
      persistSession(graphId.value)
      notify('已保存在本机 · 运行版本未变更')
      return true
    }
    return false
  }
  function discard(): Graph {
    const id = activeGraphId
    skipPersistOnExit = true
    docs.delete(id)
    activeGraphSessions.delete(id)
    clearGraphDirty(id)
    return restore<Graph>('graph.' + id, examples[id]?.() ?? { nodes: [], edges: [], frames: [] })
  }
  function enter(id = selected.value[0], back = false) {
    const node = findNode(id)
    if (!back && node?.data.graph) {
      parents.value = [
        ...parents.value,
        { id, name: node.data.title, view: { ...viewport.value }, snap: snapshot() },
      ]
      replace(clone(node.data.graph))
    } else if (parents.value.length) {
      const level = parents.value.at(-1)!
      parents.value = parents.value.slice(0, -1)
      const before = clone(level.snap)
      updateSub(level.snap.g, level.id, snapshot().g)
      draw(level.snap)
      undo.value = JSON.stringify(before.g) === JSON.stringify(level.snap.g) ? [] : [before]
      redo.value = []
      nextTick(() => flow.setViewport(level.view))
    } else notify('选中一个子图后再进入')
  }
  function place(node: Unit, position: Point, pending?: Pending, slot = 0) {
    const { g } = snapshot()
    g.nodes.push({ ...node, position })
    if (pending) {
      const edge = pending.from
        ? link(pending.id, pending.slot, node.id, slot)
        : link(node.id, slot, pending.id, pending.slot)
      if (!wire(g, edge)) return notify('连接端口已变更，未创建节点')
    }
    commit(g, [node.id])
  }
  function connect(c: Connection) {
    const { g } = snapshot()
    if (
      c.sourceHandle &&
      c.targetHandle &&
      wire(g, { ...c, sourceHandle: c.sourceHandle, targetHandle: c.targetHandle, id: uid() })
    )
      commit(g)
  }
  function validConnection(c: Connection) {
    const from = findNode(c.source),
      to = findNode(c.target)
    if (!from || !to || from === to || !c.sourceHandle || !c.targetHandle) return false
    const a = ports(from.data, 'outputs')[index(c.sourceHandle)],
      b = ports(to.data, 'inputs')[index(c.targetHandle)]
    return !!a && !!b && compatible(a.type, b.type)
  }
  let editing = '',
    last = 0
  function edit(id: string, key: string, value: Block['params'][string]) {
    const data = findNode(id)!.data as Block
    if (data.kind === 'Input' && key === '类型') {
      const type = ({ Text: 'text', Number: 'number', Event: 'event', JSON: 'any' } as const)[
        value as 'Text' | 'Number' | 'Event' | 'JSON'
      ]
      const { g } = snapshot()
      const next = g.nodes.find((n) => n.id === id)!
      next.data.outputs = [{ name: '值', type }]
      next.data.params[key] = value
      const validEdges = g.edges.filter((e) => valid(g, e))
      if (validEdges.length < g.edges.length) {
        notify('先断开不兼容的连线，再更改字段类型')
        draw(snapshot())
        return
      }
      commit(g)
      return
    }
    if (
      key + id !== editing ||
      Date.now() - last > 450 ||
      !dirty.value.has(graphId.value) ||
      redo.value.length
    )
      checkpoint()
    editing = key + id
    last = Date.now()
    data.params[key] = value
    if (data.kind === 'Sticker' && data.graph) {
      const q = data.graph.nodes.find((n) => n.data.kind === 'Query')
      const search = data.graph.nodes.find((n) => n.data.kind === 'Search')
      if (key === '集合' && q) q.data.params['集合'] = value
      if (key === '阈值' && search) search.data.params['相似度'] = value
    }
  }
  let clipboard: Graph | undefined
  const renaming = ref('')
  function rename(title: string) {
    const node = findNode(renaming.value)
    if (node && node.data.title !== title) {
      checkpoint()
      node.data.title = title
    }
    renaming.value = ''
  }
  function renameNode(id: string, title: string) {
    const node = findNode(id)
    const next = title.trim()
    if (!node || !next || node.data.title === next) return
    checkpoint()
    node.data.title = next
  }
  function updateFrame(id: string, patch: Partial<Graph['frames'][number]>) {
    const idx = frames.value.findIndex((f) => f.id === id)
    if (idx < 0) return
    checkpoint()
    frames.value = frames.value.map((f) => (f.id === id ? { ...f, ...patch } : f))
  }
  function removeFrame(id: string) {
    const { g, ids } = snapshot()
    if (!g.frames.some((f) => f.id === id)) return
    for (const n of g.nodes) if (n.data.frame === id) delete n.data.frame
    g.frames = g.frames.filter((f) => f.id !== id)
    commit(g, ids)
  }
  function removeEdgeById(edgeId: string) {
    const { g, ids } = snapshot()
    if (!g.edges.some((e) => e.id === edgeId)) return
    g.edges = g.edges.filter((e) => e.id !== edgeId)
    commit(g, ids)
  }
  function action(cmd: Cmd) {
    const { g, ids } = snapshot()
    const chosen = g.nodes.filter((n) => ids.includes(n.id))
    const chosenEdges = edges.value.filter((e) => e.selected).map((e) => e.id)
    const copy = () => {
      clipboard = {
        frames: [],
        nodes: chosen.map((n) => ({ ...n, data: { ...n.data, frame: undefined } })),
        edges: g.edges.filter((e) => ids.includes(e.source) && ids.includes(e.target)),
      }
    }
    switch (cmd) {
      case 'undo':
      case 'redo': {
        const [from, to] = cmd === 'undo' ? [undo, redo] : [redo, undo]
        const snap = from.value.at(-1)
        if (snap) {
          to.value = [...to.value, snapshot()]
          from.value = from.value.slice(0, -1)
          draw(snap)
          markGraphDirty(graphId.value)
        }
        return
      }
      case 'all':
        return select(g.nodes.map((n) => n.id))
      case 'none':
        return select([])
      case 'up':
      case 'down':
        return select(walk(g, ids, cmd === 'down'))
      case 'enter':
        return enter()
      case 'save':
        save()
        return
      case 'fit':
      case 'focus':
        void fit(cmd === 'focus')
        return
      case 'zoomIn':
        void flow.zoomIn({ duration: motion(135) })
        return
      case 'zoomOut':
        void flow.zoomOut({ duration: motion(135) })
        return
      case 'actual':
        void flow.zoomTo(1, { duration: motion(170) })
        return
      case 'arrange':
        if (g.nodes.length) arrange(g, ids.length > 1 ? ids : [])
        return
      case 'remove':
      case 'cut': {
        if (!ids.length && !chosenEdges.length) return
        if (cmd === 'cut') {
          for (const id of ids) {
            const incoming = g.edges.filter((e) => e.target === id)
            if (incoming.length !== 1) continue
            for (const e of g.edges.filter((e) => e.source === id)) {
              const w = link(
                incoming[0].source,
                index(incoming[0].sourceHandle),
                e.target,
                index(e.targetHandle),
              )
              if (valid(g, w)) wire(g, w)
            }
          }
        }
        g.nodes = g.nodes.filter((n) => !ids.includes(n.id))
        g.edges = g.edges.filter(
          (e) => !ids.includes(e.source) && !ids.includes(e.target) && !chosenEdges.includes(e.id),
        )
        commit(g, [])
        return
      }
      case 'duplicate':
      case 'paste': {
        if (cmd === 'duplicate') copy()
        if (!clipboard?.nodes.length) return
        const fragment = clone(clipboard)
        const remap = new Map(fragment.nodes.map((n) => [n.id, uid()]))
        for (const n of fragment.nodes) {
          n.id = remap.get(n.id)!
          n.position.x += 42
          n.position.y += 48
          g.nodes.push(n)
        }
        for (const e of fragment.edges)
          g.edges.push({ ...e, id: uid(), source: remap.get(e.source)!, target: remap.get(e.target)! })
        commit(g, [...remap.values()])
        return
      }
    }
    if (!chosen.length) {
      notify('请先选择节点')
      return
    }
    switch (cmd) {
      case 'copy':
        copy()
        notify('已复制 ' + ids.length + ' 个节点')
        return
      case 'rename':
        renaming.value = ids[0]
        return
      case 'group': {
        const id = groupNodes(g, ids)
        if (id) commit(g, [id])
        return
      }
      case 'unpack': {
        const result = unpack(g, chosen[0])
        if (result.length) commit(g, result)
        return
      }
      case 'unframe':
        for (const n of chosen) delete n.data.frame
        break
      case 'frame': {
        const id = uid()
        for (const n of chosen) n.data.frame = id
        g.frames.push({ id, name: '节点分组 ' + (g.frames.length + 1), color: 'slate' })
        break
      }
      case 'swap':
        if (!swap(g, ids)) {
          notify('请选择有兼容输出的两个节点，或有两个兼容输入的一个节点')
          return
        }
        break
      case 'alignX':
      case 'alignY':
      case 'spread': {
        const axis = cmd === 'alignY' ? 'y' : 'x'
        const min = Math.min(...chosen.map((n) => n.position[axis]))
        const max = Math.max(...chosen.map((n) => n.position[axis]))
        chosen
          .sort((a, b) => a.position.x - b.position.x)
          .forEach(
            (n, i) =>
              (n.position[axis] =
                min + (cmd === 'spread' ? (i * (max - min)) / Math.max(1, ids.length - 1) : 0)),
          )
        break
      }
      case 'mute':
      case 'fold':
      case 'unused':
      case 'preview':
      case 'break': {
        const prop = (
          { mute: 'muted', fold: 'folded', unused: 'hideUnused', preview: 'preview', break: 'break' } as const
        )[cmd]
        const value = !chosen[0].data[prop]
        for (const n of chosen) n.data[prop] = value
        break
      }
      default:
        return
    }
    commit(g)
  }
  function split(g: Graph, e: Wire, id: string) {
    const n = g.nodes.find((u) => u.id === id)!
    const a = ports(n.data, 'inputs').findIndex((_, i) =>
      valid(g, link(e.source, index(e.sourceHandle), id, i)),
    )
    const b = ports(n.data, 'outputs').findIndex((_, i) =>
      valid(g, link(id, i, e.target, index(e.targetHandle))),
    )
    if (a < 0 || b < 0) return false
    wire(g, link(e.source, index(e.sourceHandle), id, a))
    wire(g, link(id, b, e.target, index(e.targetHandle)))
    return true
  }
  hydrate(graphId.value, false)
  return {
    flow,
    settle: () => settle(),
    selected,
    used,
    renaming,
    frames,
    parents,
    undo,
    redo,
    dirty,
    select,
    snapshot,
    checkpoint,
    draw,
    commit,
    root,
    save,
    discard,
    fit,
    switchGraph,
    enter,
    place,
    connect,
    validConnection,
    edit,
    rename,
    renameNode,
    updateFrame,
    removeFrame,
    removeEdgeById,
    action,
    split,
    persistSession,
    applyInitialView,
    recordViewport,
  }
}
export type Editor = ReturnType<typeof useDocument>
