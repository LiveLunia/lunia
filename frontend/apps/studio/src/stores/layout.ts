import { computed, reactive, ref, watch } from 'vue'
import { restore, stash } from './studio.ts'

export type FocusLevel = 0 | 1 | 2

export interface StudioLayoutPrefs {
  leftTucked: boolean
  graphInspectorOpen: boolean
  graphInspectorWidth: number
  graphShowMap: boolean
  graphShowToolbox: boolean
  graphSnap: boolean
  labPreviewOpen: boolean
  benchmarkDetailOpen: boolean
  benchmarkChartMode: 'single' | 'grid'
}

const DEFAULT_LAYOUT: StudioLayoutPrefs = {
  leftTucked: false,
  graphInspectorOpen: false,
  graphInspectorWidth: 344,
  graphShowMap: true,
  graphShowToolbox: true,
  graphSnap: false,
  labPreviewOpen: true,
  benchmarkDetailOpen: false,
  benchmarkChartMode: 'single',
}

function loadLayout(): StudioLayoutPrefs {
  try {
    const saved = restore<Partial<StudioLayoutPrefs>>('studio.layout', {})
    return {
      ...DEFAULT_LAYOUT,
      ...saved,
      graphInspectorWidth: Math.min(
        460,
        Math.max(280, Number(saved.graphInspectorWidth ?? DEFAULT_LAYOUT.graphInspectorWidth)),
      ),
    }
  } catch {
    return { ...DEFAULT_LAYOUT }
  }
}

/** Persistent workspace UI preferences (separate from ephemeral focus state and business drafts). */
export const studioLayout = reactive<StudioLayoutPrefs>(loadLayout())

/** Ephemeral focus mode (0 = normal, 1 = Ctrl+\ hide sidebars, 2 = Ctrl+Shift+\ pure canvas). Not persisted. */
export const focusLevel = ref<FocusLevel>(0)

/** Ephemeral responsive flag set by AppShell when viewport width < 1024px (never overwrites desktop pref). */
export const compactViewport = ref(false)

/** Effective D2 collapsed state combining user preference and narrow viewport auto-tuck. */
export const effectiveLeftTucked = computed(() => studioLayout.leftTucked || compactViewport.value)

/** Ephemeral readiness signal flipped true once GraphEditor finishes its initial viewport fit. */
export const graphCanvasReady = ref(false)

watch(
  () => ({ ...studioLayout }),
  (next) => {
    stash('studio.layout', next)
  },
  { deep: true },
)

export function resetStudioLayout(scope: 'graph' | 'lab' | 'benchmark' | 'all' = 'all') {
  focusLevel.value = 0
  if (scope === 'all' || scope === 'graph') {
    studioLayout.leftTucked = DEFAULT_LAYOUT.leftTucked
    studioLayout.graphInspectorOpen = DEFAULT_LAYOUT.graphInspectorOpen
    studioLayout.graphInspectorWidth = DEFAULT_LAYOUT.graphInspectorWidth
    studioLayout.graphShowMap = DEFAULT_LAYOUT.graphShowMap
    studioLayout.graphShowToolbox = DEFAULT_LAYOUT.graphShowToolbox
    studioLayout.graphSnap = DEFAULT_LAYOUT.graphSnap
  }
  if (scope === 'all' || scope === 'lab') {
    studioLayout.labPreviewOpen = DEFAULT_LAYOUT.labPreviewOpen
  }
  if (scope === 'all' || scope === 'benchmark') {
    studioLayout.benchmarkDetailOpen = DEFAULT_LAYOUT.benchmarkDetailOpen
    studioLayout.benchmarkChartMode = DEFAULT_LAYOUT.benchmarkChartMode
  }
}
