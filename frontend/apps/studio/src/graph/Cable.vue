<script setup lang="ts">
import { computed } from 'vue'
import { BaseEdge, type EdgeProps } from '@vue-flow/core'
import { cablePath } from './cablePath'
defineOptions({ inheritAttrs: false })
const props = defineProps<EdgeProps & { highlighted: boolean }>()
const path = computed(() => cablePath(props.sourceX, props.sourceY, props.targetX, props.targetY))
</script>
<template>
  <path v-if="highlighted || selected" class="wire-base" :d="path" />
  <BaseEdge
    :id="id"
    :path="path"
    :style="style"
    :interaction-width="16"
    pathLength="1"
    :class="{ highlighted }"
  />
</template>
