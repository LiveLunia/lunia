<script setup lang="ts">
import { computed } from 'vue'
import {
  AlignStartHorizontal,
  AlignStartVertical,
  Blocks,
  Box,
  FlaskConical,
  Group,
  PanelRightClose,
  Pin,
  RotateCcw,
  SlidersHorizontal,
  Trash2,
} from 'lucide-vue-next'
import { catalog, defaultPinnedParams, ports, readParamValue } from '../domain/catalog'
import { colors, type Block, type Frame, type Setting } from '../domain/graph'
import { sample } from '../mocks/graphs'
import { graphId, graphNames, notify, openWorkspace, studioEmbedded } from '../stores/studio'
import { resetStudioLayout, studioLayout } from '../stores/layout'
import {
  clearNodeCustomWidth,
  getNodeCustomWidth,
  getNodePinnedParams,
  hasCustomNodeDisplay,
  resetNodeDisplay,
  toggleParamPin,
} from '../stores/nodeDisplay'
import type { Cmd } from '../commands/keyboard'

interface SelectedNodeView {
  id: string
  data: Block
}

interface SelectedEdgeView {
  id: string
  source: string
  target: string
  sourceHandle?: string | null
  targetHandle?: string | null
  sourceTitle: string
  targetTitle: string
  sourcePortName: string
  targetPortName: string
  socketType: keyof typeof colors
}

interface TraceLogEntry {
  id: string
  title: string
  text: string
  ms: number
}

const props = defineProps<{
  node?: SelectedNodeView
  edge?: SelectedEdgeView
  frame?: Frame
  frameMembers: SelectedNodeView[]
  selectedCount: number
  nodeCount: number
  edgeCount: number
  frameCount: number
  lastLog?: TraceLogEntry
}>()

const emit = defineEmits<{
  close: []
  editParam: [nodeId: string, key: string, value: string | number | boolean]
  renameNode: [nodeId: string, title: string]
  updateFrame: [frameId: string, patch: Partial<Frame>]
  removeFrame: [frameId: string]
  selectNode: [nodeId: string]
  removeEdge: [edgeId: string]
  command: [cmd: Cmd]
  openPlugins: []
  sendToLab: [nodeId: string]
}>()

const frameColors = [
  { id: 'rose', label: '浅玫' },
  { id: 'orange', label: '暖杏' },
  { id: 'plum', label: '浅紫' },
  { id: 'blue', label: '浅蓝' },
  { id: 'slate', label: '中性灰' },
] as const

const contextTitle = computed(() => {
  if (props.node) return '节点属性'
  if (props.edge) return '连线属性'
  if (props.frame) return '分组属性'
  if (props.selectedCount > 1) return `已选 ${props.selectedCount} 个节点`
  return '工作流概览'
})

const def = computed(() => (props.node ? catalog[props.node.data.kind] : undefined))
const allKeys = computed(() => def.value?.params.map((p) => p.name) ?? [])
const defaultPins = computed(() => (def.value ? defaultPinnedParams(def.value) : []))

const pinnedSet = computed(() => {
  if (!props.node || !def.value) return new Set<string>()
  return new Set(getNodePinnedParams(graphId.value, props.node.id, allKeys.value, defaultPins.value))
})

const pinnedParams = computed<Setting[]>(() => {
  if (!def.value) return []
  return def.value.params.filter((p) => pinnedSet.value.has(p.name))
})

const unpinnedParams = computed<Setting[]>(() => {
  if (!def.value) return []
  return def.value.params.filter((p) => !pinnedSet.value.has(p.name))
})

const hasCustomDisplay = computed(() =>
  props.node ? hasCustomNodeDisplay(graphId.value, props.node.id) : false,
)

const hasCustomWidth = computed(() =>
  props.node ? getNodeCustomWidth(graphId.value, props.node.id) !== undefined : false,
)

