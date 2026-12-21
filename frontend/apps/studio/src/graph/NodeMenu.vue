<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch, nextTick } from 'vue'
import { Search, ChevronRight, CornerDownLeft } from 'lucide-vue-next'
import { catalog, searchNodes } from '../domain/catalog'
import { cablePath } from './cablePath'
import { colors, compatible, type Group, type Point } from '../domain/graph'
import type { Pending } from './useDocument'
import { theme, groups, icon } from './appearance'
import { commands, ids, keys, type Cmd } from '../commands/keyboard'

export interface Menu {
  kind: 'pie' | 'search' | 'palette' | 'edit' | 'view' | 'context' | 'list' | 'files'
  point: Point
  anchor?: Point & { zoom: number }
  pending?: Pending
  items?: Cmd[]
  hold?: string
}
const props = defineProps<{ menu: Menu; files: string[] }>()
const emit = defineEmits<{
  close: []
  command: [id: Cmd]
  create: [kind: string, slot: number]
  file: [i: number]
}>()
const query = ref(''),
  active = ref(0),
  field = ref<HTMLInputElement>()
const type = computed(() => props.menu.kind)
const categories = Object.keys(groups) as Group[]
const columns = [[0, 1, 2], [3, 4, 5], [6], [7, 8, 11], [9, 10]]
const categoryMode = computed(() => type.value === 'pie' && !query.value)
const pending = computed(() => props.menu.pending)
const lead = computed(() => {
  const p = pending.value
  if (!p || !props.menu.anchor) return ''
  const { x, y, zoom } = props.menu.anchor
  // Work in graph units so opening the menu doesn't change the curvature.
  const a = (props.menu.point.x - x) / zoom,
    b = (props.menu.point.y - y) / zoom
  return p.from ? cablePath(0, 0, a, b) : cablePath(a, b, 0, 0)
})
const candidates = computed(() => {
  const p = pending.value
  const matches = searchNodes(query.value).filter((d) => d.kind !== 'Subgraph')
  if (!p) return matches.map((d) => ({ id: d.kind, label: d.title, slot: 0 }))
  const portText = query.value.trim().toLowerCase()
  const others = Object.values(catalog).filter((d) => !matches.includes(d) && d.kind !== 'Subgraph')
  return [...matches, ...others]
    .flatMap((d) => {
      const sockets = p.from
        ? d.inputs
        : d.kind === 'Input'
          ? [{ name: '值', type: 'text' as const }]
          : d.outputs
      return sockets.flatMap((port, i) => {
        if (!compatible(p.type, port.type)) return []
        if (!matches.includes(d) && !port.name.toLowerCase().includes(portText)) return []
        return [{ id: d.kind, label: d.title + '  /  ' + port.name, slot: i, exact: p.type === port.type }]
      })
    })
    .sort((a, b) => Number(b.exact) - Number(a.exact))
})
const pie = computed(() =>
  columns.map((col) =>
    col.map((i) => ({
      group: categories[i],
      nodes: candidates.value.filter((d) => catalog[d.id].group === categories[i]),
    })),
  ),
)
const nodeList = computed(() =>
  categoryMode.value ? pie.value.flatMap((col) => col.flatMap((g) => g.nodes)) : candidates.value,
)
const page = ref<'main' | 'arrange' | 'links' | 'select'>('main')
const radial: Record<string, (Cmd | 'links' | 'select')[]> = {
  main: ['arrange', 'group', 'links', 'pie', 'debug', 'preview', 'select', 'fold'],
  view: ['fit', 'zoomIn', 'focus', 'zoomOut', 'actual', 'map', 'all', 'none'],
  arrange: ['arrange', 'alignY', 'spread', 'alignX', 'frame', 'group', 'up', 'down'],
  links: ['swap', 'cut', 'unused', 'remove', 'mute', 'preview', 'up', 'down'],
  select: ['all', 'up', 'down', 'box', 'none', 'focus', 'group', 'frame'],
}
const labels = { arrange: '整理布局', links: '连线操作', select: '选择工具' }
const radialMode = computed(() => ['edit', 'view'].includes(type.value))
const ring = computed(() => radial[type.value === 'view' ? 'view' : page.value])
const cmdList = computed(() =>
  (props.menu.items ?? ids).filter((id) =>
    (commands[id][0] + id + keys[id]).toLowerCase().includes(query.value.toLowerCase()),
  ),
)
const searching = computed(() => ['pie', 'search', 'palette'].includes(type.value))
const amount = computed(() =>
  radialMode.value
    ? 8
    : type.value === 'files'
      ? props.files.length
      : type.value === 'palette' || !searching.value
        ? cmdList.value.length
        : nodeList.value.length,
)
const selected = computed(() => nodeList.value[active.value])
const preview = computed(() => selected.value && catalog[selected.value.id])
const size = ref({ w: innerWidth, h: innerHeight })
const bounds = computed(() => {
  const { w, h } = size.value
  const width = Math.min(
    w - 16,
    categoryMode.value ? 1100 : radialMode.value ? 418 : searching.value ? 390 : 228,
  )
  const height = Math.min(
    h - 20,
    categoryMode.value ? 696 : radialMode.value ? 322 : searching.value ? 455 : amount.value * 30 + 14,
  )
  const center = categoryMode.value || radialMode.value
  const pointer = props.menu.point
  if (pending.value && props.menu.anchor) {
    // Keep the gap between the loose end and the menu visible, even near an edge.
    const right = pointer.x >= props.menu.anchor.x
    const side = right ? pointer.x + 18 : pointer.x - width - 18
    const beside = side >= 8 && side + width <= w - 8
    const below =
      (h - pointer.y > 260 && pointer.y >= props.menu.anchor.y) || pointer.y < Math.min(h / 2, 260)
    const room = beside ? height : Math.min(height, (below ? h - pointer.y : pointer.y) - 26)
    const left = beside ? side : Math.max(8, Math.min(w - width - 8, pointer.x - width / 2))
    const top = beside
      ? Math.min(h - height - 10, Math.max(10, pointer.y - 44))
      : below
        ? pointer.y + 16
        : pointer.y - room - 16
    return {
      left: left + 'px',
      top: top + 'px',
      width: width + 'px',
      maxHeight: Math.min(height, Math.max(150, room)) + 'px',
    }
  }
  const x = Math.max(
    8,
    Math.min(props.menu.point.x - (center ? width / 2 : searching.value ? 35 : 0), w - width - 8),
  )
  const y = Math.max(
    8,
    Math.min(props.menu.point.y - (center ? height / 2 : searching.value ? 20 : 0), h - height - 10),
  )
  return { left: x + 'px', top: y + 'px', width: width + 'px', maxHeight: height + 'px' }
})
const start = performance.now()
let moved = false
function hover(e: MouseEvent) {
  if (!radialMode.value) return
  const { x, y } = props.menu.point
  const dx = e.clientX - x,
    dy = e.clientY - y
  if (Math.hypot(dx, dy) < 26) return
  moved = true
  const hit = (e.target as HTMLElement).closest<HTMLElement>('[data-index]')
  active.value = hit ? Number(hit.dataset.index) : (Math.round((Math.atan2(dy, dx) * 4) / Math.PI) + 10) % 8
}
function release(e: KeyboardEvent) {
  if (props.menu.hold === e.code && moved && performance.now() - start > 160) pick(active.value)
}
function pick(i: number) {
  if (!amount.value) return
  if (radialMode.value) {
    const id = ring.value[i]
    if (
      page.value === 'main' &&
      type.value !== 'view' &&
      (id === 'arrange' || id === 'links' || id === 'select')
    ) {
      page.value = id
      active.value = 0
      moved = false
      return
    }
    if (id !== 'links' && id !== 'select') emit('command', id)
  } else if (type.value === 'files') emit('file', i)
  else if (type.value === 'palette' || !searching.value) emit('command', cmdList.value[i])
  else {
    const n = nodeList.value[i]
    if (n) emit('create', n.id, n.slot)
  }
}
function keyboard(e: KeyboardEvent) {
  if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return
  if (e.key === 'Escape') emit('close')
  else if (e.key === 'Enter') pick(active.value)
  else if (['ArrowDown', 'ArrowUp', 'Tab', 'ArrowRight', 'ArrowLeft'].includes(e.key)) {
    if (query.value && ['ArrowLeft', 'ArrowRight'].includes(e.key)) return
    const n = amount.value || 1
    active.value = (active.value + n + (['ArrowUp', 'ArrowLeft'].includes(e.key) || e.shiftKey ? -1 : 1)) % n
    nextTick(() => document.querySelector('.menu-body .on')?.scrollIntoView({ block: 'nearest' }))
  } else return
  e.preventDefault()
  e.stopPropagation()
}
function resize() {
  size.value = { w: innerWidth, h: innerHeight }
}
watch(query, () => (active.value = 0))
onMounted(() => {
  field.value?.focus()
  window.addEventListener('keydown', keyboard, true)
  window.addEventListener('keyup', release)
  window.addEventListener('mousemove', hover)
  window.addEventListener('resize', resize)
})
onUnmounted(() => {
  window.removeEventListener('keydown', keyboard, true)
  window.removeEventListener('keyup', release)
  window.removeEventListener('mousemove', hover)
  window.removeEventListener('resize', resize)
})
</script>
<template>
  <div
    class="menu-cover"
    :class="{ veil: categoryMode || radialMode }"
    @mousedown.self="emit('close')"
    @contextmenu.prevent
  >
    <svg v-if="pending" class="held-wire" :style="{ color: colors[pending.type] }">
      <g
        v-if="menu.anchor"
        :transform="'translate(' + menu.anchor.x + ' ' + menu.anchor.y + ') scale(' + menu.anchor.zoom + ')'"
      >
        <path :d="lead" class="wire-base" />
        <path
          :d="lead"
          stroke="currentColor"
          fill="none"
          stroke-width="2.6"
          vector-effect="non-scaling-stroke"
        />
      </g>
      <circle
        :cx="menu.point.x"
        :cy="menu.point.y"
        r="5"
        fill="var(--panel)"
        stroke-width="2.5"
        stroke="currentColor"
      />
    </svg>
    <div v-if="radialMode" class="ring" :style="bounds">
      <button
        v-for="(id, i) in ring"
        :key="i"
        :data-index="i"
        :class="{ on: active === i }"
        :style="{
          left: 50 + 35 * Math.sin((i * Math.PI) / 4) + '%',
          top: 50 - 42 * Math.cos((i * Math.PI) / 4) + '%',
        }"
        @click="pick(i)"
      >
        {{ page === 'main' && id in labels ? labels[id as keyof typeof labels] : commands[id as Cmd][0] }}
        <ChevronRight v-if="page === 'main' && id in labels" class="sm" />
      </button>
      <button class="hub" @click="page === 'main' ? emit('close') : (page = 'main')">
        {{ page !== 'main' ? '返回' : type === 'edit' ? '操作' : '视图' }}
      </button>
    </div>
    <div v-else class="menu-body" :style="bounds" :class="categoryMode ? 'pie' : 'popup'">
      <label v-if="searching" class="row searchbox">
        <span v-if="pending" class="lead-info row">
          <i :style="{ background: colors[pending.type] }" />
          <strong>{{ pending.name }}</strong>
          {{ pending.type }}
          <span class="grow" />
          {{ nodeList.length }} 个兼容{{ pending.from ? '输入' : '输出' }}
        </span>
        <Search />
        <input
          ref="field"
          v-model="query"
          class="grow"
          :placeholder="
            pending ? '查找要连接的节点或端口' : type === 'palette' ? '搜索命令' : '搜索节点、分类或别名'
          "
        />
      </label>
      <template v-if="categoryMode">
        <section v-for="(col, i) in pie" :key="i" :style="{ gridColumn: i + 1 }">
          <div v-for="g in col" :key="g.group" class="family" :class="theme(g.group)">
            <strong class="row">
              <component :is="groups[g.group][1]" />
              {{ g.group }}
            </strong>
            <button
              v-for="n in g.nodes"
              :key="n.id"
              :class="{ on: selected === n }"
              @mousemove="active = nodeList.indexOf(n)"
              @click="pick(nodeList.indexOf(n))"
            >
              {{ n.label }}
            </button>
          </div>
        </section>
        <aside v-if="preview" class="explain" :class="theme(preview.group)">
          <div class="row">
            <component :is="icon(preview.kind)" />
            <strong>{{ preview.title }}</strong>
            <span class="grow" />
            <small>{{ preview.kind }}</small>
          </div>
          <div class="preview-ports">
            <div v-for="(sockets, i) in [preview.inputs, preview.outputs]" :key="i">
              <span v-for="port in sockets" :key="port.name" :style="{ '--pin': colors[port.type] }">
                {{ port.name }}
              </span>
            </div>
          </div>
          <p>{{ preview.desc }}</p>
        </aside>
      </template>
      <template v-else-if="type === 'files'">
        <button
          v-for="(name, i) in files"
          :key="name"
          :class="{ on: active === i }"
          @mouseenter="active = i"
          @click="pick(i)"
        >
          {{ name }}
        </button>
      </template>
      <template v-else-if="!searching || type === 'palette'">
        <button
          v-for="(id, i) in cmdList"
          :key="id"
          :class="{ on: active === i }"
          @mouseenter="active = i"
          @click="pick(i)"
        >
          {{ commands[id][0] }}
          <span class="key">{{ keys[id] }}</span>
        </button>
      </template>
      <template v-else>
        <button
          v-for="(n, i) in nodeList"
          :key="i"
          :class="[theme(catalog[n.id].group), { on: active === i }]"
          @mouseenter="active = i"
          @click="pick(i)"
        >
          <component :is="icon(n.id)" />
          {{ n.label }}
          <small>{{ catalog[n.id].kind }}</small>
          <span class="key">{{ catalog[n.id].group }}</span>
        </button>
        <div v-if="selected" class="desc row">
          <CornerDownLeft class="sm" />
          {{ catalog[selected.id].desc }}
        </div>
      </template>
      <p v-if="!amount" class="muted empty">没有匹配项</p>
    </div>
  </div>
