import { reactive, watch } from 'vue'
import { restore, stash } from './studio.ts'

export interface NodeDisplayState {
  pinnedOverrides: Record<string, string[]>
  customWidths: Record<string, number>
}

export const NODE_MIN_WIDTH = 216
export const NODE_AUTO_MAX_WIDTH = 304
export const NODE_MANUAL_MAX_WIDTH = 420

function nodeKey(graphId: number, nodeId: string): string {
  return `${graphId}:${nodeId}`
}

function loadState(): NodeDisplayState {
  try {
    const raw = restore<Partial<NodeDisplayState>>('studio.nodeDisplay', {})
    return {
      pinnedOverrides: raw.pinnedOverrides && typeof raw.pinnedOverrides === 'object' ? { ...raw.pinnedOverrides } : {},
      customWidths: raw.customWidths && typeof raw.customWidths === 'object' ? { ...raw.customWidths } : {},
    }
  } catch {
    return { pinnedOverrides: {}, customWidths: {} }
  }
}

/**
 * UI presentation preferences for P3 parameter pinning and manual node resizing.
 * Strictly decoupled from business node.data.params so display tweaks never mutate workflow logic.
 */
export const nodeDisplay = reactive<NodeDisplayState>(loadState())

watch(
  () => ({
    pinnedOverrides: { ...nodeDisplay.pinnedOverrides },
    customWidths: { ...nodeDisplay.customWidths },
  }),
  (next) => {
    stash('studio.nodeDisplay', next)
  },
  { deep: true },
)

export function clampNodeWidth(width: number): number {
  if (!Number.isFinite(width)) return NODE_MIN_WIDTH
  return Math.round(Math.min(NODE_MANUAL_MAX_WIDTH, Math.max(NODE_MIN_WIDTH, width)))
}

export function getNodePinnedParams(
  graphId: number,
  nodeId: string,
  allKeys: string[],
  defaultPinned: string[],
): string[] {
  const key = nodeKey(graphId, nodeId)
  const override = nodeDisplay.pinnedOverrides[key]
  if (override) {
    const allowed = new Set(allKeys)
    return override.filter((k) => allowed.has(k))
  }
  const allowed = new Set(allKeys)
  return defaultPinned.filter((k) => allowed.has(k))
}

export function isParamPinned(
  graphId: number,
  nodeId: string,
  paramKey: string,
  allKeys: string[],
  defaultPinned: string[],
): boolean {
  return getNodePinnedParams(graphId, nodeId, allKeys, defaultPinned).includes(paramKey)
}

export function toggleParamPin(
  graphId: number,
  nodeId: string,
  paramKey: string,
  allKeys: string[],
  defaultPinned: string[],
): boolean {
  const key = nodeKey(graphId, nodeId)
  const current = new Set(getNodePinnedParams(graphId, nodeId, allKeys, defaultPinned))
  let nowPinned: boolean
  if (current.has(paramKey)) {
    current.delete(paramKey)
    nowPinned = false
  } else {
    current.add(paramKey)
    nowPinned = true
  }
  // Preserve catalog parameter ordering when storing override
  const ordered = allKeys.filter((k) => current.has(k))
  const defaultsOrdered = allKeys.filter((k) => defaultPinned.includes(k))
  if (ordered.length === defaultsOrdered.length && ordered.every((k, i) => k === defaultsOrdered[i])) {
    delete nodeDisplay.pinnedOverrides[key]
  } else {
    nodeDisplay.pinnedOverrides[key] = ordered
  }
  return nowPinned
}

export function unpinParam(
  graphId: number,
  nodeId: string,
  paramKey: string,
  allKeys: string[],
  defaultPinned: string[],
) {
  if (isParamPinned(graphId, nodeId, paramKey, allKeys, defaultPinned)) {
    toggleParamPin(graphId, nodeId, paramKey, allKeys, defaultPinned)
  }
}

export function getNodeCustomWidth(graphId: number, nodeId: string): number | undefined {
  const w = nodeDisplay.customWidths[nodeKey(graphId, nodeId)]
  return typeof w === 'number' && Number.isFinite(w) ? clampNodeWidth(w) : undefined
}

export function setNodeCustomWidth(graphId: number, nodeId: string, width: number) {
  nodeDisplay.customWidths[nodeKey(graphId, nodeId)] = clampNodeWidth(width)
}

export function clearNodeCustomWidth(graphId: number, nodeId: string) {
  delete nodeDisplay.customWidths[nodeKey(graphId, nodeId)]
}

export function hasCustomNodeDisplay(graphId: number, nodeId: string): boolean {
  const key = nodeKey(graphId, nodeId)
  return key in nodeDisplay.pinnedOverrides || key in nodeDisplay.customWidths
}

export function resetNodeDisplay(graphId: number, nodeId: string) {
  const key = nodeKey(graphId, nodeId)
  delete nodeDisplay.pinnedOverrides[key]
  delete nodeDisplay.customWidths[key]
}
