<script setup lang="ts">
import { computed } from 'vue'
import { useVueFlow } from '@vue-flow/core'
import { colors } from '../domain/graph'
import type { Placement } from './useGestures'
import { cablePath } from './cablePath'
import StudioNode from './StudioNode.vue'

const props = defineProps<{ draft: Placement }>()
const { viewport } = useVueFlow('editor')
const node = props.draft.node
const pending = props.draft.pending
const used = pending ? new Set([(pending.from ? 'i' : 'o') + props.draft.slot]) : undefined
const transform = computed(() => {
  const { x, y, zoom } = viewport.value
  return `translate(${x}px,${y}px) scale(${zoom})`
})
const position = computed(() => props.draft.position.value)
const path = computed(() => {
  if (!pending) return ''
  const { x, y } = pending.anchor
  const { x: a, y: b } = props.draft.cursor.value
  return pending.from ? cablePath(x, y, a - pending.radius, b) : cablePath(a + pending.radius, b, x, y)
})
</script>
<template>
  <svg v-if="pending" class="placement-link" :style="{ transform }" aria-hidden="true">
    <path class="wire-base" :d="path" />
    <path :d="path" fill="none" :stroke="colors[pending.type]" stroke-width="2.65" stroke-linecap="round" />
  </svg>
  <div class="placement" :style="{ transform }" aria-hidden="true" inert>
    <div class="ghost" :style="{ transform: 'translate(' + position.x + 'px,' + position.y + 'px)' }">
      <StudioNode
        :id="node.id"
        :data="node.data"
        :used="used"
        :boxed="false"
        :renaming="false"
        :current="false"
        preview
      />
    </div>
  </div>
</template>
<style scoped>
.placement,
.ghost,
.placement-link {
  position: absolute;
  top: 0;
  left: 0;
  pointer-events: none;
  transform-origin: 0 0;
}
.placement {
  z-index: 2;
}
.placement-link {
  width: 1px;
  height: 1px;
  overflow: visible;
}
.ghost :deep(.node),
.ghost :deep(.reroute) {
  box-shadow:
    0 0 0 1.6px var(--focus),
    var(--lift);
}
</style>