const canCompareInLab = computed(() => {
  const kind = props.node?.data.kind
  return kind === 'LLM' || kind === 'Prompt' || kind === 'Decision' || kind === 'ToolLLM'
})

const lastOutputPreview = computed(() => {
  if (!props.node) return ''
  if (props.lastLog) return props.lastLog.text
  return sample(props.node.data)
})

const ioSummary = computed(() => {
  if (!props.node || !def.value) return { inputs: '', outputs: '' }
  const ins = ports(props.node.data, 'inputs')
    .map((p) => p.name)
    .join(' / ')
  const outs = ports(props.node.data, 'outputs')
    .map((p) => p.name)
    .join(' / ')
  return { inputs: ins || '无输入', outputs: outs || '无输出' }
})

function onParamInput(key: string, e: Event) {
  if (!props.node) return
  const el = e.target as HTMLInputElement | HTMLTextAreaElement
  const value =
    el instanceof HTMLInputElement && el.type === 'checkbox'
      ? el.checked
      : el instanceof HTMLInputElement && (el.type === 'number' || el.type === 'range')
        ? Number(el.value)
        : el.value
  emit('editParam', props.node.id, key, value)
}

function onTogglePin(paramKey: string) {
  if (!props.node) return
  toggleParamPin(graphId.value, props.node.id, paramKey, allKeys.value, defaultPins.value)
}

function onResetNodeDisplay() {
  if (!props.node) return
  resetNodeDisplay(graphId.value, props.node.id)
  notify('已恢复该节点默认参数展示')
}

function onResetNodeWidth() {
  if (!props.node) return
  clearNodeCustomWidth(graphId.value, props.node.id)
  notify('已恢复自动宽度')
}

function startResizeInspector(e: MouseEvent) {
  if (e.button !== 0) return
  e.preventDefault()
  const startX = e.clientX
  const startWidth = studioLayout.graphInspectorWidth

  const onMove = (ev: MouseEvent) => {
    const delta = startX - ev.clientX
    studioLayout.graphInspectorWidth = Math.round(Math.min(460, Math.max(280, startWidth + delta)))
  }

  const onUp = () => {
    window.removeEventListener('mousemove', onMove)
    window.removeEventListener('mouseup', onUp)
  }

  window.addEventListener('mousemove', onMove)
  window.addEventListener('mouseup', onUp)
}

function onSendToLab() {
  if (!props.node) return
  emit('sendToLab', props.node.id)
  openWorkspace('lab')
}
</script>

