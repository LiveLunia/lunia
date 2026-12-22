<script setup lang="ts">
import { AlertCircle, Loader2, Menu, PanelLeftOpen, X } from 'lucide-vue-next'
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import {
  compactViewport,
  discardActiveGraph,
  dispatchKey,
  effectiveLeftTucked,
  focusLevel,
  graphCanvasReady,
  graphId,
  graphNames,
  isActiveGraphDirty,
  labMode,
  openKeys,
  saveActiveGraph,
  setNoticeHandler,
  setStudioEmbedded,
  setWorkspaceNavigator,
  studioLayout,
  workspace,
  type Workspace,
} from '@lunia/studio/shell'
import { LButton, LDialog, LFloatingPanel } from '@lunia/ui'
import StudioChunkLoader from '@/components/workspace/StudioChunkLoader.vue'
import { isMockMode } from '@/config/runtimeMode'
import ConfigView from '@/features/config/ConfigView.vue'
import PluginDetailPane from '@/features/plugins/PluginDetailPane.vue'
import PluginsView from '@/features/plugins/PluginsView.vue'
import ContextPreviewPane from '@/features/prompts/ContextPreviewPane.vue'
import PromptsView from '@/features/prompts/PromptsView.vue'
import LogStreamView from '@/features/runtime/LogStreamView.vue'
import TurnInspectorPane from '@/features/runtime/TurnInspectorPane.vue'
import SettingsView from '@/features/settings/SettingsView.vue'
import AppLeftNav from '@/layouts/AppLeftNav.vue'
import AppTopBar from '@/layouts/AppTopBar.vue'
import { useToastStore } from '@/stores/toastStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { ValidationIssue, WorkspaceSection } from '@/types/lunia'

let graphPreloadPromise: Promise<unknown> | null = null
function loadStudioGraphModule() {
  if (!graphPreloadPromise) {
    graphPreloadPromise = import('@lunia/studio/graph')
  }
  return graphPreloadPromise
}

function preloadStudioGraph() {
  if (!isMockMode) return
  void loadStudioGraphModule()
}

const StudioGraphView = defineAsyncComponent({
  loader: () => loadStudioGraphModule() as Promise<{ default: never }>,
})

const StudioLabView = defineAsyncComponent({
  loader: () => import('@lunia/studio/lab'),
  loadingComponent: StudioChunkLoader,
  delay: 120,
})

const StudioBenchmarkView = defineAsyncComponent({
  loader: () => import('@lunia/studio/benchmark'),
  loadingComponent: StudioChunkLoader,
  delay: 120,
})

const StudioKeysDialog = defineAsyncComponent({
  loader: () => import('@lunia/studio/keys-dialog'),
})

const route = useRoute()
const router = useRouter()
const toast = useToastStore()
const store = useWorkspaceStore()

const inspectorOpen = ref(false)
const configViewRef = ref<InstanceType<typeof ConfigView> | null>(null)
const isWideDesktop = ref(typeof window !== 'undefined' ? window.innerWidth >= 1840 : true)
const canDockRight = ref(typeof window !== 'undefined' ? window.innerWidth >= 1200 : true)
const isCompactShell = ref(typeof window !== 'undefined' ? window.innerWidth < 900 : false)
const mobileNavOpen = ref(false)
const navPeekOpen = ref(false)
const pureHintVisible = ref(false)
const graphMountActive = ref(false)
const leaveDialogOpen = ref(false)
const leaveSaving = ref(false)
const leaveSaveError = ref<string | null>(null)
let pendingLeaveResolve: ((allow: boolean) => void) | null = null
let graphMountRaf = 0
let peekCloseTimer = 0
let pureHintTimer = 0
let wideMql: MediaQueryList | null = null
let dockRightMql: MediaQueryList | null = null
let compactShellMql: MediaQueryList | null = null
let compactMql: MediaQueryList | null = null
let studioKeysAttached = false

function onWideMediaChange(e: MediaQueryListEvent) {
  isWideDesktop.value = e.matches
}

function onDockRightMediaChange(e: MediaQueryListEvent) {
  canDockRight.value = e.matches
}

