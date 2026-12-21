import test from 'node:test'
import assert from 'node:assert/strict'
import {
  clearNodeCustomWidth,
  getNodeCustomWidth,
  getNodePinnedParams,
  hasCustomNodeDisplay,
  NODE_MANUAL_MAX_WIDTH,
  NODE_MIN_WIDTH,
  resetNodeDisplay,
  setNodeCustomWidth,
  toggleParamPin,
  unpinParam,
} from '../src/stores/nodeDisplay.ts'
import {
  clearGraphDirty,
  clearSavedViewport,
  dirtyGraphs,
  discardActiveGraph,
  getSavedViewport,
  isActiveGraphDirty,
  markGraphDirty,
  registerActiveGraphBridge,
  saveActiveGraph,
  saveViewport,
  unregisterActiveGraphBridge,
} from '../src/stores/graphSession.ts'
import { focusLevel, resetStudioLayout, studioLayout } from '../src/stores/layout.ts'

test('nodeDisplay separates UI pin/width preferences from business params and restores cleanly', () => {
  const businessParams = { 模型: 'DeepSeek V3.2', 温度: 0.7, 最大输出: 480, TopP: 0.9 }
  const snapshotBefore = JSON.stringify(businessParams)
  const allKeys = Object.keys(businessParams)
  const defaults = ['模型', '温度']

  resetNodeDisplay(0, 'llm-test')
  assert.deepEqual(getNodePinnedParams(0, 'llm-test', allKeys, defaults), ['模型', '温度'])
  assert.equal(hasCustomNodeDisplay(0, 'llm-test'), false)

  // Pin an advanced parameter
  const pinned = toggleParamPin(0, 'llm-test', 'TopP', allKeys, defaults)
  assert.equal(pinned, true)
  assert.deepEqual(getNodePinnedParams(0, 'llm-test', allKeys, defaults), ['模型', '温度', 'TopP'])
  assert.equal(hasCustomNodeDisplay(0, 'llm-test'), true)

  // Unpin returns to defaults cleanly
  unpinParam(0, 'llm-test', 'TopP', allKeys, defaults)
  assert.deepEqual(getNodePinnedParams(0, 'llm-test', allKeys, defaults), ['模型', '温度'])
  assert.equal(hasCustomNodeDisplay(0, 'llm-test'), false)

  // Width clamp & reset
  setNodeCustomWidth(0, 'llm-test', 999)
  assert.equal(getNodeCustomWidth(0, 'llm-test'), NODE_MANUAL_MAX_WIDTH)
  setNodeCustomWidth(0, 'llm-test', 100)
  assert.equal(getNodeCustomWidth(0, 'llm-test'), NODE_MIN_WIDTH)
  clearNodeCustomWidth(0, 'llm-test')
  assert.equal(getNodeCustomWidth(0, 'llm-test'), undefined)

  // Business params untouched
  assert.equal(JSON.stringify(businessParams), snapshotBefore)
})

test('graphSession tracks dirty state and finite viewports per workflow', () => {
  markGraphDirty(3)
  assert.equal(dirtyGraphs.value.has(3), true)
  clearGraphDirty(3)
  assert.equal(dirtyGraphs.value.has(3), false)

  saveViewport(3, { x: 120.5, y: -44, zoom: 1.15 })
  assert.deepEqual(getSavedViewport(3), { x: 120.5, y: -44, zoom: 1.15 })

  // Non-finite values are ignored
  saveViewport(3, { x: Number.NaN, y: 0, zoom: 1 })
  assert.deepEqual(getSavedViewport(3), { x: 120.5, y: -44, zoom: 1.15 })

  clearSavedViewport(3)
  assert.equal(getSavedViewport(3), undefined)
})

test('studioLayout resets scoped workspace layout without breaking other workspaces', () => {
  studioLayout.leftTucked = true
  studioLayout.graphInspectorWidth = 410
  studioLayout.labPreviewOpen = false
  focusLevel.value = 2

  resetStudioLayout('graph')
  assert.equal(studioLayout.leftTucked, false)
  assert.equal(studioLayout.graphInspectorWidth, 344)
  assert.equal(focusLevel.value, 0)
  assert.equal(studioLayout.labPreviewOpen, false)

  resetStudioLayout('all')
  assert.equal(studioLayout.labPreviewOpen, true)
})

test('ActiveGraphBridge guards save failure without clearing dirty state and supports clean discard', async () => {
  let dirty = true
  let shouldFailSave = true
  let discarded = false
  const bridge = {
    getGraphId: () => 0,
    isDirty: () => dirty,
    save: () => {
      if (shouldFailSave) return false
      dirty = false
      return true
    },
    discard: () => {
      discarded = true
      dirty = false
    },
  }

  registerActiveGraphBridge(bridge)
  assert.equal(isActiveGraphDirty(), true)

  // Save failure must return false and preserve dirty draft
  assert.equal(await saveActiveGraph(), false)
  assert.equal(isActiveGraphDirty(), true)

  // Successful save clears dirty state
  shouldFailSave = false
  assert.equal(await saveActiveGraph(), true)
  assert.equal(isActiveGraphDirty(), false)

  // Discard resets dirty state
  dirty = true
  discardActiveGraph()
  assert.equal(discarded, true)
  assert.equal(isActiveGraphDirty(), false)

  unregisterActiveGraphBridge(bridge)
  assert.equal(isActiveGraphDirty(), false)
})
