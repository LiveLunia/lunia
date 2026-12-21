<script setup lang="ts">
import { computed, ref, nextTick, watch } from 'vue'
import { Handle, Position, useVueFlow } from '@vue-flow/core'
import { ChevronDown, ChevronRight, Eye, EyeOff, Boxes } from 'lucide-vue-next'
import { catalog, defaultPinnedParams, ports, readParamValue } from '../domain/catalog'
import { colors, compatible, type Block, type Socket } from '../domain/graph'
import { sample } from '../mocks/graphs'
import { graphId, notify } from '../stores/studio'
import {
  clearNodeCustomWidth,
  getNodeCustomWidth,
  getNodePinnedParams,
  NODE_AUTO_MAX_WIDTH,
  setNodeCustomWidth,
} from '../stores/nodeDisplay'
import { theme, icon } from './appearance'

const props = defineProps<{
  id: string
  data: Block
  preview?: boolean
  boxed: boolean
  renaming: boolean
  connecting?: { id: string; from: boolean; type: Socket; slot: number }
  used?: Set<string>
  current: boolean
}>()

const emit = defineEmits<{
  edit: [key: string, value: string | number | boolean]
  rename: [title: string]
  command: [cmd: string]
  enter: []
  inspect: [id: string]
  paramContext: [payload: { nodeId: string; paramKey: string; x: number; y: number }]
}>()

const def = computed(() => catalog[props.data.kind])
const folded = computed(() => props.data.folded)
const allParamKeys = computed(() => def.value.params.map((p) => p.name))
const defaultPins = computed(() => defaultPinnedParams(def.value))

const visibleParams = computed(() => {
  if (props.preview) {
    return def.value.params.filter((p) => !p.advanced)
  }
  const pinned = getNodePinnedParams(graphId.value, props.id, allParamKeys.value, defaultPins.value)
  const map = new Map(def.value.params.map((p) => [p.name, p]))
  return pinned.flatMap((k) => {
    const s = map.get(k)
    return s ? [s] : []
  })
})

const customWidth = computed(() => (props.preview ? undefined : getNodeCustomWidth(graphId.value, props.id)))

const autoWidth = computed(() => {
  if (props.preview || folded.value) return 226
  const params = visibleParams.value
  let width = 226
  for (const p of params) {
    if (p.multiline) {
      width = Math.max(width, 286)
    } else if (p.name.length >= 5) {
      width = Math.max(width, 256)
    }
    const raw = readParamValue(props.data, p)
    if (typeof raw === 'string' && !p.choices && raw.length > 16) {
      width = Math.max(width, Math.min(NODE_AUTO_MAX_WIDTH, 226 + Math.min(78, (raw.length - 14) * 4)))
    }
  }
  if (params.length > defaultPins.value.length) {
    width = Math.max(width, 256)
  }
  return Math.min(NODE_AUTO_MAX_WIDTH, width)
})

const effectiveWidth = computed(() => customWidth.value ?? autoWidth.value)

const nodeStyle = computed(() =>
  props.preview || effectiveWidth.value === 226 ? undefined : { width: `${effectiveWidth.value}px` },
)

const ends = computed(() =>
  ['inputs', 'outputs'].map((side, s) =>
    ports(props.data, side as 'inputs' | 'outputs')
      .map((port, i) => ({ ...port, key: (s ? 'o' : 'i') + i }))
      .filter((p) => !props.data.hideUnused || props.used?.has(p.key)),
  ),
)
const rows = computed(() => Math.max(...ends.value.map((side) => side.length)))
const { updateNodeInternals, viewport } = useVueFlow('editor')

watch(
  () => [rows.value, folded.value, props.data.hideUnused, visibleParams.value.length, effectiveWidth.value],
  () => {
    if (!props.preview) nextTick(() => updateNodeInternals([props.id]))
  },
)

const title = ref<HTMLInputElement>()
watch(
  () => props.renaming,
  (v) => {
    if (v) nextTick(() => title.value?.select())
  },
)

function rename() {
  emit('rename', title.value?.value.trim() || props.data.title)
}