<template>
  <aside
    class="inspector"
    :class="{ embedded: studioEmbedded }"
    :style="{ width: `${studioLayout.graphInspectorWidth}px` }"
    aria-label="属性检查器"
    @mousedown.stop
  >
    <div
      class="inspector-resize"
      title="拖动调整面板宽度"
      @mousedown="startResizeInspector"
    />

    <!-- Minimal Header (PanelRightClose icon avoids confusion with parameter Pin; NO pixel width badge) -->
    <header class="inspector-head">
      <span class="inspector-title">{{ contextTitle }}</span>
      <button
        type="button"
        class="icon close-btn"
        title="收起属性面板  I"
        aria-label="收起属性面板"
        @click="emit('close')"
      >
        <PanelRightClose class="sm" />
      </button>
    </header>

    <div class="inspector-body">
      <!-- 1. SINGLE NODE CONTEXT (Strictly 3 Pure Responsibilities, ZERO Nested Sub-Cards) -->
      <template v-if="node && def">
        <!-- Responsibility 1: Basic Node Attributes -->
        <section class="section">
          <div class="field-stack">
            <label class="field-label" for="studio-inspector-node-title">节点名称</label>
            <input
              id="studio-inspector-node-title"
              type="text"
              :value="node.data.title"
              @change="emit('renameNode', node.id, ($event.target as HTMLInputElement).value)"
            />
          </div>
          <div class="meta-line">
            <code class="kind-code">{{ def.kind }}</code>
            <span class="meta-desc">{{ def.desc }}</span>
          </div>
        </section>

        <!-- Responsibility 2: Complete Parameter Editing with Restrained P3 Pinning -->
        <section v-if="def.params.length" class="section">
          <div class="section-head">
            <span class="section-label">节点参数</span>
            <div class="section-actions">
              <button
                v-if="hasCustomWidth"
                type="button"
                class="text-link"
                @click="onResetNodeWidth"
              >
                自动宽度
              </button>
              <button
                v-if="hasCustomDisplay"
                type="button"
                class="text-link"
                @click="onResetNodeDisplay"
              >
                恢复默认展示
              </button>
            </div>
          </div>

          <div v-if="pinnedParams.length" class="param-list">
            <div v-for="p in pinnedParams" :key="p.name" class="param-row" :class="{ stacked: p.multiline }">
              <div class="param-head">
                <span class="param-name">{{ p.name }}</span>
                <button
                  type="button"
                  class="pin-btn pinned"
                  :title="`取消固定「${p.name}」`"
                  :aria-label="`取消固定 ${p.name}`"
                  :aria-pressed="true"
                  @click="onTogglePin(p.name)"
                >
                  <Pin />
                </button>
              </div>
              <div class="param-ctrl">
                <select v-if="p.choices" :value="readParamValue(node.data, p)" @change="onParamInput(p.name, $event)">
                  <option v-for="item in p.choices" :key="item">{{ item }}</option>
                </select>
                <label v-else-if="typeof p.value === 'boolean'" class="bool-row">
                  <input
                    type="checkbox"
                    :checked="!!readParamValue(node.data, p)"
                    @change="onParamInput(p.name, $event)"
                  />
                  <span>{{ readParamValue(node.data, p) ? '开启' : '关闭' }}</span>
                </label>
                <div v-else-if="p.range" class="range-row">
                  <input
                    v-fill
                    type="range"
                    :value="readParamValue(node.data, p)"
                    :min="p.range[0]"
                    :max="p.range[1]"
                    :step="p.range[2]"
                    @input="onParamInput(p.name, $event)"
                  />
                  <output>{{ Number(readParamValue(node.data, p)).toFixed(2) }}</output>
                </div>
                <textarea
                  v-else-if="p.multiline"
                  rows="3"
                  :value="String(readParamValue(node.data, p))"
                  placeholder="输入补充内容…"
                  @input="onParamInput(p.name, $event)"
                />
                <input
                  v-else
                  :type="typeof p.value === 'number' ? 'number' : 'text'"
                  :value="readParamValue(node.data, p)"
                  @change="onParamInput(p.name, $event)"
                />
              </div>
            </div>
          </div>

          <div v-if="unpinnedParams.length" class="more-divider">
            <span>更多参数</span>
          </div>

          <div v-if="unpinnedParams.length" class="param-list">
            <div v-for="p in unpinnedParams" :key="p.name" class="param-row" :class="{ stacked: p.multiline }">
              <div class="param-head">
                <span class="param-name">{{ p.name }}</span>
                <button
                  type="button"
                  class="pin-btn"
                  :title="`固定「${p.name}」至节点`"
                  :aria-label="`固定 ${p.name} 至节点`"
                  :aria-pressed="false"
                  @click="onTogglePin(p.name)"
                >
                  <Pin />
                </button>
              </div>
              <div class="param-ctrl">
                <select v-if="p.choices" :value="readParamValue(node.data, p)" @change="onParamInput(p.name, $event)">
                  <option v-for="item in p.choices" :key="item">{{ item }}</option>
                </select>
                <label v-else-if="typeof p.value === 'boolean'" class="bool-row">
                  <input
                    type="checkbox"
                    :checked="!!readParamValue(node.data, p)"
                    @change="onParamInput(p.name, $event)"
                  />
                  <span>{{ readParamValue(node.data, p) ? '开启' : '关闭' }}</span>
                </label>
                <div v-else-if="p.range" class="range-row">
                  <input
                    v-fill
                    type="range"
                    :value="readParamValue(node.data, p)"
                    :min="p.range[0]"
                    :max="p.range[1]"
                    :step="p.range[2]"
                    @input="onParamInput(p.name, $event)"
                  />
                  <output>{{ Number(readParamValue(node.data, p)).toFixed(2) }}</output>
                </div>
                <textarea
                  v-else-if="p.multiline"
                  rows="3"
                  :value="String(readParamValue(node.data, p))"
                  placeholder="输入补充内容…"
                  @input="onParamInput(p.name, $event)"
                />
                <input
                  v-else
                  :type="typeof p.value === 'number' ? 'number' : 'text'"
                  :value="readParamValue(node.data, p)"
                  @change="onParamInput(p.name, $event)"
                />
              </div>
            </div>
          </div>

          <div v-if="canCompareInLab" class="lab-action">
            <button type="button" class="outline full" @click="onSendToLab">
              <FlaskConical class="sm" />
              携带至 Lab 实验对比
            </button>
          </div>
        </section>

        <!-- Responsibility 3: Last Run Input / Output Data Inspection -->
        <section class="section">
          <div class="section-head">
            <span class="section-label">上次运行数据</span>
            <span class="io-meta">{{ lastLog ? `${lastLog.ms} ms` : '模拟快照' }}</span>
          </div>
          <div class="io-row">
            <span class="io-key">输入</span>
            <span class="io-val">{{ ioSummary.inputs }}</span>
          </div>
          <div class="io-row">
            <span class="io-key">输出</span>
            <span class="io-val">{{ ioSummary.outputs }}</span>
          </div>
          <pre class="io-output">{{ lastOutputPreview }}</pre>
        </section>
      </template>

      <!-- 2. SINGLE EDGE CONTEXT -->
      <template v-else-if="edge">
        <section class="section">
          <div class="io-row">
            <span class="io-key">起点</span>
            <span class="io-val">{{ edge.sourceTitle }} · {{ edge.sourcePortName }}</span>
          </div>
          <div class="io-row">
            <span class="io-key">终点</span>
            <span class="io-val">{{ edge.targetTitle }} · {{ edge.targetPortName }}</span>
          </div>
          <div class="io-row">
            <span class="io-key">类型</span>
            <span class="io-val type-chip">
              <i class="wire-dot" :style="{ background: colors[edge.socketType] }" />
              <code>{{ edge.socketType }}</code>
            </span>
          </div>
        </section>

        <section class="section">
          <button type="button" class="outline danger full" @click="emit('removeEdge', edge.id)">
            <Trash2 class="sm" />
            断开此连线
          </button>
        </section>
      </template>

      <!-- 3. FRAME CONTEXT -->
      <template v-else-if="frame">
        <section class="section">
          <div class="field-stack">
            <label class="field-label" for="studio-inspector-frame-name">分组名称</label>
            <input
              id="studio-inspector-frame-name"
              type="text"
              :value="frame.name"
              @change="emit('updateFrame', frame.id, { name: ($event.target as HTMLInputElement).value.trim() || frame.name })"
            />
          </div>

          <div class="field-stack" style="margin-top: 12px">
            <span class="field-label">分组色调</span>
            <div class="swatch-row">
              <button
                v-for="c in frameColors"
                :key="c.id"
                type="button"
                class="frame-swatch"
                :class="[c.id, { active: frame.color === c.id }]"
                :title="c.label"
                :aria-label="c.label"
                @click="emit('updateFrame', frame.id, { color: c.id })"
              />
            </div>
          </div>
        </section>

        <section class="section">
          <div class="section-head">
            <span class="section-label">成员节点</span>
            <span class="io-meta">{{ frameMembers.length }}</span>
          </div>
          <div class="member-list">
            <button
              v-for="m in frameMembers"
              :key="m.id"
              type="button"
              class="member-item"
              @click="emit('selectNode', m.id)"
            >
              <span>{{ m.data.title }}</span>
              <code>{{ m.data.kind }}</code>
            </button>
          </div>
        </section>

        <section class="section">
          <button type="button" class="outline full" @click="emit('removeFrame', frame.id)">
            解散此分组
          </button>
        </section>
      </template>

      <!-- 4. MULTI-SELECT CONTEXT -->
      <template v-else-if="selectedCount > 1">
        <section class="section">
          <span class="section-label">批量整理</span>
          <div class="batch-grid">
            <button type="button" class="outline" @click="emit('command', 'alignX')">
              <AlignStartVertical class="sm" />
              左对齐
            </button>
            <button type="button" class="outline" @click="emit('command', 'alignY')">
              <AlignStartHorizontal class="sm" />
              顶部对齐
            </button>
            <button type="button" class="outline" @click="emit('command', 'spread')">
              <SlidersHorizontal class="sm" />
              水平分布
            </button>
            <button type="button" class="outline" @click="emit('command', 'frame')">
              <Group class="sm" />
              加入分组
            </button>
            <button type="button" class="outline full-span" @click="emit('command', 'group')">
              <Box class="sm" />
              封装为子图
            </button>
          </div>
        </section>
      </template>

      <!-- 5. EMPTY SELECTION: WORKFLOW OVERVIEW -->
      <template v-else>
        <section class="section">
          <div class="io-row">
            <span class="io-key">工作流</span>
            <span class="io-val strong">{{ graphNames[graphId] }}</span>
          </div>
          <div class="io-row">
            <span class="io-key">规模</span>
            <span class="io-val">{{ nodeCount }} 节点 · {{ edgeCount }} 连线 · {{ frameCount }} 分组</span>
          </div>
        </section>

        <section class="section action-stack">
          <button type="button" class="outline full" @click="emit('openPlugins')">
            <Blocks class="sm" />
            插件与事件调度
          </button>
          <button type="button" class="outline full" @click="resetStudioLayout('graph')">
            <RotateCcw class="sm" />
            恢复画布默认布局
          </button>
        </section>
      </template>
    </div>
  </aside>
