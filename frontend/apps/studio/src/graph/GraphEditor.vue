<script setup lang="ts">
import { ref, computed, nextTick, watch } from 'vue'
import { VueFlow } from '@vue-flow/core'
import { LContextMenu, LPopover, type ContextMenuItem } from '@lunia/ui'
import {
  Play,
  Pause,
  Square,
  Save,
  FolderOpen,
  ChevronDown,
  ChevronRight,
  Undo2,
  Redo2,
  Plus,
  Search,
  LayoutDashboard,
  MousePointer2,
  Hand,
  BoxSelect,
  Scissors,
  Waypoints,
  Maximize,
  Minus,
  Map,
  Workflow,
  Magnet,
  Blocks,
  Terminal,
  StepForward,
  X,
  Command,
  FlaskConical,
  MoreHorizontal,
  PanelRight,
  Keyboard,
  RotateCcw,
  Scan,
} from 'lucide-vue-next'
import { graphId, graphNames, notify, openKeys, openWorkspace, studioEmbedded, workspace } from '../stores/studio'
import { effectiveLeftTucked, focusLevel, graphCanvasReady, resetStudioLayout, studioLayout } from '../stores/layout'
import { registerActiveGraphBridge, unregisterActiveGraphBridge, type ActiveGraphBridge } from '../stores/graphSession'
import { experimentGraph, experimentSourceNodeId } from '../stores/experiment'
import { hasCustomNodeDisplay, resetNodeDisplay, unpinParam } from '../stores/nodeDisplay'
import { useWorkspaceLifecycle } from '../composables/useLifecycle'
import { handlers, keys, type Cmd } from '../commands/keyboard'
import { catalog, defaultPinnedParams } from '../domain/catalog'
import { port } from '../domain/edits'
import { useDocument } from './useDocument'
import { useGestures } from './useGestures'
import { useTrace } from './useTrace'
import StudioNode from './StudioNode.vue'
import Cable from './Cable.vue'
import LooseCable from './LooseCable.vue'
import PlacementPreview from './PlacementPreview.vue'
import GraphPaper from './GraphPaper.vue'
import { computeFrameRects } from './frameBounds'
import GraphInspector from './GraphInspector.vue'
import NavigatorMap from './NavigatorMap.vue'
import NodeMenu from './NodeMenu.vue'
import NewGraph from './NewGraph.vue'
import Plugins from './Plugins.vue'
import './nodes.css'

const area = ref<HTMLElement>()
const doc = useDocument()
const { flow, selected, used, frames, parents, renaming, undo, redo, dirty } = doc
const { viewport, nodes, edges } = flow
const hoverNode = ref('')
const lit = computed(() => new Set(hoverNode.value ? [hoverNode.value] : selected.value))
const gest = useGestures(doc, area)
const { menu, rect, boxHits, plot, tool, pan, grab, pending, placement, choice } = gest
const { run, stop, current, state, visible, logs } = useTrace(doc)
const running = computed(() => state.value === 'running' || state.value === 'paused')
const newGraph = ref(false)
const plugins = ref(false)
const moreOpen = ref(false)
const selectedFrameId = ref<string>()

const showMap = computed({
  get: () => studioLayout.graphShowMap,
  set: (v: boolean) => {
    studioLayout.graphShowMap = v
  },
})
const snap = computed({
  get: () => studioLayout.graphSnap,
  set: (v: boolean) => {
    studioLayout.graphSnap = v
  },
})
const inspectorOpen = computed({
  get: () => studioLayout.graphInspectorOpen && focusLevel.value === 0,
  set: (v: boolean) => {
    studioLayout.graphInspectorOpen = v
  },
})

const inspectorRightOffset = computed(() =>
  inspectorOpen.value ? studioLayout.graphInspectorWidth + 32 : 18,
)

// Selection contexts for pure subtracted right Inspector
const selectedNodeView = computed(() => {
  if (selected.value.length !== 1) return undefined
  const n = nodes.value.find((item) => item.id === selected.value[0])
  return n ? { id: n.id, data: n.data } : undefined
})

const selectedEdgeView = computed(() => {
  if (selected.value.length > 0) return undefined
  const selectedEdges = edges.value.filter((e) => e.selected)
  if (selectedEdges.length !== 1) return undefined
  const e = selectedEdges[0]
  const g = doc.snapshot().g
  const srcNode = nodes.value.find((n) => n.id === e.source)
  const dstNode = nodes.value.find((n) => n.id === e.target)
  const srcPort = e.sourceHandle ? port(g, e.source, e.sourceHandle) : undefined
  const dstPort = e.targetHandle ? port(g, e.target, e.targetHandle) : undefined
  return {
    id: e.id,
    source: e.source,
    target: e.target,
    sourceHandle: e.sourceHandle,
    targetHandle: e.targetHandle,
    sourceTitle: srcNode?.data.title ?? e.source,
    targetTitle: dstNode?.data.title ?? e.target,
    sourcePortName: srcPort?.name ?? '输出',
    targetPortName: dstPort?.name ?? '输入',
    socketType: srcPort?.type ?? dstPort?.type ?? 'any',
  }
})

