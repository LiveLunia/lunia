import { catalog, ports } from './catalog.ts'
import { valid } from './edits.ts'
import { colors, type Graph } from './graph.ts'

export const schema = 'lunia.studio/1'
export function parseGraphFile(text: string) {
  const file = JSON.parse(text)
  if (file.schema !== schema || typeof file.name !== 'string') throw Error('文件格式不匹配')
  function check(g: Graph, level: number) {
    if (level > 12 || !Array.isArray(g.nodes) || !Array.isArray(g.edges) || !Array.isArray(g.frames))
      throw Error('无效的图结构')
    const ids = new Set<string>(),
      sockets = new Set<string>()
    for (const n of g.nodes) {
      if (
        typeof n.id !== 'string' ||
        !/^[\w-]+$/.test(n.id) ||
        ids.has(n.id) ||
        !Number.isFinite(n.position.x) ||
        !Number.isFinite(n.position.y)
      )
        throw Error('节点标识或位置无效')
      ids.add(n.id)
      const d = n.data
      if (!Object.hasOwn(catalog, d.kind) || typeof d.title !== 'string' || !d.params) throw Error('未知节点')
      for (const side of ['inputs', 'outputs'] as const)
        for (const p of ports(d, side)) {
          if (!Object.hasOwn(colors, p.type) || typeof p.name !== 'string') throw Error('无效端口')
          if (d.graph && (!p.internal || !d.graph.nodes.some((child) => child.id === p.internal![0])))
            throw Error('无效子图映射')
        }
      if (d.graph) check(d.graph, level + 1)
    }
    for (const e of g.edges) {
      const key = e.target + ':' + e.targetHandle
      if (
        !/^[\w-]+$/.test(e.id) ||
        ids.has(e.id) ||
        sockets.has(key) ||
        !/^o\d+$/.test(e.sourceHandle) ||
        !/^i\d+$/.test(e.targetHandle) ||
        !valid(g, e)
      )
        throw Error('无效或不兼容的连接')
      ids.add(e.id)
      sockets.add(key)
    }
    for (const frame of g.frames)
      if (typeof frame.name !== 'string' || typeof frame.color !== 'string') throw Error('无效分组')
  }
  check(file.graph, 0)
  return file as { name: string; graph: Graph }
}
