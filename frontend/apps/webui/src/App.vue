<script setup lang="ts">
import { TooltipProvider } from 'reka-ui'
import { onBeforeUnmount, onMounted, watch } from 'vue'
import { RouterView, useRoute, useRouter } from 'vue-router'
import { LToastHost } from '@lunia/ui'
import LCommandPalette from '@/components/workspace/LCommandPalette.vue'
import ShortcutsDialog from '@/components/workspace/ShortcutsDialog.vue'
import { isMockMode } from '@/config/runtimeMode'
import { useAuthStore } from '@/stores/authStore'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useSystemStore } from '@/stores/systemStore'
import { useToastStore } from '@/stores/toastStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { WorkspaceSection } from '@/types/lunia'

const store = useWorkspaceStore()
const auth = useAuthStore()
const system = useSystemStore()
const runtime = useRuntimeStore()
const toast = useToastStore()
const router = useRouter()
const route = useRoute()

function currentSection(): WorkspaceSection | null {
  const s = route.meta.section as WorkspaceSection | undefined
  return s ?? null
}

function onGlobalKeydown(e: KeyboardEvent) {
  const target = e.target as HTMLElement | null
  const inEditable =
    target?.tagName === 'INPUT' ||
    target?.tagName === 'TEXTAREA' ||
    target?.tagName === 'SELECT' ||
    Boolean(target?.closest('.cm-editor'))

  const sec = currentSection()
  // Allow standalone login views to handle their own keyboard input cleanly
  if (!sec) return
  const isStudio = sec.startsWith('studio-')

  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    store.commandOpen = !store.commandOpen
    return
  }

  // Let Studio routes own Ctrl+S, Ctrl+D, ?, and canvas/lab/benchmark shortcuts
  if (isStudio) return

  const isPromptView = sec === 'actor' && store.activeActorMode === 'prompts'
  const isConfigView =
    (sec === 'actor' && (store.activeActorMode === 'profile' || store.activeActorMode === 'context')) ||
    sec === 'models' ||
    sec === 'platforms' ||
    (sec === 'settings' && store.activeSettingsTab === 'application')

  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    if (isConfigView) {
      if (store.configDirty && store.configValidation.valid && !store.hasLocalYamlErrors) {
        void store.saveConfig()
      }
    } else if (isPromptView) {
      if (store.activePromptDoc) {
        if (store.dirtyPromptIds.has(store.activePromptDoc.id)) {
          void store.savePromptDoc(store.activePromptDoc.id)
        }
      } else if (isMockMode && store.injectionsDirty) {
        void store.saveInjections()
      }
    }
    return
  }

  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'd') {
    if (isPromptView && store.activePromptDoc) {
      e.preventDefault()
      store.promptDiffOpen = !store.promptDiffOpen
    } else if (isConfigView && store.draftConfig) {
      e.preventDefault()
      store.configDiffOpen = !store.configDiffOpen
    }
    return
  }

  if (!inEditable && e.key === '?') {
    e.preventDefault()
    store.shortcutsOpen = !store.shortcutsOpen
    return
  }

  if (e.altKey && !e.ctrlKey && !e.metaKey) {
    const k = e.key.toLowerCase()
    if (k === 'q') {
      e.preventDefault()
      void router.push('/actor')
    } else if (k === 'w') {
      e.preventDefault()
      void router.push('/models')
    } else if (k === 'e') {
      e.preventDefault()
      void router.push('/platforms')
    } else if (k === 'r') {
      e.preventDefault()
      void router.push('/runtime')
    } else if (k === 't') {
      e.preventDefault()
      void router.push('/settings')
    }
  }
}

let lifecycleEpoch = 0
let inFlightRecovery: Promise<void> | null = null
let inFlightEpoch = -1
let recoveryRunSeq = 0
let inFlightRunId = 0

function resolveSafePostLoginTarget(): string {
  const raw = Array.isArray(route.query.redirect) ? route.query.redirect[0] : route.query.redirect
  if (
    typeof raw === 'string' &&
    raw.startsWith('/') &&
    !raw.startsWith('//') &&
    raw !== '/login' &&
    !raw.startsWith('/plugins') &&
    !raw.startsWith('/studio')
  ) {
    return raw
  }
  return '/actor'
}

