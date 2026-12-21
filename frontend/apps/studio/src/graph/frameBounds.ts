import type { Frame } from '../domain/graph'

export interface MeasuredNodeLike {
  position: { x: number; y: number }
  dimensions: { width: number; height: number }
  data: { frame?: string }
}

export interface FrameRect extends Frame {
  x: number
  y: number
  width: number
  height: number
}

export function computeFrameRects(frames: Frame[], nodes: MeasuredNodeLike[]): FrameRect[] {
  return frames.flatMap((f) => {
    const list = nodes.filter((n) => n.data.frame === f.id)
    if (!list.length) return []
    const x = Math.min(...list.map((n) => n.position.x)) - 28
    const y = Math.min(...list.map((n) => n.position.y)) - 60
    const width = Math.max(...list.map((n) => n.position.x + n.dimensions.width)) - x + 28
    const height = Math.max(...list.map((n) => n.position.y + n.dimensions.height)) - y + 28
    return [{ ...f, x, y, width, height }]
  })
}
