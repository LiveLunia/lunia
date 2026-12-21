<script setup lang="ts">
import { computed } from 'vue'
import { useVueFlow, type ConnectionLineProps } from '@vue-flow/core'
import { colors } from '../domain/graph'
import { cablePath } from './cablePath'
import type { Pending } from './useDocument'
const props = defineProps<{ line: ConnectionLineProps; start: Pending }>()
const { viewport, edges, dimensions } = useVueFlow('editor')
const path = computed(() => {
  const { sourceX: x, sourceY: y, targetX: a, targetY: b } = props.line
  return props.start.from ? cablePath(x, y, a, b) : cablePath(a, b, x, y)
})
const instruction = computed(() => {
  const { connectionStatus: status, targetNode: node, targetHandle: target } = props.line
  if (status === 'invalid') return '端口不兼容'
  if (status !== 'valid') return '松开添加节点'
  const id = props.start.from ? node?.id : props.start.id
  const handle = props.start.from ? target?.id : 'i' + props.start.slot
  return edges.value.some((e) => e.target === id && e.targetHandle === handle) ? '松开替换连接' : '松开连接'
})
const color = computed(() =>
  props.line.connectionStatus === 'invalid' ? 'var(--bad)' : colors[props.start.type],
)
const label = computed(() => {
  const v = viewport.value,
    l = props.line,
    w = dimensions.value.width
  const sx = l.targetX * v.zoom + v.x,
    sy = l.targetY * v.zoom + v.y
  const x = Math.max(
      56,
      Math.min(w - 56, sx + (props.line.connectionStatus ? (props.start.from ? -60 : 60) : 0)),
    ),
    y = sy < 52 ? sy + 34 : sy - 34
  return `translate(${(x - v.x) / v.zoom} ${(y - v.y) / v.zoom}) scale(${1 / v.zoom})`
})
</script>
<template>
  <g :style="{ color }">
    <path class="wire-base" :d="path" />
    <path class="live-wire" :d="path" />
    <circle
      v-if="line.connectionStatus !== 'valid'"
      :cx="line.targetX"
      :cy="line.targetY"
      :r="5 / viewport.zoom"
      stroke="currentColor"
      fill="var(--panel)"
      stroke-width="2"
      vector-effect="non-scaling-stroke"
    />
    <g :transform="label" class="wire-label">
      <rect x="-51" y="-14" width="102" height="28" rx="8" fill="var(--panel)" stroke="currentColor" />
      <text y="5" text-anchor="middle" fill="var(--ink)" font-size="13">{{ instruction }}</text>
    </g>
  </g>
</template>
<style scoped>
.live-wire {
  fill: none;
  stroke: currentColor;
  stroke-width: 2.75px;
  stroke-linecap: round;
  vector-effect: non-scaling-stroke;
}
.wire-label {
  filter: drop-shadow(0 2px 4px #25295516);
}
</style>
