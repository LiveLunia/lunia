import test from 'node:test'
import assert from 'node:assert/strict'
import {
  applyBenchmarkLoadToLab,
  computeLabLoadDiff,
  type LabLoadSource,
} from '../src/domain/benchmarkLabBridge.ts'
import type { Variant } from '../src/domain/lab.ts'
import type { Scheme, Trial } from '../src/domain/benchmark.ts'

function sampleVariant(): Variant {
  return {
    model: 'DeepSeek V3.2',
    temperature: 0.75,
    topP: 0.92,
    max: 256,
    parts: [
      { id: 'p', name: '人格基线', depth: 'system', active: true, body: '你是小鸽子。' },
      { id: 's', name: '表达策略', depth: 'd0', active: true, body: '自然回复。' },
    ],
  }
}

function sampleScheme(withParts = false): Scheme {
  return {
    model: 'Qwen3 32B',
    temperature: 0.45,
    topP: 0.85,
    graph: '傲娇生成器',
    prompt: withParts ? 'Lab B' : '小鸽子 v3.1',
    parts: withParts
      ? [
          { id: 'p', name: '人格基线', depth: 'system', active: true, body: '你是小鸽子（冷静版）。' },
          { id: 'm', name: '记忆提示', depth: 'd1', active: true, body: '记得上次下雨。' },
        ]
      : undefined,
  }
}

function sampleTrial(): Trial {
  return {
    id: 'R00042',
    group: 1,
    caseId: 3,
    scene: '日常陪伴',
    turn: 2,
    rep: 1,
    status: '成功',
    input: '咖啡好苦。',
    output: '是谁非说自己能喝黑咖啡的？牛奶在左边。',
    error: '',
    inputTokens: 780,
    outputTokens: 32,
    cached: 480,
    cost: 0.0012,
    persona: 91.2,
    natural: 88.5,
    memory: 86.0,
    emotion: 90.1,
    quality: 88.95,
    latency: 920,
    ttft: 310,
    speed: 52.4,
  }
}

test('Benchmark -> Lab bridge computes exact diffs for single sample and applies without silent mutation', () => {
  const existing = sampleVariant()
  const source: LabLoadSource = {
    kind: 'sample',
    trial: sampleTrial(),
    scheme: sampleScheme(true),
    dataset: '角色长对话 · 12 个用例',
    groupIndex: 1,
  }

  const diffs = computeLabLoadDiff(existing, '外面下雨了，你有带伞吗？', source)
  assert.deepEqual(
    diffs.map((d) => d.field),
    ['模型', 'Temperature', 'Top P', '提示词注入快照', '测试输入'],
  )
  // Computing diff must NEVER mutate target variant
  assert.equal(existing.model, 'DeepSeek V3.2')
  assert.equal(existing.temperature, 0.75)

  const applied = applyBenchmarkLoadToLab(existing, source)
  assert.equal(existing.model, 'Qwen3 32B')
  assert.equal(existing.temperature, 0.45)
  assert.equal(existing.topP, 0.85)
  assert.equal(existing.max, 256)
  assert.equal(existing.parts.length, 2)
  assert.equal(existing.parts[0].body, '你是小鸽子（冷静版）。')
  assert.equal(applied.nextInput, '咖啡好苦。')

  // Diff after applying must be empty
  const afterDiffs = computeLabLoadDiff(existing, applied.nextInput ?? '', source)
  assert.equal(afterDiffs.length, 0)
})

test('Benchmark -> Lab bridge supports whole-group loading while preserving existing parts when scheme has no custom snapshot', () => {
  const existing = sampleVariant()
  const source: LabLoadSource = {
    kind: 'group',
    scheme: sampleScheme(false),
    dataset: '补话与纠正 · 8 个用例',
    groupIndex: 1,
    sampleInput: '等等，我只剩半小时。',
    sampleCount: 192,
  }

  const diffs = computeLabLoadDiff(existing, '等等，我只剩半小时。', source)
  assert.deepEqual(
    diffs.map((d) => d.field),
    ['模型', 'Temperature', 'Top P'],
  )

  const applied = applyBenchmarkLoadToLab(existing, source)
  assert.equal(existing.model, 'Qwen3 32B')
  assert.equal(existing.parts[0].body, '你是小鸽子。')
  assert.equal(applied.nextInput, '等等，我只剩半小时。')
})
