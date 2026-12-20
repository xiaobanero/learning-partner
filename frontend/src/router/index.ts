import { createRouter, createWebHistory } from 'vue-router'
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
})

router.afterEach(to => { document.title = String(to.name) + ' · 学习搭子' })