function onCompactShellMediaChange(e: MediaQueryListEvent) {
  isCompactShell.value = e.matches
  if (!e.matches) mobileNavOpen.value = false
}

function onCompactMediaChange(e: MediaQueryListEvent) {
  compactViewport.value = e.matches
  if (!e.matches) navPeekOpen.value = false
}

const section = computed<WorkspaceSection>(() => {
  const s = route.meta.section as WorkspaceSection | undefined
  if (
    s === 'actor' ||
    s === 'models' ||
    s === 'platforms' ||
    s === 'runtime' ||
    s === 'settings' ||
    s === 'plugins' ||
    s === 'studio-graph' ||
    s === 'studio-lab' ||
    s === 'studio-benchmark'
  ) {
    return s
  }
  return 'actor'
})

const isStudio = computed(() => section.value.startsWith('studio-'))
const isGraphCanvas = computed(() => section.value === 'studio-graph')
const isPromptsSurface = computed(
  () => section.value === 'actor' && store.activeActorMode === 'prompts',
)
const showWebuiInspector = computed(
  () =>
    inspectorOpen.value &&
    !isStudio.value &&
    (isPromptsSurface.value || section.value === 'runtime' || section.value === 'plugins'),
)
const showStudioRightPanel = computed(() => {
  if (section.value === 'studio-lab') {
    if (labMode.value === 'blind') return false
    return studioLayout.labPreviewOpen
  }
  if (section.value === 'studio-benchmark') {
    return studioLayout.benchmarkDetailOpen
  }
  return false
})
const showAnyRightPanel = computed(() => showWebuiInspector.value || showStudioRightPanel.value)
const rightPanelDocked = computed(() => !isGraphCanvas.value && canDockRight.value)
const showRightOverlaySheet = computed(() => !isGraphCanvas.value && showAnyRightPanel.value && !canDockRight.value)
const showCompactLeftDrawer = computed(() => !isGraphCanvas.value && isCompactShell.value && mobileNavOpen.value)

function closeActiveRightPanel() {
  if (!isStudio.value && inspectorOpen.value) {
    inspectorOpen.value = false
  } else if (section.value === 'studio-lab' && studioLayout.labPreviewOpen) {
    studioLayout.labPreviewOpen = false
  } else if (section.value === 'studio-benchmark' && studioLayout.benchmarkDetailOpen) {
    studioLayout.benchmarkDetailOpen = false
  }
}

const SECTION_PATHS: Record<WorkspaceSection, string> = {
  actor: '/actor',
  models: '/models',
  platforms: '/platforms',
  runtime: '/runtime',
  settings: '/settings',
  plugins: '/plugins',
  'studio-graph': '/studio/graph',
  'studio-lab': '/studio/lab',
  'studio-benchmark': '/studio/benchmark',
}

function go(next: WorkspaceSection) {
  navPeekOpen.value = false
  mobileNavOpen.value = false
  void router.push(SECTION_PATHS[next])
}

function onLocateTurn() {
  if (section.value !== 'runtime') go('runtime')
  inspectorOpen.value = true
}

function onJumpConfigIssue(issue: ValidationIssue) {
  if (issue.section === 'actor') {
    store.selectActorProfile()
    if (section.value !== 'actor') void router.push('/actor')
  } else if (issue.section === 'actor_context') {
    store.selectActorContext()
    if (section.value !== 'actor') void router.push('/actor')
  } else if (issue.section === 'providers' || issue.section === 'models') {
    store.selectModelsTab(issue.section)
    if (section.value !== 'models') void router.push('/models')
  } else if (issue.section === 'napcat') {
    store.selectPlatformTab('napcat')
    if (section.value !== 'platforms') void router.push('/platforms')
  } else if (issue.section === 'application') {
    store.selectSettingsTab('application')
    if (section.value !== 'settings') void router.push('/settings')
  }
  store.configDiffOpen = false
  window.setTimeout(() => {
    const el = document.querySelector<HTMLElement>(`[data-field-path="${issue.path}"]`)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' })
      el.focus()
    } else {
      configViewRef.value?.focusField(issue)
    }
  }, 80)
}

function openNavPeek() {
  clearTimeout(peekCloseTimer)
  navPeekOpen.value = true
}

