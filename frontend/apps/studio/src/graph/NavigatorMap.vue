<script setup lang="ts">
import { computed } from 'vue'
import { useVueFlow } from '@vue-flow/core'
import { theme } from './appearance'
import { catalog } from '../domain/catalog'
const props = withDefaults(defineProps<{ offsetRight?: number; offsetBottom?: number }>(), {
  offsetRight: 20,
  offsetBottom: 18,
})
const { nodes, edges, viewport, dimensions, setCenter, findNode } = useVueFlow('editor')
const view = computed(() => {
  const { x, y, zoom } = viewport.value
  return {
    x: -x / zoom,
    y: -y / zoom,
    width: dimensions.value.width / zoom,
    height: dimensions.value.height / zoom,
  }
})
const map = computed(() => {
  const v = view.value,
    ns = nodes.value
  const left = Math.min(v.x, ...ns.map((n) => n.position.x)),
    top = Math.min(v.y, ...ns.map((n) => n.position.y))
  const right = Math.max(v.x + v.width, ...ns.map((n) => n.position.x + n.dimensions.width))
  const bottom = Math.max(v.y + v.height, ...ns.map((n) => n.position.y + n.dimensions.height))
  return [left - 65, top - 65, right - left + 130, bottom - top + 130].join(' ')
})
const wires = computed(() => {
  if (nodes.value.length > 80) return ''
  return edges.value
    .map((e) => {
      const a = findNode(e.source),
        b = findNode(e.target)
      if (!a || !b) return ''
      return `M${a.position.x + a.dimensions.width / 2} ${a.position.y + a.dimensions.height / 2} L${b.position.x + b.dimensions.width / 2} ${b.position.y + b.dimensions.height / 2}`
    })
    .join(' ')
})
function goto(e: MouseEvent) {
  const matrix = (e.currentTarget as SVGSVGElement).getScreenCTM()!
  const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse())
  void setCenter(p.x, p.y, { zoom: viewport.value.zoom })
}
</script>
<template>
  <svg
    class="minimap"
    :style="{ right: `${props.offsetRight}px`, bottom: `${props.offsetBottom}px` }"
    :viewBox="map"
    @mousedown.left.stop="goto"
    @mousemove="(e) => e.buttons === 1 && goto(e)"
  >
    <rect
      v-bind="view"
      fill="var(--active)"
      fill-opacity=".44"
      stroke="var(--accent)"
      stroke-opacity=".48"
      vector-effect="non-scaling-stroke"
      rx="35"
    />
    <path
      :d="wires"
      stroke="var(--muted)"
      opacity=".6"
      stroke-width="1.1"
      vector-effect="non-scaling-stroke"
    />
    <rect
      v-for="n in nodes"
      :key="n.id"
      v-bind="n.position"
      :width="n.dimensions.width"
      :height="n.dimensions.height"
      rx="18"
      :class="theme(catalog[n.data.kind].group)"
      :style="{ fill: n.selected ? 'var(--accent)' : 'color-mix(in srgb,var(--tint) 55%,var(--tone))' }"
    />
  </svg>
</template>
<style scoped>
.minimap {
  position: absolute;
  right: 20px;
  bottom: 18px;
  z-index: 2;
  width: clamp(162px, 10vw, 230px);
  height: clamp(88px, 5.5vw, 132px);
  background: var(--panel);
  border: 1px solid var(--stroke);
  border-radius: 11px;
  box-shadow: var(--shadow);
  cursor: crosshair;
  padding: 3px;
  transition: right var(--dur-choreo, 250ms) var(--ease-choreo, cubic-bezier(0.22, 1, 0.36, 1));
}
</style>
