<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowRight, Download, Upload, Workflow } from 'lucide-vue-next'
import { LDialog } from '@lunia/ui'
import {
  applyWritebackDiff,
  computeWritebackDiff,
  findSyncableNodes,
  importNodesToVariant,
  pickDefaultSyncNodes,
} from '../domain/graphLabBridge'
import type { Graph } from '../domain/graph'
import { examples } from '../mocks/graphs'
import { clone, graphId, graphNames, notify, restore } from '../stores/studio'
import { activeGraphSessions, markGraphDirty, sessionDocs } from '../stores/graphSession'
import { experimentGraph, experimentSourceNodeId, labDirty, variants } from '../stores/experiment'

const open = defineModel<boolean>('open', { required: true })
const props = defineProps<{
  initialVariant: number
  initialTab?: 'import' | 'writeback'
}>()

const tab = ref<'import' | 'writeback'>(props.initialTab ?? 'import')
const targetVariant = ref(props.initialVariant)
const selectedModelNodeId = ref<string>('')
const selectedPromptNodeId = ref<string>('')

function resolveCurrentGraph(): Graph {
  const fromSession = sessionDocs.get(graphId.value)
  if (fromSession) return fromSession
  if (experimentGraph.value) return experimentGraph.value
  return restore<Graph>('graph.' + graphId.value, examples[graphId.value]?.() ?? { nodes: [], edges: [], frames: [] })
}

const currentGraph = computed(() => {
  // Re-evaluate whenever dialog opens
  void open.value
  return resolveCurrentGraph()
})

const syncable = computed(() => findSyncableNodes(currentGraph.value))

watch(
  open,
  (isOpen) => {
    if (!isOpen) return
    tab.value = props.initialTab ?? 'import'
    targetVariant.value = props.initialVariant
    const defaults = pickDefaultSyncNodes(currentGraph.value, experimentSourceNodeId.value)
    selectedModelNodeId.value = defaults.llmNodeId ?? ''
    selectedPromptNodeId.value = defaults.promptNodeId ?? ''
  },
  { immediate: true },
)

const selection = computed(() => ({
  llmNodeId: selectedModelNodeId.value || undefined,
  promptNodeId: selectedPromptNodeId.value || undefined,
}))

const writebackDiffs = computed(() =>
  computeWritebackDiff(currentGraph.value, selection.value, variants.value[targetVariant.value]),
)

function confirmImport() {
  const target = variants.value[targetVariant.value]
  const res = importNodesToVariant(currentGraph.value, selection.value, target)
  if (!res.importedModel && !res.importedPrompt) {
    notify('当前工作流没有可导入的模型或提示词节点')
    return
  }
  labDirty.value = true
  experimentSourceNodeId.value = null
  const label = targetVariant.value === 0 ? '方案 A' : '方案 B'
  notify(`已从「${graphNames[graphId.value]}」读入至${label}`)
  open.value = false
}

function confirmWriteback() {
  if (!writebackDiffs.value.length) {
    open.value = false
    return
  }
  const updated = applyWritebackDiff(currentGraph.value, writebackDiffs.value)
  sessionDocs.set(graphId.value, clone(updated))
  experimentGraph.value = clone(updated)
  const existingSession = activeGraphSessions.get(graphId.value)
  if (existingSession && existingSession.parents.length === 0) {
    existingSession.snap = {
      ids: existingSession.snap.ids,
      g: clone(updated),
    }
  }
  markGraphDirty(graphId.value)
  notify(`已将 ${writebackDiffs.value.length} 项变更写回「${graphNames[graphId.value]}」（未保存草稿）`)
  open.value = false
}
</script>