function scheduleNavPeekClose() {
  clearTimeout(peekCloseTimer)
  peekCloseTimer = window.setTimeout(() => {
    navPeekOpen.value = false
  }, 180)
}

function pinLeftNavExpanded() {
  clearTimeout(peekCloseTimer)
  if (compactViewport.value) {
    navPeekOpen.value = !navPeekOpen.value
    return
  }
  navPeekOpen.value = false
  studioLayout.leftTucked = false
}

function showPureCanvasHint() {
  clearTimeout(pureHintTimer)
  pureHintVisible.value = true
  pureHintTimer = window.setTimeout(() => {
    pureHintVisible.value = false
  }, 2400)
}

function setStudioKeyListener(active: boolean) {
  if (active && !studioKeysAttached) {
    window.addEventListener('keydown', dispatchKey)
    studioKeysAttached = true
  } else if (!active && studioKeysAttached) {
    window.removeEventListener('keydown', dispatchKey)
    studioKeysAttached = false
  }
}

watch(
  section,
  (next) => {
    if (next === 'studio-graph') workspace.value = 'graph'
    else if (next === 'studio-lab') workspace.value = 'lab'
    else if (next === 'studio-benchmark') workspace.value = 'benchmark'

    if (next !== 'studio-graph') {
      if (graphMountRaf) {
        cancelAnimationFrame(graphMountRaf)
        graphMountRaf = 0
      }
      graphMountActive.value = false
      graphCanvasReady.value = false
      focusLevel.value = 0
      navPeekOpen.value = false
      pureHintVisible.value = false
      clearTimeout(pureHintTimer)
    } else {
      // Frame 0 commits immediately with the calm loading veil; mount Vue Flow on frame 1
      graphCanvasReady.value = false
      graphMountActive.value = false
      if (graphMountRaf) cancelAnimationFrame(graphMountRaf)
      graphMountRaf = requestAnimationFrame(() => {
        graphMountRaf = 0
        if (section.value === 'studio-graph') {
          graphMountActive.value = true
        }
      })
    }

    setStudioKeyListener(next.startsWith('studio-'))
  },
  { immediate: true },
)

function resolveLeaveDecision(allow: boolean) {
  const resolver = pendingLeaveResolve
  pendingLeaveResolve = null
  leaveSaveError.value = null
  leaveSaving.value = false
  leaveDialogOpen.value = false
  resolver?.(allow)
}

function requestGraphLeaveConfirmation(): Promise<boolean> {
  if (pendingLeaveResolve) {
    pendingLeaveResolve(false)
    pendingLeaveResolve = null
  }
  leaveSaveError.value = null
  leaveSaving.value = false
  leaveDialogOpen.value = true
  return new Promise<boolean>((resolve) => {
    pendingLeaveResolve = resolve
  })
}

async function onLeaveSaveAndContinue() {
  if (leaveSaving.value) return
  leaveSaving.value = true
  leaveSaveError.value = null
  const ok = await saveActiveGraph()
  leaveSaving.value = false
  if (!ok) {
    leaveSaveError.value = '保存失败，已保留当前草稿，未离开节点编辑器。'
    return
  }
  resolveLeaveDecision(true)
}

function onLeaveDiscard() {
  discardActiveGraph()
  resolveLeaveDecision(true)
}

function onLeaveCancel() {
  resolveLeaveDecision(false)
}

watch(leaveDialogOpen, (isOpen) => {
  if (!isOpen && pendingLeaveResolve) {
    resolveLeaveDecision(false)
  }
})

function guardLeavingGraph(fromSection?: unknown, toSection?: unknown): boolean | Promise<boolean> {
  if (fromSection !== 'studio-graph' || toSection === 'studio-graph') return true
  if (!isActiveGraphDirty()) return true
  return requestGraphLeaveConfirmation()
}

onBeforeRouteUpdate((to, from) => guardLeavingGraph(from.meta.section, to.meta.section))
onBeforeRouteLeave((to, from) => guardLeavingGraph(from.meta.section, to.meta.section))

function onBeforeUnload(e: BeforeUnloadEvent) {
  if (isGraphCanvas.value && isActiveGraphDirty()) {
    e.preventDefault()
    e.returnValue = ''
  }
}

