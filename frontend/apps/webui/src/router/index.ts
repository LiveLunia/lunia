import { createRouter, createWebHistory } from 'vue-router'
import { isMockMode } from '@/config/runtimeMode'
import AppShell from '@/layouts/AppShell.vue'
import { useAuthStore } from '@/stores/authStore'
import { useSystemStore } from '@/stores/systemStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const OFFICIAL_HIDDEN_SECTIONS = new Set([
  'plugins',
  'studio-graph',
  'studio-lab',
  'studio-benchmark',
])

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/actor' },
    { path: '/actor', name: 'actor', component: AppShell, meta: { section: 'actor' } },
    { path: '/models', name: 'models', component: AppShell, meta: { section: 'models' } },
    { path: '/platforms', name: 'platforms', component: AppShell, meta: { section: 'platforms' } },
    { path: '/runtime', name: 'runtime', component: AppShell, meta: { section: 'runtime' } },
    { path: '/settings', name: 'settings', component: AppShell, meta: { section: 'settings' } },
    { path: '/plugins', name: 'plugins', component: AppShell, meta: { section: 'plugins' } },
    {
      path: '/studio',
      redirect: (to) => (isMockMode ? { path: '/studio/graph', query: to.query } : '/actor'),
    },
    { path: '/studio/graph', name: 'studio-graph', component: AppShell, meta: { section: 'studio-graph' } },
    { path: '/studio/lab', name: 'studio-lab', component: AppShell, meta: { section: 'studio-lab' } },
    { path: '/studio/benchmark', name: 'studio-benchmark', component: AppShell, meta: { section: 'studio-benchmark' } },
    {
      path: '/login',
      name: 'login',
      component: () => import('@/features/auth/LoginView.vue'),
    },
    // Backward-compatible redirects from v0.2.0 and prototype routes
    {
      path: '/prompts',
      redirect: () => {
        const ws = useWorkspaceStore()
        ws.activeActorMode = 'prompts'
        return '/actor'
      },
    },
    {
      path: '/config',
      redirect: () => {
        const ws = useWorkspaceStore()
        ws.selectModelsTab('providers')
        return '/models'
      },
    },
    { path: '/r/command', redirect: '/actor' },
    { path: '/r/command/prompts', redirect: '/prompts' },
    { path: '/r/command/config', redirect: '/config' },
    { path: '/r/command/runtime', redirect: '/runtime' },
    { path: '/:pathMatch(.*)*', redirect: '/actor' },
  ],
})

router.beforeEach(async (to) => {
  // 1. Official Mode feature boundary: block direct URL visits to hidden prototypes BEFORE async chunks load
  const targetSection = typeof to.meta.section === 'string' ? to.meta.section : ''
  if (!isMockMode && OFFICIAL_HIDDEN_SECTIONS.has(targetSection)) {
    return { path: '/actor', replace: true }
  }

  if (isMockMode) return true

  // 2. Real M0 management health & capabilities probe
  const system = useSystemStore()
  const auth = useAuthStore()
  await system.init()

  if (!system.isConnected) {
    if (to.name === 'login') return true
    return {
      name: 'login',
      query: to.fullPath !== '/actor' ? { redirect: to.fullPath } : undefined,
      replace: true,
    }
  }

  // 3. Real M1 session verification (HttpOnly Cookie)
  if (system.capabilities.auth) {
    const authed = await auth.restoreSession()
    if (!authed && to.name !== 'login') {
      return {
        name: 'login',
        query: to.fullPath !== '/actor' ? { redirect: to.fullPath } : undefined,
        replace: true,
      }
    }
    if (authed && to.name === 'login') {
      const rawRedirect = Array.isArray(to.query.redirect) ? to.query.redirect[0] : to.query.redirect
      if (
        typeof rawRedirect === 'string' &&
        rawRedirect.startsWith('/') &&
        !rawRedirect.startsWith('//') &&
        rawRedirect !== '/login' &&
        !rawRedirect.startsWith('/plugins') &&
        !rawRedirect.startsWith('/studio')
      ) {
        return { path: rawRedirect, replace: true }
      }
      return { path: '/actor', replace: true }
    }
  }

  return true
})
