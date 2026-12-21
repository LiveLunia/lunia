import type { Scheme, Trial } from './benchmark.ts'
import type { Fragment, Variant } from './lab.ts'

export type LabLoadSource =
  | {
      kind: 'sample'
      trial: Trial
      scheme: Scheme
      dataset: string
      groupIndex: number
    }
  | {
      kind: 'group'
      scheme: Scheme
      dataset: string
      groupIndex: number
      sampleInput?: string
      sampleCount: number
    }

export interface LabLoadDiffItem {
  field: string
  before: string
  after: string
}

export interface LabSnapshotPayload {
  model: string
  temperature: number
  topP: number
  max: number
  parts: Fragment[]
  testInput?: string
}

function cloneParts(parts: Fragment[]): Fragment[] {
  return parts.map((p) => ({ ...p }))
}

function summarizeParts(parts: Fragment[]): string {
  const active = parts.filter((p) => p.active)
  if (!active.length) return '0 个启用片段'
  return `${active.length} 个片段（${active.map((p) => p.name).slice(0, 3).join(' / ')}）`
}

/**
 * Build a full Lab variant payload from either a single Benchmark Trial or a whole Scheme group.
 * Preserves prompt snapshots (Lab injection parts if present), model, sampling params, and test input.
 */
export function buildLabSnapshot(
  source: LabLoadSource,
  targetVariant: Variant,
): LabSnapshotPayload {
  const parts =
    source.scheme.parts && source.scheme.parts.length > 0
      ? cloneParts(source.scheme.parts)
      : cloneParts(targetVariant.parts)

  const testInput =
    source.kind === 'sample' ? source.trial.input : source.sampleInput

  return {
    model: source.scheme.model,
    temperature: source.scheme.temperature,
    topP: source.scheme.topP,
    max: targetVariant.max,
    parts,
    testInput,
  }
}

/**
 * Compute explicit field-by-field diffs between the existing Lab target variant (plus test input)
 * and the incoming Benchmark source so Lab is never silently overwritten.
 */
export function computeLabLoadDiff(
  existing: Variant,
  existingInput: string,
  source: LabLoadSource,
): LabLoadDiffItem[] {
  const incoming = buildLabSnapshot(source, existing)
  const diffs: LabLoadDiffItem[] = []

  if (existing.model !== incoming.model) {
    diffs.push({
      field: '模型',
      before: existing.model,
      after: incoming.model,
    })
  }
  if (Math.abs(existing.temperature - incoming.temperature) > 1e-4) {
    diffs.push({
      field: 'Temperature',
      before: existing.temperature.toFixed(2),
      after: incoming.temperature.toFixed(2),
    })
  }
  if (Math.abs(existing.topP - incoming.topP) > 1e-4) {
    diffs.push({
      field: 'Top P',
      before: existing.topP.toFixed(2),
      after: incoming.topP.toFixed(2),
    })
  }

  const prevPartsJson = JSON.stringify(existing.parts)
  const nextPartsJson = JSON.stringify(incoming.parts)
  if (prevPartsJson !== nextPartsJson) {
    diffs.push({
      field: '提示词注入快照',
      before: summarizeParts(existing.parts),
      after: `${source.scheme.prompt} · ${summarizeParts(incoming.parts)}`,
    })
  }

  if (incoming.testInput && incoming.testInput.trim() && incoming.testInput !== existingInput) {
    diffs.push({
      field: '测试输入',
      before: existingInput || '（空）',
      after: incoming.testInput,
    })
  }

  return diffs
}

/**
 * Explicitly apply a Benchmark snapshot into the selected Lab variant after user confirmation.
 */
export function applyBenchmarkLoadToLab(
  target: Variant,
  source: LabLoadSource,
): { nextInput?: string } {
  const payload = buildLabSnapshot(source, target)
  target.model = payload.model
  target.temperature = payload.temperature
  target.topP = payload.topP
  target.max = payload.max
  target.parts = payload.parts
  return { nextInput: payload.testInput }
}
