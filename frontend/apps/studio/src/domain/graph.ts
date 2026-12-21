export const colors = {
  event: 'var(--wire-event)',
  user: 'var(--wire-user)',
  model: 'var(--wire-model)',
  text: 'var(--wire-text)',
  number: 'var(--wire-number)',
  emotion: 'var(--wire-emotion)',
  context: 'var(--wire-context)',
  prompt: 'var(--wire-prompt)',
  actor: 'var(--wire-actor)',
  memory: 'var(--wire-memory)',
  bool: 'var(--wire-bool)',
  flow: 'var(--wire-flow)',
  resource: 'var(--wire-resource)',
  intent: 'var(--wire-intent)',
  any: 'var(--wire-any)',
  result: 'var(--wire-result)',
  focus: 'var(--wire-focus)',
  concern: 'var(--wire-concern)',
  behavior: 'var(--wire-behavior)',
} as const
export type Socket = keyof typeof colors
export type Point = { x: number; y: number }
export type Port = { name: string; type: Socket; internal?: [string, number] }
export type Group =
  | '事件输入'
  | '过滤与仲裁'
  | '调度控制'
  | '角色主体'
  | '情感与认知'
  | '记忆与经历'
  | '数据处理'
  | '上下文'
  | '模型协作'
  | '工具与资源'
  | '行动输出'
  | '实验评估'
export interface Setting {
  name: string
  value: string | number | boolean
  choices?: string[]
  range?: [number, number, number]
  multiline?: boolean
  advanced?: boolean
}
export interface Definition {
  kind: string
  title: string
  group: Group
  alias: string
  desc: string
  inputs: Port[]
  outputs: Port[]
  params: Setting[]
}
export type ParamValues = Record<string, string | number | boolean>
export interface Block {
  kind: string
  title: string
  params: ParamValues
  preview?: boolean
  folded?: boolean
  hideUnused?: boolean
  muted?: boolean
  break?: boolean
  frame?: string
  graph?: Graph
  inputs?: Port[]
  outputs?: Port[]
}
export type Unit = { id: string; position: Point; data: Block }
export type Wire = { id: string; source: string; target: string; sourceHandle: string; targetHandle: string }
export type Frame = { id: string; name: string; color: string }
export interface Graph {
  nodes: Unit[]
  edges: Wire[]
  frames: Frame[]
}
export const uid = (): string => crypto.randomUUID()
export const compatible = (a: Socket, b: Socket) => a === b || a === 'any' || b === 'any'
export const link = (source: string, a: number, target: string, b: number): Wire => ({
  id: uid(),
  source,
  target,
  sourceHandle: 'o' + a,
  targetHandle: 'i' + b,
})
export const index = (handle: string) => Number(handle.slice(1))