const selectedFrame = computed(() => {
  if (selected.value.length > 0 || selectedEdgeView.value || !selectedFrameId.value) return undefined
  return frames.value.find((f) => f.id === selectedFrameId.value)
})

const selectedFrameMembers = computed(() => {
  if (!selectedFrame.value) return []
  return nodes.value
    .filter((n) => n.data.frame === selectedFrame.value!.id)
    .map((n) => ({ id: n.id, data: n.data }))
})

const frameRects = computed(() => computeFrameRects(frames.value, nodes.value))

const selectedNodeLastLog = computed(() => {
  const id = selectedNodeView.value?.id
  if (!id) return undefined
  return [...logs.value].reverse().find((l) => l.id === id)
})

watch(
  () => selected.value.length,
  (len) => {
    if (len > 0) selectedFrameId.value = undefined
  },
)

// Shared LContextMenu for P3 inline parameter right-click inside canvas nodes
const paramMenu = ref<{ open: boolean; x: number; y: number; nodeId: string; paramKey: string }>({
  open: false,
  x: 0,
  y: 0,
  nodeId: '',
  paramKey: '',
})

const paramMenuItems = computed<ContextMenuItem[]>(() => {
  const { nodeId, paramKey } = paramMenu.value
  const node = nodes.value.find((n) => n.id === nodeId)
  if (!node) return []
  const def = catalog[node.data.kind]
  const setting = def?.params.find((p) => p.name === paramKey)
  if (!def || !setting) return []
  const allKeys = def.params.map((p) => p.name)
  const defaults = defaultPinnedParams(def)
  const customized = hasCustomNodeDisplay(graphId.value, nodeId)
  return [
    {
      id: 'unpin',
      label: `取消固定「${paramKey}」`,
      run: () => {
        unpinParam(graphId.value, nodeId, paramKey, allKeys, defaults)
      },
    },
    {
      id: 'reset-value',
      label: '重置为默认值',
      run: () => {
        doc.edit(nodeId, paramKey, setting.value)
        notify(`已重置「${paramKey}」为默认值`)
      },
    },
    {
      id: 'open-inspector',
      label: '在属性栏编辑',
      shortcut: 'I',
      run: () => {
        doc.select([nodeId])
        studioLayout.graphInspectorOpen = true
      },
    },
    {
      id: 'reset-display',
      label: '恢复该节点默认展示',
      dividerBefore: true,
      disabled: !customized,
      run: () => {
        resetNodeDisplay(graphId.value, nodeId)
        notify('已恢复该节点默认展示')
      },
    },
  ]
})

function openParamContext(payload: { nodeId: string; paramKey: string; x: number; y: number }) {
  if (placement.value || grab.value || plot.value || gest.justCancelled()) return
  menu.value = undefined
  paramMenu.value = { open: true, ...payload }
}

function onInspectNode(id: string) {
  selectedFrameId.value = undefined
  doc.select([id])
  studioLayout.graphInspectorOpen = true
}

function onSelectFrame(frameId: string) {
  doc.select([])
  selectedFrameId.value = frameId
  studioLayout.graphInspectorOpen = true
}

function onSelectNodeFromInspector(id: string) {
  selectedFrameId.value = undefined
  doc.select([id])
  void doc.fit(true)
}

function onSendNodeToLab(nodeId: string) {
  experimentGraph.value = doc.root()
  experimentSourceNodeId.value = nodeId
}