</template>

<style scoped>
.inspector {
  position: absolute;
  top: 14px;
  right: 14px;
  bottom: 14px;
  z-index: var(--z-inspector, 48);
  display: flex;
  flex-direction: column;
  background: var(--panel);
  border: 1px solid var(--border-float, var(--stroke));
  border-radius: var(--radius-lg, 16px);
  box-shadow: var(--shadow-float, var(--float));
  overflow: hidden;
  min-width: 280px;
  max-width: 460px;
}

.inspector.embedded {
  top: 80px;
  right: 16px;
  bottom: 16px;
}

.inspector-resize {
  position: absolute;
  top: 12px;
  bottom: 12px;
  left: -3px;
  width: 7px;
  cursor: ew-resize;
  z-index: 2;
}

.inspector-resize:hover::after {
  content: '';
  position: absolute;
  top: 50%;
  left: 3px;
  width: 2px;
  height: 36px;
  transform: translateY(-50%);
  border-radius: 2px;
  background: var(--focus);
}

.inspector-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px 12px 16px;
  border-bottom: 1px solid var(--line);
  flex: none;
}

.inspector-title {
  font-family: var(--font-heading);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}

.close-btn {
  width: 28px;
  height: 28px;
  color: var(--muted);
}

.inspector-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.section {
  padding: 14px 16px;
  border-bottom: 1px solid var(--line);
}