<template>
  <LDialog
    v-model:open="open"
    title="工作流节点同步"
    :description="`当前工作流：${graphNames[graphId]}`"
    width-class="max-w-xl"
  >
    <div class="studio-scope sync-body">
      <div class="sync-tabs">
        <button type="button" :class="{ on: tab === 'import' }" @click="tab = 'import'">
          <Download class="sm" />
          从图节点读入 Lab
        </button>
        <button type="button" :class="{ on: tab === 'writeback' }" @click="tab = 'writeback'">
          <Upload class="sm" />
          写回来源节点
        </button>
      </div>

      <div class="sync-grid">
        <label class="sync-field">
          <span>目标实验方案</span>
          <div class="seg-pair">
            <button type="button" :class="{ on: targetVariant === 0 }" @click="targetVariant = 0">
              方案 A · {{ variants[0].model }}
            </button>
            <button type="button" :class="{ on: targetVariant === 1 }" @click="targetVariant = 1">
              方案 B · {{ variants[1].model }}
            </button>
          </div>
        </label>

        <label class="sync-field">
          <span>模型节点</span>
          <select v-model="selectedModelNodeId" :disabled="!syncable.modelNodes.length">
            <option v-if="!syncable.modelNodes.length" value="">无可用模型节点</option>
            <option v-for="n in syncable.modelNodes" :key="n.id" :value="n.id">
              {{ n.data.title }} ({{ n.data.kind }})
            </option>
          </select>
        </label>

        <label class="sync-field">
          <span>提示词节点</span>
          <select v-model="selectedPromptNodeId" :disabled="!syncable.promptNodes.length">
            <option value="">不关联提示词节点</option>
            <option v-for="n in syncable.promptNodes" :key="n.id" :value="n.id">
              {{ n.data.title }} ({{ n.data.kind }})
            </option>
          </select>
        </label>
      </div>

      <!-- Import Summary -->
      <div v-if="tab === 'import'" class="sync-note">
        <Workflow class="sm" />
        <span>将读取所选节点的模型、温度、Top P、最大输出与提示词深度到目标方案，不修改其他方案。</span>
      </div>

      <!-- Explicit Field-by-Field Diff Preview (NEVER silent overwrite!) -->
      <div v-else class="diff-box">
        <div class="diff-head">
          <span>变更差异确认</span>
          <small>{{ writebackDiffs.length }} 项变更</small>
        </div>

        <p v-if="!writebackDiffs.length" class="diff-empty">
          目标节点当前参数与方案 {{ targetVariant === 0 ? 'A' : 'B' }} 完全一致，无需写回。
        </p>

        <div v-else class="diff-list">
          <div v-for="(d, idx) in writebackDiffs" :key="idx" class="diff-item">
            <div class="diff-meta">
              <strong>{{ d.nodeTitle }}</strong>
              <span>{{ d.key }}</span>
            </div>
            <div class="diff-values">
              <span class="val-before">{{ String(d.before) }}</span>
              <ArrowRight class="sm diff-arrow" />
              <span class="val-after">{{ String(d.after) }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <div class="studio-scope sync-footer">
        <button type="button" @click="open = false">取消</button>
        <button
          v-if="tab === 'import'"
          type="button"
          class="primary"
          :disabled="!selectedModelNodeId && !selectedPromptNodeId"
          @click="confirmImport"
        >
          读入至方案 {{ targetVariant === 0 ? 'A' : 'B' }}
        </button>
        <button
          v-else
          type="button"
          class="primary"
          :disabled="!writebackDiffs.length"
          @click="confirmWriteback"
        >
          确认写回节点
        </button>
      </div>
    </template>
  </LDialog>
</template>

<style scoped>
.sync-body {
  display: grid;
  gap: 14px;
}

.sync-tabs {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 4px;
  padding: 3px;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm, 8px);
  background: var(--field);
}

.sync-tabs button {
  height: 32px;
  font-size: 13px;
}

.sync-grid {
  display: grid;
  gap: 12px;
}

.sync-field {
  display: grid;
  gap: 6px;
  font-size: 13px;
  color: var(--muted);
}

.sync-field select {
  width: 100%;
}

.seg-pair {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 6px;
}

.seg-pair button {
  border: 1px solid var(--line);
  background: var(--panel);
  font-size: 12.5px;
  height: 34px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sync-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-sm, 8px);
  background: var(--field);
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.55;
  white-space: normal;
}

.diff-box {
  border-top: 1px solid var(--line);
  padding-top: 12px;
}

.diff-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  color: var(--muted);
  margin-bottom: 8px;
}

.diff-empty {
  padding: 14px 12px;
  border-radius: var(--radius-sm, 8px);
  background: var(--field);
  color: var(--muted);
  font-size: 13px;
  text-align: center;
}

.diff-list {
  display: grid;
  max-height: 220px;
  overflow-y: auto;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm, 8px);
}

.diff-item {
  display: grid;
  gap: 4px;
  padding: 9px 12px;
  border-bottom: 1px solid var(--line);
}

.diff-item:last-child {
  border-bottom: 0;
}

.diff-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.diff-meta strong {
  color: var(--ink);
}

.diff-meta span {
  color: var(--muted);
}

.diff-values {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  flex-wrap: wrap;
}

.val-before {
  color: var(--muted);
  text-decoration: line-through;
  word-break: break-word;
}

.diff-arrow {
  color: var(--muted);
  flex: none;
}

.val-after {
  color: var(--accent);
  font-weight: 500;
  word-break: break-word;
}

.sync-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
</style>