watch(
  () => route.query.graph,
  (raw) => {
    if (raw === undefined || raw === null) return
    const parsed = Number(Array.isArray(raw) ? raw[0] : raw)
    if (Number.isInteger(parsed) && parsed >= 0 && parsed < graphNames.length) {
      graphId.value = parsed
    }
  },
  { immediate: true },
)

watch(focusLevel, (level) => {
  if (level === 2) {
    showPureCanvasHint()
  } else {
    clearTimeout(pureHintTimer)
    pureHintVisible.value = false
  }
})

function onKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key === '\\') {
    e.preventDefault()
    if (isGraphCanvas.value) {
      if (e.shiftKey) {
        focusLevel.value = focusLevel.value === 2 ? 0 : 2
      } else {
        focusLevel.value = focusLevel.value === 1 ? 0 : 1
      }
      return
    }
    if (
      !isStudio.value &&
      (isPromptsSurface.value || section.value === 'runtime' || section.value === 'plugins')
    ) {
      inspectorOpen.value = !inspectorOpen.value
    } else if (section.value === 'studio-lab' && labMode.value !== 'blind') {
      studioLayout.labPreviewOpen = !studioLayout.labPreviewOpen
    } else if (section.value === 'studio-benchmark') {
      studioLayout.benchmarkDetailOpen = !studioLayout.benchmarkDetailOpen
    }
    return
  }

  if (e.key === 'Escape') {
    if (isGraphCanvas.value && focusLevel.value > 0 && !e.defaultPrevented && !openKeys.value) {
      focusLevel.value = 0
      return
    }
    if (!e.defaultPrevented && showCompactLeftDrawer.value) {
      mobileNavOpen.value = false
      return
    }
    if (!canDockRight.value && !e.defaultPrevented && showAnyRightPanel.value) {
      closeActiveRightPanel()
    }
  }
}

onMounted(() => {
  setStudioEmbedded(true)
  setWorkspaceNavigator((next: Workspace) => {
    void router.push(`/studio/${next}`)
  })
  setNoticeHandler((title: string) => {
    toast.push({ title, tone: 'neutral' })
  })
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('beforeunload', onBeforeUnload)
  wideMql = window.matchMedia('(min-width: 1840px)')
  isWideDesktop.value = wideMql.matches
  wideMql.addEventListener('change', onWideMediaChange)
  dockRightMql = window.matchMedia('(min-width: 1200px)')
  canDockRight.value = dockRightMql.matches
  dockRightMql.addEventListener('change', onDockRightMediaChange)
  compactShellMql = window.matchMedia('(max-width: 899px)')
  isCompactShell.value = compactShellMql.matches
  compactShellMql.addEventListener('change', onCompactShellMediaChange)
  compactMql = window.matchMedia('(max-width: 1023px)')
  compactViewport.value = compactMql.matches
  compactMql.addEventListener('change', onCompactMediaChange)
})

onBeforeUnmount(() => {
  if (graphMountRaf) cancelAnimationFrame(graphMountRaf)
  if (pendingLeaveResolve) resolveLeaveDecision(false)
  clearTimeout(peekCloseTimer)
  clearTimeout(pureHintTimer)
  setStudioKeyListener(false)
  setWorkspaceNavigator(null)
  setNoticeHandler(null)
  setStudioEmbedded(false)
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('beforeunload', onBeforeUnload)
  wideMql?.removeEventListener('change', onWideMediaChange)
  dockRightMql?.removeEventListener('change', onDockRightMediaChange)
  compactShellMql?.removeEventListener('change', onCompactShellMediaChange)
  compactMql?.removeEventListener('change', onCompactMediaChange)
  compactViewport.value = false
  graphCanvasReady.value = false
})
</script>