const tools = [
  ['cursor', MousePointer2, '选择'],
  ['pan', Hand, '平移'],
  ['box', BoxSelect, '两点框选  B'],
  ['cut', Scissors, '切断连线'],
  ['relay', Waypoints, '创建中继'],
] as const
const lists: Record<string, Cmd[]> = {
  视图: ['fit', 'focus', 'actual', 'map', 'zoomIn', 'zoomOut'],
  选择: ['all', 'none', 'box', 'up', 'down'],
  节点: [
    'pie',
    'search',
    'inspector',
    'preview',
    'rename',
    'duplicate',
    'group',
    'unpack',
    'enter',
    'frame',
    'unframe',
    'fold',
    'unused',
    'mute',
    'swap',
    'cut',
    'remove',
  ],
  调试: ['run', 'single', 'debug', 'pause', 'stop', 'break', 'step', 'into'],
}
let initial = true
function markCanvasSettled() {
  void doc.applyInitialView().finally(() => {
    requestAnimationFrame(() => {
      graphCanvasReady.value = true
    })
  })
}
function init() {
  if (initial) {
    initial = false
    nextTick(() => requestAnimationFrame(markCanvasSettled))
  }
}
function center() {
  return { x: innerWidth / 2, y: innerHeight / 2 }
}
function drop(e: MouseEvent, items?: Cmd[]) {
  const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
  gest.open(items ? 'list' : 'files', { x: r.left, y: r.bottom + 5 }, items)
}
function execute(cmd: Cmd, e?: KeyboardEvent) {
  doc.settle()
  const last = menu.value
  menu.value = undefined
  paramMenu.value.open = false
  switch (cmd) {
    case 'keys':
      openKeys.value = true
      break
    case 'cancel':
      gest.cancel()
      break
    case 'plugins':
      plugins.value = true
      break
    case 'box':
      tool.value = 'box'
      break
    case 'move':
      gest.beginMove()
      break
    case 'map':
      showMap.value = !showMap.value
      break
    case 'inspector':
      studioLayout.graphInspectorOpen = !studioLayout.graphInspectorOpen
      break
    case 'toolbox':
      studioLayout.graphShowToolbox = !studioLayout.graphShowToolbox
      break
    case 'view':
    case 'edit':
    case 'pie':
    case 'search':
    case 'palette':
      gest.open(cmd, last?.kind === 'context' ? last.point : e ? undefined : center(), undefined, e?.code)
      break
    case 'run':
    case 'single':
    case 'pause':
    case 'debug':
    case 'step':
    case 'stop':
      run(cmd)
      break
    case 'into':
      doc.enter()
      nextTick(() => run('step'))
      break
    case 'remove':
      if (!selected.value.length && !edges.value.some((e) => e.selected)) return
      for (const n of nodes.value) if (n.selected) n.class = 'leaving'
      for (const edge of edges.value)
        if (edge.selected || selected.value.includes(edge.source) || selected.value.includes(edge.target))
          edge.class = 'leaving'
      {
        const toRemove = nodes.value.filter((n) => n.selected)
        const links = edges.value.filter((e) => e.selected)
        setTimeout(() => {
          const ids = toRemove.filter((n) => flow.findNode(n.id) === n).map((n) => n.id)
          const edgeIds = links.filter((e) => flow.findEdge(e.id) === e).map((e) => e.id)
          if (!ids.length && !edgeIds.length) return
          const { g } = doc.snapshot()
          g.nodes = g.nodes.filter((n) => !ids.includes(n.id))
          g.edges = g.edges.filter(
            (e) => !ids.includes(e.source) && !ids.includes(e.target) && !edgeIds.includes(e.id),
          )
          doc.commit(
            g,
            selected.value.filter((id) => !ids.includes(id)),
          )
        }, 120)
      }
      break
    default:
      doc.action(cmd)
  }
}
function nodeCommand(id: string, cmd: Cmd) {
  doc.select([id])
  execute(cmd)
}
function switchDoc(id: number) {
  menu.value = undefined
  if (id === graphNames.length) {
    newGraph.value = true
    return
  }
  newGraph.value = false
  selectedFrameId.value = undefined
  stop()
  visible.value = false
  doc.switchGraph(id)
}
watch(graphId, (nextId, prevId) => {
  if (nextId !== prevId && nextId >= 0 && nextId < graphNames.length) {
    selectedFrameId.value = undefined
    stop()
    visible.value = false
    doc.switchGraph(nextId)
  }
})
const graphBridge: ActiveGraphBridge = {
  getGraphId: () => graphId.value,
  isDirty: () => dirty.value.has(graphId.value),
  save: () => doc.save(),
  discard: () => {
    const clean = doc.discard()
    experimentGraph.value = clean
  },
}