</template>
<style scoped>
.menu-cover {
  position: fixed;
  inset: 0;
  z-index: var(--z-popover, 75);
}
.veil {
  background: var(--veil);
  backdrop-filter: blur(2px);
}
.held-wire {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
.lead-info {
  flex-basis: 100%;
  font-size: 13px;
  color: var(--muted);
  padding: 5px 0 7px;
  border-bottom: 1px solid var(--line);
}
.lead-info strong {
  color: var(--ink);
}
.lead-info i {
  width: 10px;
  height: 10px;
  border-radius: 50%;
}
.popup:has(.searchbox) {
  scroll-padding: 88px 0 44px;
}
.popup:has(.searchbox) button {
  height: 35px;
}
.popup button > svg {
  color: var(--tone);
}
[data-theme='graphite'] .popup button > svg {
  color: var(--tint);
}
.popup:has(.searchbox) button small {
  font-size: 12px;
}
.popup:has(.searchbox) button .key {
  padding-left: 4px;
}
.menu-body,
.ring {
  position: fixed;
  animation: show 0.11s ease-out;
  font-size: 13px;
  overflow: auto;
}
.searchbox {
  padding: 5px 9px;
  color: var(--accent);
  flex-wrap: wrap;
  position: sticky;
  top: -5px;
  background: var(--panel);
  z-index: 1;
  border-bottom: 1px solid var(--line);
  margin-bottom: 4px;
}
.searchbox input:not([type='checkbox'], [type='range']) {
  border: none;
  background: none;
  outline: none;
}
.desc {
  position: sticky;
  bottom: -5px;
  margin-top: 4px;
  padding: 10px 7px;
  background: var(--panel);
  border-top: 1px solid var(--line);
  font-size: 12px;
  color: var(--muted);
}
.empty {
  padding: 12px;
}
.pie {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 9px;
  padding: 10px;
  align-items: center;
}
.pie section {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 9px;
  grid-row: 1;
}
.pie section:nth-of-type(3) {
  align-self: start;
  margin-top: 42px;
}
.pie .searchbox,
.family,
.explain,
.ring button {
  box-shadow: var(--float);
  background: var(--panel);
  border: 1px solid var(--stroke);
  border-radius: 8px;
}
.family {
  padding: 5px;
  width: 100%;
  border-radius: 12px;
  animation: fan-in 0.16s cubic-bezier(0.2, 0.7, 0.2, 1);
}
@keyframes fan-in {
  from {
    opacity: 0;
    transform: scale(0.965);
  }
}
.family strong {
  padding: 6px 8px;
  color: var(--tone);
  background: var(--tint);
  border-radius: 5px;
  margin-bottom: 3px;
}
[data-theme='graphite'] .family strong {
  background: var(--night);
  color: var(--ink);
}
.family button {
  height: 27px;
  width: 100%;
  justify-content: start;
  font-size: 14px;
  padding: 0 9px;
}
.family button:hover:enabled,
.family button.on {
  background: var(--active);
  color: var(--accent);
}
.pie .searchbox,
.explain {
  grid-area: 1/3;
  align-self: start;
  margin-top: 321px;
  position: relative;
  padding: 6px;
  width: 100%;
  top: 0;
}
.pie .searchbox input {
  font-size: 12px;
  padding: 6px 0;
}
.explain {
  margin-top: 378px;
  padding: 0;
  color: var(--ink);
  pointer-events: none;
}
.explain > .row {
  padding: 9px 10px;
  border-radius: 8px 8px 0 0;
  background: var(--tint);
  color: var(--tone);
  white-space: normal;
  gap: 5px;
}
.explain > .row small {
  color: inherit;
}
[data-theme='graphite'] .explain > .row {
  color: var(--tint);
  background: var(--night);
}
.preview-ports {
  display: flex;
  justify-content: space-between;
  padding: 8px 0;
}
.preview-ports span {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--text);
  line-height: 22px;
  font-size: 12px;
}
.preview-ports > div:last-child span {
  flex-direction: row-reverse;
}
.preview-ports span:before {
  content: '';
  width: 7px;
  height: 7px;
  border-radius: 50%;
  margin-left: -4px;
  background: var(--pin);
  box-shadow: 0 0 0 2px var(--panel);
}
.preview-ports > div:last-child span:before {
  margin-left: 0;
  margin-right: -4px;
}
.pie .searchbox {
  border-color: var(--focus);
  box-shadow:
    0 0 0 3px color-mix(in srgb, var(--focus) 18%, transparent),
    var(--float);
}
.explain svg {
  width: 16px;
  height: 16px;
}
.explain p {
  border-top: 1px solid var(--line);
  padding: 10px 12px;
  color: var(--muted);
  line-height: 1.6;
  font-size: 12px;
  min-height: 40px;
}
.ring {
  height: 322px;
}
.ring button {
  position: absolute;
  transform: translate(-50%, -50%);
  width: 114px;
  height: 38px;
  padding: 0;
  border-radius: 8px;
}
.ring button.on,
.ring button:hover {
  color: white;
  background: var(--solid);
}
.ring .hub {
  left: 50%;
  top: 50%;
  width: 60px;
  height: 60px;
  border-radius: 50%;
}
@media (max-width: 850px) {
  .pie {
    display: flex;
    flex-wrap: wrap;
    align-items: start;
  }
  .pie section {
    flex: 1;
  }
  .pie .searchbox {
    position: sticky;
    top: 0;
    margin: 0;
  }
  .explain {
    display: none;
  }
}
</style>
