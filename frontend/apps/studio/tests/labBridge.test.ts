import test from 'node:test'
import assert from 'node:assert/strict'
import { examples } from '../src/mocks/graphs.ts'
import { variant } from '../src/mocks/lab.ts'
import {
  applyWritebackDiff,
  computeWritebackDiff,
  importNodesToVariant,
  pickDefaultSyncNodes,
} from '../src/domain/graphLabBridge.ts'

test('Graph <-> Lab bridge imports node params and computes exact writeback diff without silent mutation', () => {
  const graph = examples[0]()
  const selection = pickDefaultSyncNodes(graph, 'llm')
  assert.equal(selection.llmNodeId, 'llm')
  assert.equal(selection.promptNodeId, 'tone')

  const v = variant('Qwen3 32B', true)
  const imported = importNodesToVariant(graph, selection, v)
  assert.equal(imported.importedModel, '文本生成')
  assert.equal(imported.importedPrompt, '提示词注入')
  assert.equal(v.model, 'DeepSeek V3.2')
  assert.equal(v.temperature, 0.75)

  // Modify Lab variant and inspect diff
  v.model = 'Gemini 2.5 Flash'
  v.temperature = 0.42
  v.topP = 0.85
  const stylePart = v.parts.find((p) => p.id === 's')!
  stylePart.depth = 'd1'
  stylePart.body = '保持克制，先回应再轻轻提醒带伞。'

  const diffs = computeWritebackDiff(graph, selection, v)
  assert.ok(diffs.some((d) => d.nodeId === 'llm' && d.key === '模型' && d.after === 'Gemini 2.5 Flash'))
  assert.ok(diffs.some((d) => d.nodeId === 'llm' && d.key === '温度' && d.after === 0.42))
  assert.ok(diffs.some((d) => d.nodeId === 'llm' && d.key === 'Top P' && d.after === 0.85))
  assert.ok(diffs.some((d) => d.nodeId === 'tone' && d.key === '深度' && d.after === 'd1'))
  assert.ok(diffs.some((d) => d.nodeId === 'tone' && d.key === '补充片段' && d.after === '保持克制，先回应再轻轻提醒带伞。'))

  // Original graph must not be mutated before explicit apply
  const originalLlm = graph.nodes.find((n) => n.id === 'llm')!
  assert.equal(originalLlm.data.params['模型'], 'DeepSeek V3.2')

  // Apply produces updated graph cleanly
  const updated = applyWritebackDiff(graph, diffs)
  assert.equal(updated.nodes.find((n) => n.id === 'llm')!.data.params['模型'], 'Gemini 2.5 Flash')
  assert.equal(updated.nodes.find((n) => n.id === 'llm')!.data.params['温度'], 0.42)
  assert.equal(updated.nodes.find((n) => n.id === 'tone')!.data.params['深度'], 'd1')
  assert.equal(updated.nodes.find((n) => n.id === 'chat')!.data.params['会话'], '私聊')
})