useWorkspaceLifecycle(
  () => {
    registerActiveGraphBridge(graphBridge)
    if (initial && nodes.value.length === 0) {
      initial = false
      nextTick(markCanvasSettled)
    } else if (!initial) {
      graphCanvasReady.value = true
    }
    handlers.graph = (cmd, e) => {
      if (paramMenu.value.open) {
        if (cmd === 'cancel') paramMenu.value.open = false
        return !!cmd
      }
      if (newGraph.value) {
        if (cmd === 'cancel') newGraph.value = false
        return !!cmd
      }
      if (plugins.value) {
        if (cmd === 'cancel') plugins.value = false
        return !!cmd
      }
      if (menu.value) return !!cmd
      if (choice.value.length) {
        if (cmd === 'cancel') gest.cancel()
        return !!cmd
      }
      if (placement.value) {
        if (cmd === 'cancel') gest.cancel()
        else if (cmd === 'zoomIn' || cmd === 'zoomOut' || cmd === 'actual') doc.action(cmd)
        return !!cmd
      }
      if (grab.value) {
        if (e.code === 'KeyX' || e.code === 'KeyY')
          grab.value = { ...grab.value, axis: e.code === 'KeyX' ? 'x' : 'y' }
        else if (e.code === 'Enter') gest.finishMove()
        else if (cmd === 'cancel') gest.cancel()
        return true
      }
      if (!cmd) return false
      execute(cmd, e)
      return true
    }
  },
  () => {
    graphCanvasReady.value = false
    unregisterActiveGraphBridge(graphBridge)
    hoverNode.value = ''
    paramMenu.value.open = false
    const persisted = doc.persistSession()
    if (persisted) experimentGraph.value = persisted
    handlers.graph = undefined
  },
)
</script>
<template>
  <div class="page studio-scope" :class="{ 'is-embedded': studioEmbedded, 'is-tucked': studioLayout.leftTucked || focusLevel >= 1 }">
    <!-- Unified Top Floating Toolbar (Embedded: 7 calm controls + More popover; Standalone: Save + Run) -->
    <Teleport v-if="workspace === 'graph'" to="#primary">
      <template v-if="studioEmbedded">
        <button class="file" @click="drop($event)">
          <FolderOpen />
          <strong>{{ graphNames[graphId] }}</strong>
          <ChevronDown class="sm" />
        </button>
        <button v-if="parents.length" @click="doc.enter(undefined, true)" title="返回上层">
          <ChevronRight class="sm" />
          {{ parents.at(-1)?.name }} ↰
        </button>
        <span class="divider" />
        <button class="icon" title="撤销  Ctrl+Z" :disabled="!undo.length" @click="execute('undo')"><Undo2 /></button>
        <button class="icon" title="重做  Ctrl+Shift+Z" :disabled="!redo.length" @click="execute('redo')"><Redo2 /></button>
        <button class="icon" title="自动布局  Shift+L" @click="execute('arrange')"><LayoutDashboard /></button>
        <span class="divider" />
      </template>

      <button class="wide" :title="'保存草稿  ' + keys.save" @click="doc.save">
        <Save />
        保存
      </button>
      <button class="primary" @click="execute(running ? 'pause' : 'run')">
        <Pause v-if="state === 'running'" />
        <Play v-else fill="currentColor" />
        {{ state === 'running' ? '暂停' : state === 'paused' ? '继续' : '运行实验' }}
      </button>

      <template v-if="studioEmbedded">
        <span class="divider" />
        <button
          :class="{ on: inspectorOpen }"
          title="属性面板  I"
          aria-label="属性面板"
          :aria-pressed="inspectorOpen"
          @click="execute('inspector')"
        >
          <PanelRight class="sm" />
          属性
        </button>

        <LPopover v-model:open="moreOpen" side="bottom" align="end" width-class="w-52">
          <template #trigger>
            <button class="icon" title="更多工具" aria-label="更多工具">
              <MoreHorizontal class="sm" />
            </button>
          </template>
          <div class="studio-scope more-menu">
            <button
              type="button"
              :class="{ on: snap }"
              @click="
                () => {
                  snap = !snap
                  moreOpen = false
                }
              "
            >
              <Magnet class="sm" />
              <span>网格吸附</span>
              <small class="more-meta">{{ snap ? '已开' : '关闭' }}</small>
            </button>
            <button
              type="button"
              @click="
                () => {
                  plugins = true
                  moreOpen = false
                }
              "
            >
              <Blocks class="sm" />
              <span>插件与事件调度</span>
            </button>
            <button
              type="button"
              :class="{ on: visible }"
              @click="
                () => {
                  visible = !visible
                  moreOpen = false
                }
              "
            >
              <Terminal class="sm" />
              <span>运行轨迹</span>
              <small class="more-meta">{{ visible ? '已开' : '隐藏' }}</small>
            </button>
            <button
              type="button"
              :class="{ on: studioLayout.graphShowToolbox }"
              @click="
                () => {
                  execute('toolbox')
                  moreOpen = false
                }
              "
            >
              <MousePointer2 class="sm" />
              <span>画布工具栏</span>
              <small class="more-meta">T</small>
            </button>
            <hr />
            <button
              type="button"
              @click="
                () => {
                  openKeys = true
                  moreOpen = false
                }
              "
            >
              <Keyboard class="sm" />
              <span>快捷键设置</span>
              <small class="more-meta">F1</small>
            </button>
            <button
              type="button"
              @click="
                () => {
                  resetStudioLayout('graph')
                  moreOpen = false
                  notify('已恢复画布默认布局')
                }
              "
            >
              <RotateCcw class="sm" />
              <span>恢复默认布局</span>
            </button>
          </div>
        </LPopover>
      </template>
    </Teleport>

    <!-- Modified T2 Floating Canvas Toolbar (Embedded: directly below Left Nav; D1 = 214px card, D2 = 44px rail; T toggles) -->
    <Teleport v-if="studioEmbedded && workspace === 'graph'" to="#studio-left-dock">
      <div
        v-if="studioLayout.graphShowToolbox && focusLevel === 0"
        class="t2-toolbox"
        :class="{ rail: effectiveLeftTucked }"
        role="toolbar"
        aria-label="画布工具栏"
      >
        <button class="t2-add" title="添加节点 · Node Pie (N)" @click="execute('pie')">
          <Plus class="sm" />
          <span v-if="!effectiveLeftTucked">添加节点</span>
        </button>
        <button
          class="t2-search"
          :class="{ icon: effectiveLeftTucked }"
          title="搜索节点  Shift+A"
          @click="execute('search')"
        >
          <Search class="sm" />
        </button>
        <div class="t2-sep" />
        <div class="t2-tools">
          <button
            v-for="[key, icon, label] in tools"
            :key="key"
            class="icon"
            :title="label"
            :class="{ on: tool === key }"
            @click="
              () => {
                gest.cancel()
                tool = key
              }
            "
          >
            <component :is="icon" />
          </button>
        </div>
      </div>
    </Teleport>

    <!-- Standalone Mode Tools Bar (Preserves 100% compatibility with standalone apps/studio & tests/browser.mjs) -->
    <div v-if="!studioEmbedded" class="tools">
      <button class="file" @click="drop($event)">
        <FolderOpen />
        <strong>{{ graphNames[graphId] }}</strong>
        <ChevronDown class="sm" />
      </button>
      <button v-if="parents.length" @click="doc.enter(undefined, true)" title="返回上层">
        <ChevronRight class="sm" />
        {{ parents.at(-1)?.name }} ↰
      </button>
      <span class="divider" />
      <button v-for="(items, label) in lists" :key="label" @click="drop($event, items)">
        {{ label }}
        <ChevronDown class="sm" />
      </button>
      <span class="divider" />
      <button class="icon" title="撤销" :disabled="!undo.length" @click="execute('undo')"><Undo2 /></button>
      <button class="icon" title="重做" :disabled="!redo.length" @click="execute('redo')"><Redo2 /></button>
      <div class="grow" />
      <button class="wide" @click="execute('palette')">
        <Command class="sm" />
        命令
        <kbd>{{ keys.palette }}</kbd>
      </button>
      <button class="icon" :class="{ on: snap }" title="网格吸附" @click="snap = !snap"><Magnet /></button>
      <button title="自动整理  Shift+L" @click="execute('arrange')">
        <LayoutDashboard />
        自动布局
      </button>
      <span class="divider" />
      <button :class="{ on: inspectorOpen }" title="属性面板  I" @click="execute('inspector')">
        <PanelRight class="sm" />
        属性
      </button>
      <button @click="plugins = true">
        <Blocks />
        插件管理
      </button>
    </div>

    <div
      ref="area"
      class="stage"
      tabindex="-1"
      :class="{
        cross: !!placement || tool !== 'cursor',
        placing: !!placement,
        pan: pan || tool === 'pan',
        wiring: !!(pending || menu?.pending),
      }"
      @contextmenu.prevent
    >
      <div class="empty-canvas" v-if="!nodes.length">
        <Workflow />
        <h2>添加第一个节点</h2>
        <p>{{ keys.pie }} 节点轮盘　·　{{ keys.search }} 搜索</p>
      </div>
      <GraphPaper :frames="frames" :selected-frame-id="selectedFrame?.id" />
      <div
        class="viewport"
        @mousedown.capture="gest.start"
        @wheel.capture="doc.settle"
        @click.capture="gest.click"
      >
        <PlacementPreview v-if="placement" :draft="placement" />
        <VueFlow
          id="editor"
          :min-zoom="0.08"
          :max-zoom="3"
          :pan-on-drag="false"
          :pan-activation-key-code="null"
          :snap-to-grid="snap"
          :snap-grid="[22, 22]"
          :selection-key-code="null"
          multi-selection-key-code="Shift"
          :delete-key-code="null"
          :zoom-on-double-click="false"
          :disable-keyboard-a11y="true"
          :connect-on-click="false"
          :connection-radius="Math.min(36, 22 / viewport.zoom)"
          @node-mouse-enter="hoverNode = $event.node.id"
          @node-mouse-leave="hoverNode = ''"
          @pane-click="selectedFrameId = undefined"
          :is-valid-connection="doc.validConnection"
          @connect-start="gest.connectStart"
          @connect="gest.connect"
          @connect-end="gest.connectEnd"
          @node-drag-start="gest.dragStart"
          @node-drag-stop="gest.dragStop"
          @nodes-initialized="init"
          @viewport-change-end="doc.recordViewport"
        >
          <template #node-studio="{ id, data }">
            <StudioNode
              v-bind="{ id, data }"
              :boxed="boxHits.has(id)"
              :used="used[id]"
              :current="current === id"
              :connecting="pending || menu?.pending"
              :renaming="renaming === id"
              @command="nodeCommand(id, $event as Cmd)"
              @rename="doc.rename"
              @edit="(k, v) => doc.edit(id, k, v)"
              @enter="doc.enter(id)"
              @inspect="onInspectNode"
              @param-context="openParamContext"
            />
          </template>
          <template #edge-cable="p">
            <Cable v-bind="p" :highlighted="!pending && (lit.has(p.source) || lit.has(p.target))" />
          </template>
          <template #connection-line="line">
            <LooseCable v-if="pending" :line="{ ...line }" :start="pending" />
          </template>
        </VueFlow>
        <!-- Clickable Frame Labels Layer (pointer-events only on compact title pill, zero interference with pane/nodes) -->
        <div
          v-if="frameRects.length"
          class="frame-labels-layer"
          :style="{
            transform: 'translate(' + viewport.x + 'px,' + viewport.y + 'px) scale(' + viewport.zoom + ')',
            transformOrigin: '0 0',
          }"
        >
          <button
            v-for="f in frameRects"
            :key="f.id"
            type="button"
            class="frame-label nodrag row"
            :class="[f.color, { selected: selectedFrame?.id === f.id }]"
            :style="{ transform: 'translate(' + f.x + 'px,' + f.y + 'px)' }"
            :title="`选中分组「${f.name}」`"
            @mousedown.stop
            @click.stop="onSelectFrame(f.id)"
          >
            <Scan class="sm" />
            <span>{{ f.name }}</span>
          </button>
        </div>
      </div>
      <svg v-if="rect" class="selection-layer">
        <rect
          rx="5"
          v-if="plot?.kind === 'box'"
          :x="Math.min(rect.x, rect.x2)"
          :y="Math.min(rect.y, rect.y2)"
          :width="Math.abs(rect.x2 - rect.x)"
          :height="Math.abs(rect.y2 - rect.y)"
          :stroke-dasharray="rect.x2 < rect.x ? '6 4' : ''"
          fill="var(--accent)"
          fill-opacity=".085"
          stroke="var(--accent)"
        />
        <line
          v-else
          v-bind="rect"
          :x1="rect.x"
          :y1="rect.y"
          :stroke="plot?.kind === 'cut' ? 'var(--bad)' : 'var(--accent)'"
          stroke-width="2"
        />
      </svg>

      <!-- Standalone Toolbox (Preserved for standalone apps/studio) -->
      <div v-if="!studioEmbedded && focusLevel < 2 && studioLayout.graphShowToolbox" class="dock toolbox">
        <button class="icon add" title="添加节点 · Node Pie" @click="execute('pie')"><Plus /></button>
        <button class="icon" title="搜索节点  Shift+A" @click="execute('search')"><Search /></button>
        <hr />
        <button
          v-for="[key, icon, label] in tools"
          :key="key"
          class="icon"
          :title="label"
          :class="{ on: tool === key }"
          @click="
            () => {
              gest.cancel()
              tool = key
            }
          "
        >
          <component :is="icon" />
        </button>
      </div>

      <!-- Zoom Micro-Bar (Embedded: bottom-right shifting cleanly with Inspector; Standalone: bottom-left) -->
      <div
        v-if="focusLevel < 2"
        class="dock zoom row"
        :class="{ 'zoom-right': studioEmbedded }"
        :style="studioEmbedded ? { right: `${inspectorRightOffset}px` } : undefined"
      >
        <button class="icon" title="缩小" @click="execute('zoomOut')"><Minus /></button>
        <button title="实际大小" @click="execute('actual')">{{ Math.round(viewport.zoom * 100) }}%</button>
        <button class="icon" title="放大" @click="execute('zoomIn')"><Plus /></button>
        <span class="divider" />
        <button class="icon" title="显示全部  Shift+F" @click="execute('fit')"><Maximize /></button>
        <button class="icon" title="导航图" :class="{ on: showMap }" @click="execute('map')"><Map /></button>
      </div>

      <!-- Collapsible Minimap (Dynamically shifts left when Inspector opens; sits above Zoom bar in embedded mode) -->
      <NavigatorMap
        v-if="showMap && focusLevel < 2"
        :offset-right="inspectorRightOffset"
        :offset-bottom="studioEmbedded ? 64 : 18"
      />

      <!-- Pure Subtracted Right Floating Inspector -->
      <Transition name="lunia-fade">
        <GraphInspector
          v-if="inspectorOpen"
          :node="selectedNodeView"
          :edge="selectedEdgeView"
          :frame="selectedFrame"
          :frame-members="selectedFrameMembers"
          :selected-count="selected.length"
          :node-count="nodes.length"
          :edge-count="edges.length"
          :frame-count="frames.length"
          :last-log="selectedNodeLastLog"
          @close="inspectorOpen = false"
          @edit-param="(id, k, v) => doc.edit(id, k, v)"
          @rename-node="doc.renameNode"
          @update-frame="doc.updateFrame"
          @remove-frame="
            (fid) => {
              doc.removeFrame(fid)
              selectedFrameId = undefined
            }
          "
          @select-node="onSelectNodeFromInspector"
          @remove-edge="doc.removeEdgeById"
          @command="execute"
          @open-plugins="plugins = true"
          @send-to-lab="onSendNodeToLab"
        />
      </Transition>

      <!-- E1 On-Demand Bottom-Center Floating Execution Trace (Coexists cleanly with Canvas & Inspector) -->
      <section v-if="visible" class="trace dock" :class="{ 'trace-e1': studioEmbedded }">
        <div class="row">
          <Terminal />
          <strong>运行轨迹</strong>
          <small>模拟 · {{ logs.length }} 步</small>
          <div class="grow" />
          <button class="icon" title="单步执行" @click="run('step')"><StepForward /></button>
          <button class="icon" title="停止" @click="stop"><Square /></button>
          <button @click="openWorkspace('lab')">
            <FlaskConical />
            在 Lab 对比
          </button>
          <button class="icon" @click="visible = false"><X /></button>
        </div>
        <button
          v-for="l in [...logs].reverse()"
          :key="l.id"
          class="entry"
          @click="
            () => {
              doc.select([l.id])
              doc.fit(true)
            }
          "
        >
          <strong>{{ l.title }}</strong>
          <span class="grow">{{ l.text }}</span>
          <small>{{ l.ms }} ms</small>
        </button>
      </section>

      <div v-if="choice.length" class="overlay" @click.self="gest.cancel">
        <div class="dialog lazy">
          <h2>选择兼容连接</h2>
          <button
            v-for="w in choice"
            :key="w.id"
            @click="
              () => {
                doc.connect(w)
                choice = []
              }
            "
          >
            {{ port(doc.snapshot().g, w.source, w.sourceHandle)?.name }} →
            {{ port(doc.snapshot().g, w.target, w.targetHandle)?.name }}
          </button>
        </div>
      </div>
      <NodeMenu
        v-if="menu"
        :menu="menu"
        :files="[...graphNames, '＋ 新建或导入…']"
        @file="switchDoc"
        @close="menu = undefined"
        @command="execute"
        @create="gest.create"
      />
      <LContextMenu
        v-model:open="paramMenu.open"
        :x="paramMenu.x"
        :y="paramMenu.y"
        :items="paramMenuItems"
      />
    </div>

    <footer v-if="!studioEmbedded">
      <button class="small" @click="visible = !visible">
        <Terminal />
        运行轨迹
        <ChevronDown class="sm" />
      </button>
      <span class="divider" />
      <span class="row">
        <Workflow />
        {{ nodes.length }} 节点　{{ edges.length }} 连线
      </span>
      <span v-if="rect && plot?.kind === 'box'" class="accent">
        {{ rect.x2 < rect.x ? '相交' : '包含' }} {{ boxHits.size }} 个节点
      </span>
      <span v-else-if="selected.length">已选 {{ selected.length }}</span>
      <strong v-if="placement" class="accent">
        放置「{{ placement.node.data.title }}」　左键确认　Esc 或右键取消
      </strong>
      <strong v-else-if="grab || tool !== 'cursor'" class="accent">
        {{
          grab
            ? '移动中 · X / Y 锁轴，单击确认'
            : tool === 'box'
              ? '单击起点和终点，Esc 取消'
              : tools.find((t) => t[0] === tool)?.[2]
        }}
      </strong>
      <div class="grow" />
      <span class="wide">
        <kbd>{{ keys.pie }}</kbd>
        节点轮盘　
        <kbd>{{ keys.search }}</kbd>
        搜索节点　
        <kbd>{{ keys.focus }}</kbd>
        聚焦　
        <kbd>Alt</kbd>
        + 拖动 平移
      </span>
      <span class="divider" />
      <span>本地模拟</span>
    </footer>
    <NewGraph v-if="newGraph" @create="switchDoc" @close="newGraph = false" />
    <Plugins v-if="plugins" :graph="doc.root()" @close="plugins = false" />
  </div>
