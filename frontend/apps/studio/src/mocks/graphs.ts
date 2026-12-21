import { catalog } from '../domain/catalog.ts'
import { type Graph, type Unit, type Block, link, uid } from '../domain/graph.ts'

export function unit(kind: string, x: number, y: number, id = uid(), extra: Partial<Block> = {}): Unit {
  const def = catalog[kind]
  const data: Block = {
    kind,
    title: def.title,
    params: Object.fromEntries(def.params.map((p) => [p.name, p.value])),
    ...extra,
  }
  if (kind === 'Input') data.outputs = [{ name: '值', type: 'text' }]
  if (kind === 'Sticker') {
    data.graph = sticker()
    data.inputs = [{ name: '查询', type: 'text', internal: ['q', 0] }]
    data.outputs = [{ name: '结果', type: 'result', internal: ['out', 0] }]
  }
  return { id, position: { x, y }, data }
}
function sticker(): Graph {
  return {
    frames: [],
    nodes: [
      unit('Query', 0, 50, 'q'),
      unit('Search', 310, 0, 'search'),
      unit('Decision', 620, 80, 'pick'),
      unit('Output', 930, 20, 'out'),
    ],
    edges: [link('q', 0, 'search', 0), link('search', 0, 'pick', 1), link('pick', 0, 'out', 0)],
  }
}
function expression(): Graph {
  return {
    frames: [
      { id: 'feeling', name: '情绪与表达', color: 'rose' },
      { id: 'gen', name: '上下文与生成', color: 'orange' },
    ],
    nodes: [
      unit('ChatEvent', 0, 133, 'chat', { preview: true }),
      unit('Actor', 0, 545, 'actor'),
      unit('Emotion', 312, 155, 'feel', { frame: 'feeling' }),
      unit('Memory', 312, 546, 'memory'),
      unit('Associate', 628, 546, 'associate'),
      unit('Curve', 628, 35, 'curve', { frame: 'feeling' }),
      unit('Prompt', 628, 293, 'tone', { frame: 'feeling' }),
      unit('Context', 957, 279, 'context', { frame: 'gen' }),
      unit('LLM', 1272, 160, 'llm', { frame: 'gen', preview: true }),
      unit('SendMessage', 1588, 250, 'reply'),
    ],
    edges: [
      link('chat', 1, 'feel', 0),
      link('chat', 2, 'memory', 0),
      link('actor', 0, 'memory', 1),
      link('feel', 0, 'curve', 0),
      link('feel', 1, 'tone', 0),
      link('curve', 0, 'context', 0),
      link('tone', 0, 'context', 1),
      link('feel', 2, 'tone', 1),
      link('tone', 1, 'context', 2),
      link('memory', 0, 'associate', 0),
      link('associate', 0, 'context', 3),
      link('context', 0, 'llm', 0),
      link('llm', 0, 'reply', 0),
    ],
  }
}
function stickers(): Graph {
  return {
    frames: [{ id: 'router', name: '统一意图识别', color: 'plum' }],
    nodes: [
      unit('Capability', 0, 140, 'intent'),
      unit('ToolLLM', 314, 30, 'tool', { frame: 'router' }),
      unit('Router', 625, 105, 'route', { frame: 'router' }),
      unit('Entry', 940, 167, 'entry'),
      unit('Sticker', 1250, 80, 'sticker', { preview: true }),
      unit('Continue', 1560, 220, 'result'),
    ],
    edges: ['intent', 'tool', 'route', 'entry', 'sticker'].map((id, i) =>
      link(id, 0, ['tool', 'route', 'entry', 'sticker', 'result'][i], 0),
    ),
  }
}
function command(): Graph {
  const g: Graph = {
    nodes: [],
    edges: [],
    frames: [{ id: 'security', name: '命令识别与消费', color: 'blue' }],
  }
  ;['ChatEvent', 'Filter', 'Regex', 'Permission', 'Policy', 'Status', 'SendMessage'].forEach((kind, i) => {
    const node = unit(kind, 300 * i, [100, 30, 158, 30, 110, 10, 135][i], String(i))
    if (i > 0 && i < 5) node.data.frame = 'security'
    if (!i) node.data.params['会话'] = '群聊'
    if (i === 1) node.data.params['范围'] = '群聊'
    g.nodes.push(node)
    if (i) g.edges.push(link(String(i - 1), 0, String(i), 0))
  })
  return g
}
function cognition(): Graph {
  return {
    frames: [
      { id: 'think', name: '双路径评价', color: 'rose' },
      { id: 'attn', name: '注意与挂念', color: 'plum' },
    ],
    nodes: [
      unit('ChatEvent', 0, 165, 'e'),
      unit('Actor', 0, 485, 'a'),
      unit('Parallel', 300, 90, 'p'),
      unit('Focus', 300, 440, 'f', { frame: 'attn' }),
      unit('Concerns', 610, 510, 'c', { frame: 'attn' }),
      unit('Fast', 912, 0, 'quick', { frame: 'think' }),
      unit('Slow', 912, 285, 'deep', { frame: 'think' }),
      unit('Reconcile', 1220, 130, 'r'),
      unit('Decision', 1520, 65, 'd'),
      unit('Behavior', 1820, 170, 'b'),
    ],
    edges: [
      link('e', 0, 'p', 0),
      link('e', 0, 'f', 0),
      link('a', 1, 'f', 1),
      link('f', 0, 'c', 0),
      link('c', 0, 'deep', 1),
      link('p', 0, 'quick', 0),
      link('p', 1, 'deep', 0),
      link('quick', 0, 'r', 0),
      link('deep', 0, 'r', 1),
      link('r', 0, 'd', 0),
      link('d', 0, 'b', 0),
    ],
  }
}
function stress(): Graph {
  const g: Graph = { nodes: [], edges: [], frames: [] }
  for (let row = 0; row < 16; row++) {
    for (let i = 0; i < 16; i++) {
      const id = row * 16 + i
      g.nodes.push(
        unit(
          i === 0 ? 'Text' : i === 15 ? 'Preview' : i % 2 ? 'Blur' : 'Replace',
          i * 310,
          row * 240,
          String(id),
        ),
      )
      if (i) g.edges.push(link(String(id - 1), 0, String(id), 0))
    }
  }
  return g
}
export const examples = [expression, stickers, command, cognition, stress]
export const preview: Record<string, string> = {
  ChatEvent: '外面下雨了，你有带伞吗？',
  LLM: '带了啦。倒是你，别又把伞忘在教室里。',
  SendMessage: '已提交 · 等待平台回执',
  Emotion: '轻微担心 · 强度 0.64',
  Memory: '上次下雨，他把伞落在教室了。',
  Context: '人格 → 近期经历 → 表达策略 → 用户消息',
  Actor: '小鸽子 · 在线 · 私聊',
  Curve: '0.64 → 0.58',
  Prompt: '用轻描淡写的提醒表达关心。',
  Sticker: 'res_216 · 心虚地移开视线',
  Search: '0.92  侧过脸\n0.84  心虚地移开视线',
  Decision: '采用候选 2 · 置信度 0.83',
  Continue: 'tool_call_id = call_62 · 选择完成',
  Status: '在线 · 2 个会话',
  Concerns: '近期 · 提醒他带伞',
  Fast: '惊讶，想立刻回应',
  Slow: '关心对方的返程安排',
}
export function sample(data: Block) {
  return preview[data.kind] ?? catalog[data.kind].outputs.map((p) => p.name + ' · ' + p.type).join('\n')
}
