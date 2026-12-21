import { createRouter, createWebHistory } from 'vue-router'
import { isMockMode } from '@/config/runtimeMode'
import AppShell from '@/layouts/AppShell.vue'
import { useAuthStore } from '@/stores/authStore'
import { useSystemStore } from '@/stores/systemStore'

const OFFICIAL_HIDDEN_SECTIONS = new Set([
  'plugins',
  'studio-graph',
  'studio-lab',
  'studio-benchmark',
])

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/prompts' },
    { path: '/prompts', name: 'prompts', component: AppShell, meta: { section: 'prompts' } },
    { path: '/config', name: 'config', component: AppShell, meta: { section: 'config' } },
    { path: '/runtime', name: 'runtime', component: AppShell, meta: { section: 'runtime' } },
    { path: '/settings', name: 'settings', component: AppShell, meta: { section: 'settings' } },
    { path: '/plugins', name: 'plugins', component: AppShell, meta: { section: 'plugins' } },
    {
      path: '/studio',
      redirect: (to) => (isMockMode ? { path: '/studio/graph', query: to.query } : '/prompts'),
    },
    { path: '/studio/graph', name: 'studio-graph', component: AppShell, meta: { section: 'studio-graph' } },
    { path: '/studio/lab', name: 'studio-lab', component: AppShell, meta: { section: 'studio-lab' } },
    { path: '/studio/benchmark', name: 'studio-benchmark', component: AppShell, meta: { section: 'studio-benchmark' } },
    {
      path: '/login',
      name: 'login',
      component: () => import('@/features/auth/LoginView.vue'),
    },
    // Backward-compatible redirects from prototype Command route
    { path: '/r/command', redirect: '/prompts' },
    { path: '/r/command/:section(prompts|config|runtime)', redirect: (to) => `/${String(to.params.section)}` },
    { path: '/:pathMatch(.*)*', redirect: '/prompts' },
  ],
})

router.beforeEach(async (to) => {
  // 1. Official Mode feature boundary: block direct URL visits to hidden prototypes BEFORE async chunks load
  const targetSection = typeof to.meta.section === 'string' ? to.meta.section : ''
  if (!isMockMode && OFFICIAL_HIDDEN_SECTIONS.has(targetSection)) {
    return { path: '/prompts', replace: true }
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
      query: to.fullPath !== '/prompts' ? { redirect: to.fullPath } : undefined,
      replace: true,
    }
  }

  // 3. Real M1 session verification (HttpOnly Cookie)
  if (system.capabilities.auth) {
    const authed = await auth.restoreSession()
    if (!authed && to.name !== 'login') {
      return {
        name: 'login',
        query: to.fullPath !== '/prompts' ? { redirect: to.fullPath } : undefined,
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
      return { path: '/prompts', replace: true }
    }
  }

  return true
})
