import { createRouter, createWebHistory } from 'vue-router'
import { api } from '../api/client'
import { useAuth } from '../stores/auth'
import { features } from './features'

const openPaths = new Set(['/login', '/invite', '/password-reset'])

const placeholder = () => import('../views/PlaceholderView.vue')

export const router = createRouter({
  history: createWebHistory(),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    ...features.map(feature => ({
      path: feature.path,
      name: feature.title,
      component: feature.component ?? placeholder,
      props: feature.ready ? false : { feature }
    })),
    { path: '/:pathMatch(.*)*', redirect: '/' }
  ]
})

router.beforeEach(async to => {
  const auth = useAuth()
  if (!auth.ready) {
    try { await auth.load() } catch { auth.ready = true }
  }
  if (auth.mode === 'public' && !auth.user && !openPaths.has(to.path)) return '/login'
  if (to.path !== '/' || auth.user?.role === 'member') return
  try {
    const status = await api<{ onboarded: boolean; models_ready: boolean; library_ready: boolean }>(
      '/api/v1/onboarding'
    )
    if (!status.onboarded && (!status.models_ready || !status.library_ready)) return '/onboarding'
  } catch { /* 读不到引导状态时保留当前页面。 */ }
})

router.afterEach(to => { document.title = String(to.name) + ' · 学习搭子' })
