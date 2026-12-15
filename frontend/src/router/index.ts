import { createRouter, createWebHistory } from 'vue-router'
import { features } from './features'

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

router.afterEach(to => { document.title = String(to.name) + ' · 学习搭子' })