.section:last-child {
  border-bottom: 0;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.section-label {
  font-size: 12px;
  font-weight: 500;
  color: var(--muted);
}

.section-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.text-link {
  height: auto;
  padding: 2px 4px;
  font-size: 12px;
  font-weight: 400;
  color: var(--muted);
}

.text-link:hover:enabled {
  background: transparent;
  color: var(--accent);
}

.field-stack {
  display: grid;
  gap: 6px;
}

.field-label {
  font-size: 12px;
  color: var(--muted);
}

.meta-line {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-top: 8px;
  line-height: 1.5;
}

.kind-code {
  font-size: 12px;
  color: var(--muted);
  flex: none;
}

.meta-desc {
  font-size: 12.5px;
  color: var(--muted);
}

.param-list {
  display: grid;
  gap: 10px;
}

.param-row {
  display: grid;
  gap: 4px;
}

.param-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  min-height: 22px;
}

.param-name {
  font-size: 13px;
  color: var(--text);
}

/* Restrained Pin UI: reserved 22px slot, zero background frame, hidden at rest when unpinned, low-contrast upright when pinned */
.pin-btn {
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--muted);
  opacity: 0;
  transform: rotate(45deg);
  transition:
    opacity 135ms ease,
    color 135ms ease,
    transform 185ms cubic-bezier(0.22, 1.18, 0.36, 1);
}