/** Unified recovery for BFCache pageshow, browser online, backoff probe, and WS transport activity. */
async function recoverConnection(reason: 'bfcache' | 'online' | 'backoff' | 'transport'): Promise<void> {
  if (isMockMode) {
    if (reason === 'bfcache') {
      void runtime.refresh()
    }
    return
  }
  const epoch = lifecycleEpoch
  if (inFlightRecovery && inFlightEpoch === epoch) return inFlightRecovery

  const runId = ++recoveryRunSeq
  inFlightEpoch = epoch
  inFlightRunId = runId
  const run = (async () => {
    try {
      const healthy = await system.probe()
      if (epoch !== lifecycleEpoch || !healthy) return

      if (system.capabilities.auth) {
        const wasAuthed = auth.isAuthenticated
        const outcome = await auth.verifySession()
        if (epoch !== lifecycleEpoch) return

        if (outcome === 'unreachable') {
          system.markUnreachable(auth.sessionError ?? undefined)
          runtime.stopPolling()
          return
        }

        if (outcome === 'unauthenticated') {
          if (wasAuthed || route.name !== 'login') {
            auth.handleSessionExpired(wasAuthed)
          }
          return
        }

        if (route.name === 'login') {
          await router.replace(resolveSafePostLoginTarget())
          if (epoch !== lifecycleEpoch) return
        }
      }

      if (epoch !== lifecycleEpoch) return
      if (auth.isAuthenticated || !system.capabilities.auth) {
        await store.resumeLiveStreams()
        if (epoch !== lifecycleEpoch) return
        await runtime.refresh()
      }
    } finally {
      if (inFlightRunId === runId) {
        inFlightRecovery = null
        inFlightEpoch = -1
      }
    }
  })()

  inFlightRecovery = run
  return run
}

watch(
  () => [auth.isAuthenticated, system.isConnected] as const,
  ([authed, connected]) => {
    if (isMockMode) return
    if (inFlightRecovery) return
    if (authed && connected) {
      void store.resumeLiveStreams()
      void runtime.refresh()
    } else if (!authed) {
      runtime.reset()
      store.resetSessionState()
    }
  },
  { immediate: true },
)

// Clear restart_required banner once runtime settles into `running` after start/restart
watch(
  () => [runtime.status, runtime.settledRunningSeq] as const,
  ([next, seq], [prev, prevSeq]) => {
    if (next === 'running' && (prev === 'starting' || seq > prevSeq)) {
      store.restartRequired = false
    }
  },
)

function onPageHide() {
  lifecycleEpoch += 1
  system.stopRecovery()
  store.disconnectLogStream()
  runtime.stopPolling()
}

function onPageShow(e: PageTransitionEvent) {
  if (!e.persisted) return
  system.resetRecoveryBackoff()
  void recoverConnection('bfcache')
}

function onWindowOnline() {
  if (isMockMode) return
  if (system.managementStatus !== 'connected' || store.logStreamStatus === 'disconnected') {
    system.resetRecoveryBackoff()
    void recoverConnection('online')
  }
}

onMounted(() => {
  system.setRecoveryHandler(() => recoverConnection('backoff'))
  store.setTransportRecoveryHandler(() => recoverConnection('transport'))

  auth.bindUnauthorizedRedirect(() => {
    runtime.reset()
    store.resetSessionState()
    if (route.name !== 'login') {
      void router.replace({
        name: 'login',
        query: route.fullPath !== '/actor' ? { redirect: route.fullPath } : undefined,
      })
    }
  })

  if (isMockMode) {
    void store.init()
    void runtime.refresh()
  }
  window.addEventListener('keydown', onGlobalKeydown)
  window.addEventListener('pagehide', onPageHide)
  window.addEventListener('pageshow', onPageShow)
  window.addEventListener('online', onWindowOnline)
})

onBeforeUnmount(() => {
  lifecycleEpoch += 1
  window.removeEventListener('keydown', onGlobalKeydown)
  window.removeEventListener('pagehide', onPageHide)
  window.removeEventListener('pageshow', onPageShow)
  window.removeEventListener('online', onWindowOnline)
  system.setRecoveryHandler(null)
  store.setTransportRecoveryHandler(null)
  system.stopRecovery()
  store.stopSimulation()
  store.disconnectLogStream()
  runtime.stopPolling()
})
</script>

<template>
  <TooltipProvider :delay-duration="340" :skip-delay-duration="150">
    <RouterView />
    <LCommandPalette />
    <ShortcutsDialog />
    <LToastHost
      :items="toast.items"
      @dismiss="toast.dismiss"
      @pause="toast.pauseAll"
      @resume="toast.resumeAll"
    />
  </TooltipProvider>
</template>
