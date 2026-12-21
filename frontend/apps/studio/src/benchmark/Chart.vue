<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, shallowRef } from 'vue'
import { mean, labels, fmt, unitOf, dimensions, success, type Metric, type Trial } from '../domain/benchmark'
import { turns } from '../mocks/benchmark'
const props = defineProps<{
  kind: 'line' | 'bars' | 'hist' | 'scatter'
  rows: Trial[]
  groups: number[]
  metric: Metric
  colors: string[]
}>()
const emit = defineEmits<{ inspect: [rows: Trial[]]; highlight: [group?: number] }>()
const dist = ref<Metric>('latency'),
  axis = ref<'cost' | 'latency'>('cost')
const target = ref<HTMLElement>()
const width = ref(600),
  height = ref(225)
const observer = new ResizeObserver(([entry]) => {
  width.value = entry.contentRect.width
  height.value = entry.contentRect.height
})
onMounted(() => observer.observe(target.value!))
onUnmounted(() => observer.disconnect())
const ok = computed(() => props.rows.filter(success))
const titles = { line: '多轮趋势', bars: '能力维度', hist: '样本分布', scatter: '成本与质量' }
interface Mark {
  x: number
  y: number
  group: number
  value: string
  title: string
  list: Trial[]
  w?: number
  h?: number
}
const active = shallowRef<{ m: Mark; x: number; y: number }>()
function clear() {
  active.value = undefined
  emit('highlight')
}
function hover(e: MouseEvent, m: Mark) {
  emit('highlight', m.group)
  active.value = {
    m,
    x: Math.min(innerWidth - 244, e.clientX + 13),
    y: Math.min(innerHeight - 140, e.clientY + 12),
  }
}
const plot = computed(() => {
  const { kind, metric, groups } = props
  const trials = ok.value
  const left = metric === 'cost' && kind === 'line' ? 79 : 49
  const w = Math.max(10, width.value - left - 24),
    h = Math.max(10, height.value - 52),
    top = 16
  const base = h + top
  const marks: Mark[] = [],
    lines: { group: number; points: string }[] = []
  const xlabels: { x: number; label: string }[] = []
  const rows = groups.map((group) => trials.filter((t) => t.group === group))
  const spread = (values: number[], zero = false) => {
    const lo = Math.min(...values),
      hi = Math.max(...values)
    const step = hi === lo ? Math.max(0.0001, hi * 0.06) : (hi - lo) * 0.12
    return [zero ? 0 : Math.max(0, lo - step), hi + step]
  }
  const horizontal = kind === 'scatter' ? axis.value : dist.value
  const [min, max] = trials.length ? spread(trials.map((t) => t[horizontal])) : [0, 1]
  const bins = 10
  const series = rows.map((list) => {
    if (kind === 'bars')
      return dimensions.map((d) => ({ v: mean(list.map((t) => t[d])), title: labels[d], list }))
    if (kind === 'hist') {
      return Array.from({ length: bins }, (_, i) => {
        const a = min + (i * (max - min)) / bins,
          b = min + ((i + 1) * (max - min)) / bins
        const chunk = list.filter((t) => t[horizontal] >= a && t[horizontal] < b)
        return {
          v: chunk.length,
          title: fmt(a, horizontal) + ' – ' + fmt(b, horizontal) + ' ' + unitOf(horizontal),
          list: chunk,
        }
      })
    }
    if (kind === 'scatter')
      return list.map((t) => ({
        v: t.quality,
        title: t.id + ' · ' + fmt(t[horizontal], horizontal) + ' ' + unitOf(horizontal),
        list: [t],
      }))
    return Array.from({ length: turns }, (_, i) => {
      const chunk = list.filter((t) => t.turn === i + 1)
      return { v: mean(chunk.map((t) => t[metric])), title: '第 ' + (i + 1) + ' 轮', list: chunk }
    })
  })
  const values = series
    .flat()
    .map((pt) => pt.v)
    .filter(Number.isFinite)
  let [low, high] = values.length ? spread(values, kind === 'hist') : [0, 100]
  if (kind === 'bars') {
    low = 0
    high = 100
  } else if (kind === 'hist') {
    high = Math.ceil(high / 4) * 4
  } else if (kind === 'scatter' || unitOf(metric) === '分') {
    low = Math.floor(low / 4) * 4
    high = Math.min(100, Math.ceil(high / 4) * 4)
  }
  const ys = Array.from({ length: 5 }, (_, i) => {
    const value = low + (i * (high - low)) / 4
    return {
      label: kind === 'line' && metric === 'cost' ? value.toFixed(5) : String(Math.round(value)),
      y: base - (h * i) / 4,
    }
  })
  const slot = w / (kind === 'bars' ? dimensions.length : bins)
  if (kind === 'line')
    for (let i = 0; i < turns; i++)
      xlabels.push({ x: left + (i * w) / (turns - 1), label: '第 ' + (i + 1) + ' 轮' })
  if (kind === 'bars')
    dimensions.forEach((d, i) => xlabels.push({ x: left + (i + 0.5) * slot, label: labels[d] }))
  if (kind === 'hist' || kind === 'scatter')
    for (let i = 0; i <= 5; i++) {
      const n = min + ((max - min) * i) / 5
      xlabels.push({
        x: left + (w * i) / 5,
        label: horizontal === 'cost' ? n.toFixed(4) : Math.round(n).toString(),
      })
    }
  series.forEach((data, j) => {
    const group = groups[j],
      points: string[] = []
    data.forEach(({ v, title, list }, i) => {
      if (!list.length) return
      const y = base - ((v - low) / (high - low)) * h + 0
      const value =
        kind === 'hist'
          ? v + ' 次'
          : fmt(v, kind === 'line' ? metric : 'quality') + ' ' + unitOf(kind === 'line' ? metric : 'quality')
      const main = { y, title, value, list, group }
      if (kind === 'line') {
        const x = left + (i * w) / (turns - 1)
        marks.push({ ...main, x })
        points.push(x + ',' + y)
      } else if (kind === 'scatter') {
        marks.push({ ...main, x: left + ((list[0][horizontal] - min) * w) / (max - min) })
      } else {
        const gap = kind === 'bars' ? 0.32 : 0.08
        const bw = (slot * (1 - gap)) / groups.length
        marks.push({
          ...main,
          x: left + slot * i + (slot * gap) / 2 + bw * j,
          w: Math.max(1, bw - 2),
          h: base - y,
        })
      }
    })
    if (points.length) lines.push({ group, points: points.join(' ') })
  })
  return { marks, lines, xlabels, ys, left, w, base }
})
</script>
<template>
  <section class="plot">
    <header class="row">
      <h3>{{ kind === 'scatter' && axis === 'latency' ? '延迟与质量' : titles[kind] }}</h3>
      <small v-if="kind === 'line'">{{ labels[metric] }}均值 · {{ unitOf(metric) }}</small>
      <small v-if="kind === 'bars'">平均分</small>
      <small v-if="kind === 'hist'">次数</small>
      <small v-if="kind === 'scatter'">综合质量 · 分</small>
      <div class="grow" />
      <select v-if="kind === 'hist'" v-model="dist" aria-label="分布指标">
        <option v-for="m in ['latency', 'ttft', 'persona', 'quality'] as const" :key="m" :value="m">
          {{ labels[m] }} · {{ unitOf(m) }}
        </option>
      </select>
      <select v-if="kind === 'scatter'" v-model="axis" aria-label="散点横轴">
        <option value="cost">成本 · ¥</option>
        <option value="latency">延迟 · ms</option>
      </select>
    </header>
    <div ref="target" class="chart-body" @mouseleave="clear">
      <div v-if="!ok.length" class="empty">当前筛选没有成功样本</div>
      <svg v-else width="100%" height="100%" :aria-label="titles[kind]">
        <g v-for="tick in plot.ys" :key="tick.y">
          <line
            :x1="plot.left"
            :x2="width - 24"
            :y1="tick.y"
            :y2="tick.y"
            stroke="var(--line)"
            :stroke-dasharray="tick.y === plot.base ? '' : '3 4'"
          />
          <text :x="plot.left - 12" :y="tick.y + 4" text-anchor="end">{{ tick.label }}</text>
        </g>
        <text v-for="tick in plot.xlabels" :key="tick.x" :x="tick.x" :y="plot.base + 24" text-anchor="middle">
          {{ tick.label }}
        </text>
        <polyline
          v-for="line in plot.lines"
          :key="line.group"
          :points="line.points"
          :data-group="line.group"
          :stroke="colors[line.group]"
          stroke-width="2.5"
          fill="none"
          stroke-linejoin="round"
        />
        <g
          v-for="(m, i) in plot.marks"
          :key="i"
          class="mark"
          :data-group="m.group"
          :style="{ color: colors[m.group] }"
          @mousemove="hover($event, m)"
          @mouseleave="clear"
          @click="
            () => {
              clear()
              emit('inspect', m.list)
            }
          "
        >
          <rect
            v-if="m.w"
            :x="m.x"
            :y="m.y"
            :width="m.w"
            :height="m.h"
            rx="4"
            fill="currentColor"
            opacity=".82"
          />
          <g v-else-if="kind === 'line'">
            <circle :cx="m.x" :cy="m.y" r="4" fill="var(--panel)" stroke="currentColor" stroke-width="2.4" />
            <circle :cx="m.x" :cy="m.y" r="11" fill="transparent" />
          </g>
          <circle v-else :cx="m.x" :cy="m.y" r="3.5" fill="currentColor" opacity=".51" />
        </g>
      </svg>
      <div v-if="active" class="chart-tip" :style="{ left: active.x + 'px', top: active.y + 'px' }">
        <strong :style="{ color: colors[active.m.group] }">
          {{ 'ABCD'[active.m.group] }} 组　{{ active.m.title }}
        </strong>
        <p>{{ active.m.value }}</p>
        <small>点击查看 {{ active.m.list.length }} 个样本</small>
      </div>
    </div>
  </section>