</template>
<style scoped>
.stage {
  flex: 1;
  position: relative;
  min-height: 0;
  overflow: hidden;
  outline: none;
}
.empty-canvas {
  position: absolute;
  inset: 0;
  z-index: 1;
  pointer-events: none;
  display: grid;
  place-content: center;
  justify-items: center;
  gap: 14px;
  color: var(--muted);
}
.empty-canvas svg {
  width: 42px;
  height: 42px;
}
.viewport,
.selection-layer {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.selection-layer {
  pointer-events: none;
  z-index: 2;
}
.frame-labels-layer {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 1;
}
.frame-label {
  position: absolute;
  top: 0;
  left: 0;
  height: auto;
  padding: 13px 18px;
  border-radius: 12px 0 10px 0;
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--tone);
  background: transparent;
  pointer-events: auto;
  cursor: pointer;
}
.frame-label:hover:enabled {
  background: color-mix(in srgb, var(--tint) 48%, transparent);
  color: var(--tone);
}
.frame-label.selected {
  color: var(--accent);
}
[data-theme='graphite'] .frame-label {
  color: var(--tint);
}
.file strong {
  font-size: 14px;
}
.cross :deep(.vue-flow__pane) {
  cursor: crosshair;
}
.placing :deep(.vue-flow__node),
.placing :deep(.vue-flow__node *),
.placing :deep(.vue-flow__edge) {
  pointer-events: none !important;
}
.placing :deep(.vue-flow__pane) {
  cursor: crosshair;
}
.pan :deep(.vue-flow__pane) {
  cursor: grab;
}
.dock {
  position: absolute;
  background: var(--panel);
  box-shadow: var(--shadow);
  border: 1px solid var(--stroke);
  border-radius: 12px;
  z-index: 2;
  padding: 4px;
}
.toolbox {
  left: 18px;
  top: 20px;
  display: grid;
  gap: 3px;
}
.toolbox button {
  width: 34px;
  height: 34px;
}
.toolbox svg {
  width: 18px;
  height: 18px;
}
.toolbox button.add {
  background: var(--solid);
  color: white;
  border-radius: 8px;
}
.toolbox button.add:hover:enabled {
  background: var(--accent);
  color: var(--panel);
}
.toolbox button.add svg {
  transition: transform 0.18s;
}
.toolbox button.add:hover svg {
  transform: scale(1.18);
}
.toolbox hr {
  width: 80%;
  margin: 3px auto;
}
/* Modified T2 Floating Canvas Toolbar (Embedded directly below Left Nav) */
.t2-toolbox {
  width: 214px;
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 6px;
  padding: 8px;
  background: var(--panel);
  border: 1px solid var(--border-float, var(--stroke));
  border-radius: var(--radius-lg, 16px);
  box-shadow: var(--shadow-card, var(--shadow));
  transition:
    width var(--dur-choreo, 250ms) var(--ease-choreo, cubic-bezier(0.22, 1, 0.36, 1)),
    padding var(--dur-choreo, 250ms) var(--ease-choreo, cubic-bezier(0.22, 1, 0.36, 1));
}
.t2-add {
  height: 32px;
  padding: 0 10px;
  background: var(--solid);
  color: var(--text-inverse, #fff);
  border-radius: var(--radius-ctrl, 8px);
  font-size: 13px;
  font-weight: 500;
  gap: 6px;
}
.t2-add:hover:enabled {
  background: var(--accent-hover, var(--accent));
  color: var(--text-inverse, #fff);
}
.t2-search {
  width: 32px;
  height: 32px;
  padding: 0;
  color: var(--muted);
}
.t2-sep {
  grid-column: 1 / -1;
  height: 1px;
  background: var(--line);
}
.t2-tools {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 3px;
}
.t2-tools button {
  width: 100%;
  height: 32px;
  color: var(--muted);
}
.t2-tools button svg {
  width: 16px;
  height: 16px;
}
.t2-toolbox.rail {
  width: 44px;
  padding: 5px;
  grid-template-columns: 1fr;
  gap: 4px;
  border-radius: var(--radius-toolbar, 12px);
}
.t2-toolbox.rail .t2-add {
  width: 32px;
  height: 32px;
  padding: 0;
}
.t2-toolbox.rail .t2-tools {
  grid-template-columns: 1fr;
  gap: 3px;
}
.t2-toolbox.rail .t2-tools button {
  width: 32px;
  height: 32px;
}
.more-menu {
  display: grid;
  gap: 2px;
}
.more-menu button {
  width: 100%;
  height: 32px;
  padding: 0 8px;
  justify-content: flex-start;
  font-size: 13px;
  gap: 8px;
}
.more-menu .more-meta {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--muted);
}
.zoom {
  left: 18px;
  bottom: 18px;
  gap: 0;
  padding: 3px;
  transition: right var(--dur-choreo, 250ms) var(--ease-choreo, cubic-bezier(0.22, 1, 0.36, 1));
}
.zoom.zoom-right {
  left: auto;
  right: 18px;
}
.zoom button {
  font-size: 13px;
  padding: 0 6px;
  min-width: 32px;
}
.zoom .divider {
  margin: 0 3px;
}
.trace {
  width: min(580px, 94%);
  bottom: 18px;
  right: 18px;
  max-height: 40%;
  overflow: auto;
  padding: 6px 12px;
  box-shadow: var(--float);
  z-index: 4;
}
.trace.trace-e1 {
  right: auto;
  left: 50%;
  transform: translateX(-50%);
  width: min(540px, calc(100vw - 540px));
  min-width: 320px;
  max-height: 34%;
  border-radius: var(--radius-lg, 16px);
  z-index: 6;
}
.trace > div {
  position: sticky;
  top: -6px;
  background: var(--panel);
  padding: 4px 0;
}
.entry {
  width: 100%;
  font-size: 13px;
  text-align: left;
  border-top: 1px solid var(--line);
  border-radius: 0;
  gap: 20px;
  height: 38px;
}
.entry span {
  overflow: hidden;
  text-overflow: ellipsis;
}
.lazy {
  width: 320px;
  padding: 20px;
}
</style>
