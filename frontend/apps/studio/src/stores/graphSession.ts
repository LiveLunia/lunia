import { computed, ref } from 'vue'
import type { Graph } from '../domain/graph.ts'
import { restore, stash } from './studio.ts'

export interface ViewportState {
  x: number
  y: number
  zoom: number
}

export interface SessionSnapshot {
  g: Graph
  ids: string[]
}

export interface SessionLevel {
  id: string
  name: string
  view: ViewportState
  snap: SessionSnapshot
}

export interface ActiveGraphSession {
  snap: SessionSnapshot
  parents: SessionLevel[]
  undo: SessionSnapshot[]
  redo: SessionSnapshot[]
  viewport: ViewportState
}

/**
 * Pure TypeScript session store (zero graph-renderer runtime imports) preserving unsaved graphs,
 * undo/redo history, subgraph stack, selection, and per-graph viewports across route switches.
 */
export const sessionDocs = new Map<number, Graph>()
export const dirtyGraphs = ref(new Set<number>())
export const activeGraphSessions = new Map<number, ActiveGraphSession>()

const savedViewports: Record<string, ViewportState> = (() => {
  try {
    return restore<Record<string, ViewportState>>('studio.viewports', {})
  } catch {
    return {}
  }
})()

export const hasDirtyGraphs = computed(() => dirtyGraphs.value.size > 0)

export function getSavedViewport(id: number): ViewportState | undefined {
  const v = savedViewports[String(id)]
  if (!v || !Number.isFinite(v.x) || !Number.isFinite(v.y) || !Number.isFinite(v.zoom)) return undefined
  return { x: v.x, y: v.y, zoom: v.zoom }
}

export function saveViewport(id: number, view: ViewportState) {
  if (!Number.isFinite(view.x) || !Number.isFinite(view.y) || !Number.isFinite(view.zoom)) return
  savedViewports[String(id)] = { x: view.x, y: view.y, zoom: view.zoom }
  stash('studio.viewports', savedViewports)
}

export function clearSavedViewport(id: number) {
  delete savedViewports[String(id)]
  stash('studio.viewports', savedViewports)
}

export function markGraphDirty(id: number) {
  const next = new Set(dirtyGraphs.value)
  next.add(id)
  dirtyGraphs.value = next
}

export function clearGraphDirty(id: number) {
  if (!dirtyGraphs.value.has(id)) return
  const next = new Set(dirtyGraphs.value)
  next.delete(id)
  dirtyGraphs.value = next
}

export interface ActiveGraphBridge {
  getGraphId: () => number
  isDirty: () => boolean
  save: () => Promise<boolean> | boolean
  discard: () => void
}

let activeBridge: ActiveGraphBridge | null = null

export function registerActiveGraphBridge(bridge: ActiveGraphBridge) {
  activeBridge = bridge
}

export function unregisterActiveGraphBridge(bridge?: ActiveGraphBridge) {
  if (!bridge || activeBridge === bridge) {
    activeBridge = null
  }
}

export function isActiveGraphDirty(): boolean {
  if (activeBridge) return activeBridge.isDirty()
  return false
}

export async function saveActiveGraph(): Promise<boolean> {
  if (!activeBridge) return true
  try {
    return Boolean(await activeBridge.save())
  } catch {
    return false
  }
}

export function discardActiveGraph(): void {
  activeBridge?.discard()
}