</template>
<style scoped>
.plot {
  padding: 14px 22px 10px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  min-height: 0;
}
.plot header {
  height: 30px;
  gap: 14px;
}
.plot h3 {
  font-size: 16px;
  letter-spacing: 0.015em;
}
.plot select {
  font-size: 12px;
  padding: 4px 26px 4px 10px;
  background-color: var(--bar);
}
.chart-body {
  flex: 1;
  min-height: 0;
  position: relative;
}
.chart-body > svg {
  position: absolute;
  overflow: visible;
}
.chart-body text {
  font-size: 12px;
  fill: var(--muted);
  font-weight: 500;
}
.mark {
  cursor: pointer;
}
.mark:hover rect,
.mark:hover circle {
  opacity: 1;
  stroke: currentColor;
  stroke-width: 2;
}
.chart-tip {
  position: fixed;
  z-index: 10;
  pointer-events: none;
  box-shadow: var(--float);
  font-size: 13px;
  background: var(--panel);
  border: 1px solid var(--stroke);
  padding: 12px 16px;
  border-radius: 7px;
  min-width: 160px;
}
.chart-tip p {
  font-size: 18px;
  font-weight: 700;
  margin: 6px 0;
}
.empty {
  display: grid;
  place-items: center;
  height: 100%;
  color: var(--muted);
}
@media (min-width: 2100px) {
  .plot {
    padding: 22px 36px 18px;
  }
  .plot h3 {
    font-size: 17px;
  }
  .chart-body text,
  .plot select {
    font-size: 14px;
  }
}
</style>