function update(key: string, e: Event) {
  const el = e.target as HTMLInputElement | HTMLTextAreaElement
  const value =
    el instanceof HTMLInputElement && el.type === 'checkbox'
      ? el.checked
      : el instanceof HTMLInputElement && (el.type === 'number' || el.type === 'range')
        ? Number(el.value)
        : el.value
  emit('edit', key, value)
}

function onNodeDblClick(e: MouseEvent) {
  if (props.preview) return
  const target = e.target as Element | null
  if (target?.closest('input,select,textarea,button,strong,.resize-edge,.vue-flow__handle')) return
  e.stopPropagation()
  emit('inspect', props.id)
}

function onParamContext(paramKey: string, e: MouseEvent) {
  if (props.preview) return
  emit('paramContext', { nodeId: props.id, paramKey, x: e.clientX, y: e.clientY })
}

let resizeRaf = 0
function startResize(e: MouseEvent) {
  if (props.preview || e.button !== 0) return
  e.stopPropagation()
  e.preventDefault()
  if (e.detail >= 2) {
    resetWidth()
    return
  }
  const startX = e.clientX
  const startWidth = effectiveWidth.value
  const zoom = viewport.value.zoom || 1

  const onMove = (ev: MouseEvent) => {
    const nextWidth = startWidth + (ev.clientX - startX) / zoom
    setNodeCustomWidth(graphId.value, props.id, nextWidth)
    cancelAnimationFrame(resizeRaf)
    resizeRaf = requestAnimationFrame(() => updateNodeInternals([props.id]))
  }

  const onUp = () => {
    window.removeEventListener('mousemove', onMove)
    window.removeEventListener('mouseup', onUp)
    nextTick(() => updateNodeInternals([props.id]))
  }

  window.addEventListener('mousemove', onMove)
  window.addEventListener('mouseup', onUp)
}

function resetWidth() {
  if (props.preview || customWidth.value === undefined) return
  clearNodeCustomWidth(graphId.value, props.id)
  nextTick(() => updateNodeInternals([props.id]))
  notify('已恢复自动宽度')
}

