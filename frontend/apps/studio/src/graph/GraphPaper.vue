<script setup lang="ts">
import { computed } from 'vue'
import { useVueFlow } from '@vue-flow/core'
import { dark } from '../stores/studio'
import type { Frame } from '../domain/graph'
import { computeFrameRects } from './frameBounds'

const props = defineProps<{ frames: Frame[]; selectedFrameId?: string }>()
const { viewport, nodes } = useVueFlow('editor')

// Shared origin, outer levels fade at octave boundaries.
const paper = computed(() => {
  const { zoom, x, y } = viewport.value
  const octave = Math.log2(zoom)
  const phase = octave - Math.floor(octave)
  const step = 22 * 2 ** phase
  const levels = [step / 2, step, step * 2]
  const baseAlpha = dark.value ? 0.205 : 0.165
  const alpha = [phase * baseAlpha, baseAlpha, (1 - phase) * baseAlpha]
  return levels.map((space, i) => {
    const color = 'rgba(var(--grid-rgb),' + alpha[i] + ')'
    return {
      backgroundSize: space + 'px ' + space + 'px',
      backgroundPosition: x + 'px ' + y + 'px',
      backgroundImage: 'radial-gradient(circle at 1px 1px,' + color + ' 1px,transparent 1.3px)',
    }
  })
})

const rects = computed(() => computeFrameRects(props.frames, nodes.value))
</script>
<template>
  <div class="paper">
    <div v-for="(layer, i) in paper" :key="i" class="grid" :style="layer" />
    <div
      :style="{
        transform: 'translate(' + viewport.x + 'px,' + viewport.y + 'px) scale(' + viewport.zoom + ')',
        transformOrigin: '0 0',
      }"
    >
      <div
        v-for="f in rects"
        :key="f.id"
        class="frame"
        :class="[f.color, { selected: props.selectedFrameId === f.id }]"
        :style="{
          transform: 'translate(' + f.x + 'px,' + f.y + 'px)',
          width: f.width + 'px',
          height: f.height + 'px',
        }"
      />
    </div>
  </div>
</template>
<style scoped>
.paper,
.grid {
  position: absolute;
  inset: 0;
  pointer-events: none;
  overflow: hidden;
}
.paper {
  background:
    radial-gradient(ellipse at 50% 36%, color-mix(in srgb, var(--panel) 42%, transparent), transparent 83%),
    var(--canvas);
}
.frame {
  position: absolute;
  top: 0;
  left: 0;
  border-radius: 14px;
  background: color-mix(in srgb, var(--tint) 31%, transparent);
  border: 1px solid color-mix(in srgb, var(--tone) 23%, transparent);
  color: var(--tone);
  transition: border-color 0.16s, box-shadow 0.16s;
}
.frame.selected {
  border-color: var(--focus);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--focus) 22%, transparent);
}
[data-theme='graphite'] .frame {
  background: color-mix(in srgb, var(--night) 23%, transparent);
  border-color: color-mix(in srgb, var(--night) 75%, var(--line));
  color: var(--tint);
}
</style>