<template>
  <!-- Single Persistent AppShell Root: ONE AppTopBar (#primary) never unmounts across WebUI & Studio switches -->
  <div class="lunia-dot-bg relative flex h-screen w-screen flex-col overflow-hidden text-[var(--text-primary)]">
    <div
      :data-right-open="!isGraphCanvas && showAnyRightPanel ? 'true' : 'false'"
      :data-right-mode="rightPanelDocked ? 'docked' : 'sheet'"
      :class="
        isGraphCanvas
          ? 'relative h-full w-full flex-1 overflow-hidden'
          : 'command-grid mx-auto grid min-h-0 w-full flex-1 grid-rows-[auto_minmax(0,1fr)] gap-y-4 px-4 pt-4 pb-5 sm:px-5 sm:pt-5 sm:pb-6'
      "
    >
      <!-- Persistent Top Floating Toolbar (Always mounted FIRST in DOM so #primary Teleport is 100% deterministic) -->
      <header
        v-show="!isGraphCanvas || focusLevel < 2"
        :class="
          isGraphCanvas
            ? 'pointer-events-none fixed inset-x-0 top-5 z-[var(--z-toolbar)] flex justify-center px-4'
            : isCompactShell
              ? 'col-start-1 row-start-1 flex min-w-0 items-center justify-between gap-2'
              : 'col-start-2 row-start-1 flex min-w-0 items-center justify-center'
        "
      >
        <button
          v-if="!isGraphCanvas && isCompactShell"
          type="button"
          aria-label="打开导航栏"
          :aria-expanded="mobileNavOpen"
          class="lunia-press inline-flex h-[var(--toolbar-height)] shrink-0 items-center gap-2 rounded-[var(--radius-toolbar)] border border-[var(--border-float)] bg-[var(--surface-panel)] px-3 text-[length:var(--font-size-nav-2)] text-[var(--text-primary)] shadow-[var(--shadow-toolbar)] hover:border-[var(--border-strong)]"
          @click="mobileNavOpen = !mobileNavOpen"
        >
          <Menu class="h-4 w-4 text-[var(--text-secondary)]" :stroke-width="1.9" />
          <span class="lunia-title hidden text-[length:var(--font-size-nav-2)] text-[var(--accent-primary)] sm:inline">Lunia</span>
        </button>

        <div
          :class="
            isGraphCanvas
              ? 'pointer-events-auto'
              : isCompactShell
                ? 'min-w-0 max-w-full overflow-x-auto py-0.5'
                : 'min-w-0 max-w-full'
          "
        >
          <AppTopBar
            :section="section"
            :inspector-open="showWebuiInspector"
            @toggle-inspector="inspectorOpen = !inspectorOpen"
            @jump-config-issue="onJumpConfigIssue"
          />
        </div>
      </header>

      <!-- Left Navigation Rail: In-Flow Column on >=900px; Slide-Over Drawer on <900px; Floating D1/D2 in Graph Canvas -->
      <div
        v-if="!isGraphCanvas && showCompactLeftDrawer"
        aria-hidden="true"
        class="fixed inset-0 z-[var(--z-inspector)] bg-[var(--scrim)]"
        @click="mobileNavOpen = false"
      />
      <div
        v-show="isGraphCanvas ? focusLevel === 0 : !isCompactShell || mobileNavOpen"
        :class="
          isGraphCanvas
            ? 'fixed top-5 left-4 z-[var(--z-panel)]'
            : isCompactShell
              ? 'fixed top-4 bottom-5 left-4 z-[calc(var(--z-inspector)+1)] w-[min(228px,calc(100vw-2rem))] overflow-y-auto px-1 py-1'
              : 'command-left-rail col-start-1 row-start-2 min-h-0 max-h-full self-start overflow-y-auto -mx-3 px-3 -my-2 py-2'
        "
      >
        <div
          v-if="!isGraphCanvas || !effectiveLeftTucked"
          :class="isGraphCanvas ? 'graph-left-rail max-h-[calc(100vh-110px)] w-[214px] overflow-y-auto -mx-2 px-2 py-1' : ''"
        >
          <AppLeftNav
            :section="section"
            :can-collapse="isGraphCanvas"
            @navigate="go"
            @collapse="studioLayout.leftTucked = true"
            @preload-graph="preloadStudioGraph"
          />
        </div>

        <div
          v-else
          class="relative"
          @mouseenter="openNavPeek"
          @mouseleave="scheduleNavPeekClose"
        >
          <button
            type="button"
            aria-label="展开主导航栏"
            class="lunia-press inline-flex h-[42px] items-center gap-2 rounded-[var(--radius-toolbar)] border border-[var(--border-float)] bg-[var(--surface-panel)] px-3 text-[length:var(--font-size-nav-2)] text-[var(--text-primary)] shadow-[var(--shadow-toolbar)] hover:border-[var(--border-strong)]"
            @click="pinLeftNavExpanded"
          >
            <span class="lunia-title text-[length:var(--font-size-nav-1)] text-[var(--accent-primary)]">Lunia</span>
            <PanelLeftOpen class="h-4 w-4 text-[var(--text-muted)]" :stroke-width="1.8" />
          </button>

          <Transition name="lunia-fade">
            <div
              v-if="navPeekOpen"
              class="absolute top-[50px] left-0 z-[var(--z-popover)] max-h-[calc(100vh-92px)] w-[214px] overflow-y-auto -mx-2 px-2 py-1"
              @mouseenter="openNavPeek"
              @mouseleave="scheduleNavPeekClose"
            >
              <AppLeftNav
                :section="section"
                :can-collapse="false"
                @navigate="go"
                @preload-graph="preloadStudioGraph"
              />
            </div>
          </Transition>
        </div>

        <!-- Modified T2 Canvas Toolbar Teleport Dock (Directly below Left Nav in D1; glides up in D2) -->
        <div
          v-show="isGraphCanvas && focusLevel === 0"
          id="studio-left-dock"
          class="studio-scope mt-3"
        />
      </div>

      <!-- Full-bleed Vue Flow Canvas (D1/D2 toggles NEVER resize canvas or shift coordinates) -->
      <div v-if="isGraphCanvas" class="graph-stage-contain absolute inset-0 flex flex-col">
        <StudioGraphView v-if="graphMountActive" />

        <!-- Composite-only Loading Veil: instant Frame-0 feedback, zero artificial wait, fades cleanly once fitView settles -->
        <Transition name="lunia-veil">
          <div
            v-if="!graphCanvasReady"
            role="status"
            aria-live="polite"
            class="lunia-dot-bg pointer-events-none absolute inset-0 z-[20] flex items-center justify-center"
          >
            <div
              class="inline-flex items-center gap-2.5 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--surface-panel)] px-4 py-2.5 text-[length:var(--font-size-ui)] text-[var(--text-secondary)] shadow-[var(--shadow-card)]"
            >
              <Loader2 class="h-4 w-4 animate-spin text-[var(--accent-primary)]" :stroke-width="1.8" />
              <span>正在准备画布…</span>
            </div>
          </div>
        </Transition>
      </div>

      <!-- Centered Focal Card (WebUI Pages + Studio Lab + Studio Benchmark) -->
      <LFloatingPanel
        v-else
        as="main"
        class="row-start-2 flex min-h-0 min-w-0 w-full flex-col overflow-hidden"
        :class="isCompactShell ? 'col-start-1' : 'col-start-2'"
      >
        <PromptsView
          v-if="section === 'actor' && store.activeActorMode === 'prompts'"
          @toggle-inspector="inspectorOpen = !inspectorOpen"
        />
        <ConfigView
          v-else-if="section === 'actor' && store.activeActorMode === 'context'"
          ref="configViewRef"
          section-override="actor_context"
        />
        <ConfigView
          v-else-if="section === 'actor'"
          ref="configViewRef"
          section-override="actor"
        />
        <ConfigView
          v-else-if="section === 'models'"
          ref="configViewRef"
          :section-override="store.activeModelsTab"
        />
        <ConfigView
          v-else-if="section === 'platforms'"
          ref="configViewRef"
          :section-override="store.activePlatformTab"
        />
        <LogStreamView v-else-if="section === 'runtime'" @locate-turn="onLocateTurn" />
        <ConfigView
          v-else-if="section === 'settings' && store.activeSettingsTab === 'application'"
          ref="configViewRef"
          section-override="application"
        />
        <SettingsView v-else-if="section === 'settings'" />
        <PluginsView v-else-if="section === 'plugins' && isMockMode" @open-detail="inspectorOpen = true" />
        <StudioLabView v-else-if="section === 'studio-lab' && isMockMode" />
        <StudioBenchmarkView v-else-if="section === 'studio-benchmark' && isMockMode" />
      </LFloatingPanel>

      <!-- Explicit Scrim for Right Overlay Sheet on narrow viewports (<1200px) so sheet degradation is unmistakable and dismissible -->
      <div
        v-if="showRightOverlaySheet"
        aria-hidden="true"
        data-right-scrim="true"
        class="fixed inset-0 z-[var(--z-inspector)] bg-[var(--scrim)]"
        @click="closeActiveRightPanel"
      />

      <!-- Right Floating Inspector Panel: In-Flow col-start-3 on >=1200px (ZERO main occlusion); Modal Sheet on <1200px -->
      <div
        v-show="!isGraphCanvas && showAnyRightPanel"
        :class="
          rightPanelDocked
            ? 'col-start-3 row-start-2 min-h-0 min-w-0 overflow-hidden'
            : 'fixed top-[76px] right-4 bottom-5 z-[calc(var(--z-inspector)+1)] w-[min(400px,calc(100vw-2rem))] overflow-hidden sm:top-[80px] sm:right-5 sm:bottom-6'
        "
      >
        <LFloatingPanel
          as="aside"
          surface="app"
          :elevation="rightPanelDocked ? 'card' : 'float'"
          aria-label="悬浮检查器"
          class="flex h-full w-full flex-col overflow-hidden"
        >
          <template v-if="showWebuiInspector">
            <ContextPreviewPane
              v-if="isPromptsSurface"
              :show-close="true"
              @close="inspectorOpen = false"
            />
            <TurnInspectorPane
              v-else-if="section === 'runtime'"
              :show-close="true"
              @close="inspectorOpen = false"
            />
            <PluginDetailPane
              v-else-if="section === 'plugins'"
              :show-close="true"
              @close="inspectorOpen = false"
            />
          </template>
          <!-- Persistent Teleport Target for Lab Preview / Actor Snapshot / Capability Decision / Benchmark Sample Detail -->
          <div
            v-show="isStudio"
            id="studio-right-panel"
            class="studio-scope flex h-full min-h-0 w-full flex-col overflow-hidden"
          />
        </LFloatingPanel>
      </div>
    </div>

    <!-- Pure Canvas Mode (Ctrl+Shift+\) Top-Right Hover Hotspot + Auto-Fading Exit Pill -->
    <div
      v-if="isGraphCanvas && focusLevel === 2"
      class="fixed top-0 right-0 z-[var(--z-toolbar)] h-16 w-52 p-4 text-right"
      @mouseenter="pureHintVisible = true"
      @mouseleave="showPureCanvasHint"
    >
      <Transition name="lunia-fade">
        <button
          v-if="pureHintVisible"
          type="button"
          class="lunia-press inline-flex h-[34px] items-center gap-2 rounded-[var(--radius-ctrl)] border border-[var(--border-float)] bg-[var(--surface-panel)] px-3 text-[length:var(--font-size-sm)] text-[var(--text-secondary)] shadow-[var(--shadow-toolbar)] hover:text-[var(--text-primary)]"
          @click="focusLevel = 0"
        >
          <span>退出专注</span>
          <kbd
            class="rounded-[var(--radius-xs)] border border-[var(--border-default)] bg-[var(--surface-app)] px-1.5 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
          >
            Esc
          </kbd>
          <X class="h-3.5 w-3.5 text-[var(--text-muted)]" />
        </button>
      </Transition>
    </div>

    <!-- Lazy Studio Shortcuts Dialog (accessible from Graph/Lab/Benchmark) -->
    <div v-if="isStudio && openKeys" class="studio-scope">
      <StudioKeysDialog @close="openKeys = false" />
    </div>

    <!-- Unsaved Graph Leave Confirmation Dialog -->
    <LDialog
      v-model:open="leaveDialogOpen"
      title="保存工作流修改？"
      :description="`「${graphNames[graphId] ?? '当前工作流'}」存在尚未保存的更改。`"
      width-class="max-w-md"
    >
      <div v-if="leaveSaveError" role="alert" class="flex items-start gap-2 rounded-[var(--radius-ctrl)] border border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-3.5 py-2.5 text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
        <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ leaveSaveError }}</span>
      </div>

      <template #footer>
        <div class="flex w-full items-center justify-between gap-2">
          <LButton variant="danger" size="sm" :disabled="leaveSaving" @click="onLeaveDiscard">
            放弃修改
          </LButton>
          <div class="flex items-center gap-2">
            <LButton variant="ghost" size="sm" :disabled="leaveSaving" @click="onLeaveCancel">
              取消
            </LButton>
            <LButton variant="primary" size="sm" :loading="leaveSaving" @click="onLeaveSaveAndContinue">
              保存并离开
            </LButton>
          </div>
        </div>
      </template>
    </LDialog>
  </div>