const curve = computed(() => {
  const power = Number(props.data.params['增益'])
  const end = 58 - 50 * power
  return props.data.params['曲线'] === '线性'
    ? 'M6 57 L202 ' + end
    : props.data.params['曲线'] === '快速上升'
      ? 'M6 57 Q25 ' + end + ' 202 ' + end
      : 'M6 57 C120 57 88 ' + end + ' 202 ' + end
})
</script>
<template>
  <article v-if="data.kind === 'Reroute'" class="reroute" :class="{ boxed }" title="中继">
    <template v-if="preview">
      <i class="vue-flow__handle vue-flow__handle-left" />
      <i class="vue-flow__handle vue-flow__handle-right" />
    </template>
    <template v-else>
      <Handle id="i0" :position="Position.Left" type="target" />
      <Handle id="o0" :position="Position.Right" type="source" />
    </template>
  </article>
  <article
    v-else
    class="node"
    :class="[theme(def.group), { boxed, folded, mutedNode: data.muted, executing: current }]"
    :style="nodeStyle"
    @dblclick="onNodeDblClick"
  >
    <header class="row" :title="def.kind + ' · ' + def.desc">
      <component :is="icon(data.kind)" />
      <input
        v-if="renaming"
        ref="title"
        class="nodrag grow"
        :value="data.title"
        @blur="rename"
        @keydown.enter="rename"
        @keydown.esc.stop="emit('rename', data.title)"
      />
      <strong v-else class="grow" @dblclick.stop="emit('command', 'rename')">{{ data.title }}</strong>
      <i v-if="data.break" class="breakpoint" />
      <button v-if="data.graph" class="nodrag" title="进入子图  Tab" @click.stop="emit('enter')">
        <Boxes />
      </button>
      <button
        v-else
        class="nodrag"
        :title="data.preview ? '隐藏输出' : '预览上次输出'"
        @click.stop="emit('command', 'preview')"
      >
        <Eye v-if="!data.preview" />
        <EyeOff v-else />
      </button>
      <button class="nodrag" title="折叠或展开" @click.stop="emit('command', 'fold')">
        <ChevronRight v-if="folded" />
        <ChevronDown v-else />
      </button>
    </header>
    <div class="jacks" v-if="rows">
      <div v-for="(side, s) in ends" :key="s" :class="s ? 'rightside' : 'leftside'">
        <div v-for="p in side" :key="p.key" class="jack">
          <span>{{ p.name }}</span>
          <i
            v-if="preview"
            class="vue-flow__handle"
            :class="[s ? 'vue-flow__handle-right' : 'vue-flow__handle-left', { empty: !used?.has(p.key) }]"
            :style="{ '--port': colors[p.type] }"
          />
          <Handle
            v-else
            :id="p.key"
            :type="s ? 'source' : 'target'"
            :position="s ? Position.Right : Position.Left"
            :title="connecting ? undefined : p.name + ' · ' + p.type"
            :style="{ '--port': colors[p.type] }"
            :class="{
              empty: !used?.has(p.key),
              origin: connecting?.id === id && p.key === (connecting.from ? 'o' : 'i') + connecting.slot,
              available:
                connecting &&
                connecting.id !== id &&
                connecting.from !== !!s &&
                compatible(p.type, connecting.type),
              incompatible:
                connecting &&
                connecting.id !== id &&
                (connecting.from === !!s || !compatible(p.type, connecting.type)),
            }"
          />
        </div>
      </div>
    </div>
    <div v-if="!folded && visibleParams.length" class="fields nodrag nowheel" @click.stop>
      <label
        v-for="p in visibleParams"
        :key="p.name"
        :class="{ multiline: p.multiline }"
        @contextmenu.prevent.stop="onParamContext(p.name, $event)"
      >
        <span>{{ p.name }}</span>
        <select v-if="p.choices" :value="readParamValue(data, p)" @change="update(p.name, $event)">
          <option v-for="item in p.choices" :key="item">{{ item }}</option>
        </select>
        <input
          v-else-if="typeof p.value === 'boolean'"
          type="checkbox"
          :checked="!!readParamValue(data, p)"
          @change="update(p.name, $event)"
        />
        <template v-else-if="p.range">
          <input
            v-fill
            type="range"
            :value="readParamValue(data, p)"
            :min="p.range[0]"
            :max="p.range[1]"
            :step="p.range[2]"
            @input="update(p.name, $event)"
          />
          <output>{{ Number(readParamValue(data, p)).toFixed(2) }}</output>
        </template>
        <textarea
          v-else-if="p.multiline"
          rows="2"
          class="node-textarea"
          :value="String(readParamValue(data, p))"
          placeholder="输入补充内容…"
          @input="update(p.name, $event)"
        />
        <input
          v-else
          :type="typeof p.value === 'number' ? 'number' : 'text'"
          :value="readParamValue(data, p)"
          @change="update(p.name, $event)"
        />
      </label>
      <svg v-if="data.kind === 'Curve'" class="curve" viewBox="0 0 208 64">
        <path d="M6 57L202 7" stroke="var(--stroke)" stroke-dasharray="4 3" />
        <path :d="curve" fill="none" stroke="var(--blue)" stroke-width="2.2" />
        <circle cx="6" cy="57" r="3.5" fill="var(--blue)" />
        <circle cx="202" :cy="58 - 50 * Number(data.params['增益'])" r="3.5" fill="var(--blue)" />
      </svg>
    </div>
    <div class="node-preview" v-if="!folded && data.preview">
      <small class="row">
        <Eye class="sm" />
        {{ data.kind === 'ChatEvent' ? '样本输入' : '上次输出' }}
        <span class="grow" />
        {{ data.kind === 'LLM' ? '862 ms' : '模拟' }}
      </small>
      <p>{{ sample(data) }}</p>
    </div>
    <div
      v-if="!preview && !folded"
      class="resize-edge nodrag"
      :class="{ customized: customWidth !== undefined }"
      title="拖动调整宽度 · 双击恢复自动宽度"
      @mousedown.stop="startResize"
      @dblclick.stop="resetWidth"
    />
  </article>
</template>