.param-row:hover .pin-btn,
.pin-btn:focus-visible {
  opacity: 0.58;
}

.pin-btn:hover:enabled {
  background: transparent;
  color: var(--accent);
  opacity: 1;
}

.pin-btn.pinned {
  opacity: 0.36;
  transform: rotate(0deg);
  color: var(--muted);
}

.param-row:hover .pin-btn.pinned,
.pin-btn.pinned:hover:enabled {
  opacity: 1;
  color: var(--accent);
}

.pin-btn svg {
  width: 13.5px;
  height: 13.5px;
  stroke-width: 1.75;
}

.param-ctrl {
  display: flex;
  align-items: center;
  width: 100%;
}

.param-ctrl > input:not([type='checkbox'], [type='range']),
.param-ctrl > select,
.param-ctrl > textarea {
  width: 100%;
  font-size: 13px;
}

.param-ctrl > textarea {
  min-height: 64px;
  max-height: 140px;
  line-height: 1.55;
}

.range-row {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
}

.range-row input[type='range'] {
  flex: 1;
  min-width: 0;
}

.range-row output {
  min-width: 38px;
  text-align: right;
  font-size: 12.5px;
  color: var(--text);
}

.bool-row {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text);
  cursor: pointer;
}

.more-divider {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 14px 0 10px;
  font-size: 12px;
  color: var(--muted);
}

.more-divider::after {
  content: '';
  flex: 1;
  height: 1px;
  background: var(--line);
}

.lab-action {
  margin-top: 14px;
}

.io-meta {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
}

.io-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 4px 0;
  font-size: 13px;
}

.io-key {
  color: var(--muted);
  flex: none;
}

.io-val {
  color: var(--text);
  text-align: right;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}

.io-val.strong {
  font-weight: 500;
  color: var(--ink);
}

.io-output {
  margin: 10px 0 0;
  padding: 10px 12px;
  border-radius: var(--radius-sm, 8px);
  background: var(--field);
  color: var(--ink);
  font-size: 12.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 180px;
  overflow-y: auto;
}

.type-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.wire-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: none;
}

.swatch-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.frame-swatch {
  width: 24px;
  height: 24px;
  padding: 0;
  border-radius: 6px;
  background: var(--tint);
  border: 1.5px solid color-mix(in srgb, var(--tone) 35%, transparent);
}

.frame-swatch.active {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--focus) 28%, transparent);
}

.member-list {
  display: grid;
  gap: 2px;
}

.member-item {
  width: 100%;
  height: 30px;
  justify-content: space-between;
  padding: 0 8px;
  font-size: 13px;
  font-weight: 400;
}

.member-item code {
  font-size: 11.5px;
  color: var(--muted);
}

.batch-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin-top: 10px;
}

.full-span {
  grid-column: 1 / -1;
}

.action-stack {
  display: grid;
  gap: 8px;
}

.full {
  width: 100%;
}

.danger {
  color: var(--bad);
}

.danger:hover:enabled {
  background: color-mix(in srgb, var(--bad) 10%, transparent);
  color: var(--bad);
}
</style>