</template>

<style scoped>
/* Mobile / Compact (<900px): Single-column main card; left nav collapses into drawer */
.command-grid {
  --shell-left-w: 204px;
  --shell-right-w: clamp(320px, 26vw, 400px);
  max-width: 100%;
  grid-template-columns: minmax(0, 1fr);
  column-gap: 0;
}

.command-left-rail {
  width: calc(var(--shell-left-w) + 24px);
}

.graph-left-rail {
  animation: lunia-left-glide var(--dur-choreo, 260ms) var(--ease-choreo, cubic-bezier(0.22, 1, 0.36, 1));
}

.graph-stage-contain {
  contain: layout style;
}

.lunia-veil-enter-active {
  transition: opacity 70ms ease-out;
}
.lunia-veil-leave-active {
  transition: opacity 150ms var(--ease-out, cubic-bezier(0.22, 1, 0.36, 1));
}
.lunia-veil-enter-from,
.lunia-veil-leave-to {
  opacity: 0;
}

@keyframes lunia-left-glide {
  from {
    opacity: 0.72;
    transform: translateX(18px);
  }
  to {
    opacity: 1;
    transform: translateX(0);
  }
}

/* Medium (900px..1199px): Left rail + main workspace; right inspector degrades cleanly to modal sheet with scrim */
@media (min-width: 900px) {
  .command-grid {
    --shell-left-w: 200px;
    max-width: 1280px;
    grid-template-columns: var(--shell-left-w) minmax(0, 1fr);
    column-gap: 16px;
  }
}

