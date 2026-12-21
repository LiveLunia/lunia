import type { Graph, Unit } from './graph.ts'
import type { Depth, Variant } from './lab.ts'

export interface SyncFieldDiff {
  nodeId: string
  nodeTitle: string
  nodeKind: string
  key: string
  before: string | number | boolean
  after: string | number | boolean
}

export interface NodeSyncSelection {
  llmNodeId?: string
  promptNodeId?: string
}

const MODEL_NODE_KINDS = new Set(['LLM', 'Decision', 'ToolLLM'])

export function findSyncableNodes(graph: Graph | undefined): {
  modelNodes: Unit[]
  promptNodes: Unit[]
} {
  if (!graph) return { modelNodes: [], promptNodes: [] }
  return {
    modelNodes: graph.nodes.filter((n) => MODEL_NODE_KINDS.has(n.data.kind)),
    promptNodes: graph.nodes.filter((n) => n.data.kind === 'Prompt'),
  }
}

export function pickDefaultSyncNodes(graph: Graph | undefined, preferredNodeId?: string | null): NodeSyncSelection {
  const { modelNodes, promptNodes } = findSyncableNodes(graph)
  const preferredModel = preferredNodeId ? modelNodes.find((n) => n.id === preferredNodeId) : undefined
  const preferredPrompt = preferredNodeId ? promptNodes.find((n) => n.id === preferredNodeId) : undefined
  return {
    llmNodeId: (preferredModel ?? modelNodes[0])?.id,
    promptNodeId: (preferredPrompt ?? promptNodes[0])?.id,
  }
}

/** Reads selected model/prompt node parameters into a target Lab variant (mutates target variant cleanly). */
export function importNodesToVariant(
  graph: Graph,
  selection: NodeSyncSelection,
  target: Variant,
): { importedModel?: string; importedPrompt?: string } {
  const modelNode = selection.llmNodeId ? graph.nodes.find((n) => n.id === selection.llmNodeId) : undefined
  const promptNode = selection.promptNodeId ? graph.nodes.find((n) => n.id === selection.promptNodeId) : undefined
  let importedModel: string | undefined
  let importedPrompt: string | undefined

  if (modelNode) {
    importedModel = modelNode.data.title
    if (modelNode.data.params['模型'] !== undefined) {
      target.model = String(modelNode.data.params['模型'])
    }
    if (modelNode.data.params['温度'] !== undefined) {
      target.temperature = Number(modelNode.data.params['温度'])
    }
    if (modelNode.data.params['Top P'] !== undefined) {
      target.topP = Number(modelNode.data.params['Top P'])
    }
    if (modelNode.data.params['最大输出'] !== undefined) {
      target.max = Number(modelNode.data.params['最大输出'])
    }
  }

  if (promptNode) {
    importedPrompt = promptNode.data.title
    const style = target.parts.find((p) => p.id === 's')
    if (style) {
      if (promptNode.data.params['深度']) {
        style.depth = promptNode.data.params['深度'] as Depth
      }
      const extraSnippet = String(promptNode.data.params['补充片段'] ?? '').trim()
      if (extraSnippet) {
        style.body = extraSnippet
      } else if (promptNode.data.params['模板']) {
        style.body =
          String(promptNode.data.params['模板']) +
          '。' +
          style.body.replace(/^(傲娇语气|克制关心|日常闲聊)。/, '')
      }
    }
  }

  return { importedModel, importedPrompt }
}

/** Computes explicit field-by-field diff before writing a Lab variant back to source Graph node(s). */
export function computeWritebackDiff(
  graph: Graph,
  selection: NodeSyncSelection,
  variant: Variant,
): SyncFieldDiff[] {
  const diffs: SyncFieldDiff[] = []
  const modelNode = selection.llmNodeId ? graph.nodes.find((n) => n.id === selection.llmNodeId) : undefined
  const promptNode = selection.promptNodeId ? graph.nodes.find((n) => n.id === selection.promptNodeId) : undefined

  if (modelNode) {
    const check = (key: string, after: string | number | boolean) => {
      const before = modelNode.data.params[key]
      if (before === undefined) return
      if (before !== after) {
        diffs.push({
          nodeId: modelNode.id,
          nodeTitle: modelNode.data.title,
          nodeKind: modelNode.data.kind,
          key,
          before,
          after,
        })
      }
    }
    check('模型', variant.model)
    check('温度', Number(variant.temperature.toFixed(2)))
    check('Top P', Number(variant.topP.toFixed(2)))
    check('最大输出', variant.max)
  }

  if (promptNode) {
    const style = variant.parts.find((p) => p.id === 's' && p.active) ?? variant.parts.find((p) => p.id === 's')
    if (style) {
      const prevDepth = promptNode.data.params['深度']
      if (prevDepth !== undefined && prevDepth !== style.depth) {
        diffs.push({
          nodeId: promptNode.id,
          nodeTitle: promptNode.data.title,
          nodeKind: promptNode.data.kind,
          key: '深度',
          before: prevDepth,
          after: style.depth,
        })
      }
      const prevSnippet = String(promptNode.data.params['补充片段'] ?? '')
      if (style.body.trim() && prevSnippet !== style.body.trim()) {
        diffs.push({
          nodeId: promptNode.id,
          nodeTitle: promptNode.data.title,
          nodeKind: promptNode.data.kind,
          key: '补充片段',
          before: prevSnippet || '（空）',
          after: style.body.trim(),
        })
      }
    }
  }

  return diffs
}

/** Applies confirmed diffs cleanly onto a cloned Graph without touching unrelated nodes. */
export function applyWritebackDiff(graph: Graph, diffs: SyncFieldDiff[]): Graph {
  const next: Graph = JSON.parse(JSON.stringify(graph))
  for (const item of diffs) {
    const node = next.nodes.find((n) => n.id === item.nodeId)
    if (!node) continue
    node.data.params[item.key] = item.after
  }
  return next
}
