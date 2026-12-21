import { ref, shallowRef } from 'vue'
import { restore, models } from './studio.ts'
import { variant } from '../mocks/lab.ts'
import type { Graph } from '../domain/graph.ts'

export const experimentGraph = shallowRef<Graph>()
export const experimentSourceNodeId = ref<string | null>(null)
export const variants = ref(restore('variants', [variant(models[0]), variant(models[1], true)]))
export const labMode = ref<'prompt' | 'actor' | 'capability' | 'blind'>('prompt')
export const labSelectedVariant = ref(0)
export const labRawPreview = ref(false)
export const labDirty = ref(false)