/* Desktop Docked (1200px..1839px — covers 1080p@150%, 1366, 1440, 1080p@125%, 2.5K@150%):
   When right inspector opens, allocates an explicit in-flow 3rd column so main card is NEVER occluded */
@media (min-width: 1200px) {
  .command-grid {
    --shell-left-w: 204px;
    --shell-right-w: clamp(320px, 26vw, 400px);
    max-width: 1320px;
    grid-template-columns: var(--shell-left-w) minmax(0, 1fr);
    column-gap: 16px;
  }

  .command-grid[data-right-open='true'] {
    max-width: 1760px;
    grid-template-columns: var(--shell-left-w) minmax(0, 1fr) var(--shell-right-w);
  }
}

@media (min-width: 1440px) {
  .command-grid {
    --shell-left-w: 212px;
    --shell-right-w: clamp(360px, 25vw, 400px);
    max-width: 1340px;
    column-gap: 18px;
  }

  .command-grid[data-right-open='true'] {
    max-width: 1760px;
    grid-template-columns: var(--shell-left-w) minmax(0, 1fr) var(--shell-right-w);
  }
}

/* Wide Desktop (>=1840px): Symmetric 3-column focal centering (toggling inspector never shifts main card) */
@media (min-width: 1840px) {
  .command-grid,
  .command-grid[data-right-open='true'] {
    --shell-left-w: 218px;
    max-width: 1840px;
    grid-template-columns: 400px minmax(0, 960px) 400px;
    column-gap: 20px;
  }

  .command-left-rail {
    justify-self: end;
  }
}

@media (min-width: 2240px) {
  .command-grid,
  .command-grid[data-right-open='true'] {
    --shell-left-w: 224px;
    max-width: 1920px;
    grid-template-columns: 420px minmax(0, 1000px) 420px;
    column-gap: 22px;
  }

  .command-left-rail {
    justify-self: end;
  }
}

@media (prefers-reduced-motion: reduce) {
  .graph-left-rail {
    animation: none;
  }
}
</style>
