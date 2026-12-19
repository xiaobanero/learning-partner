import { expect, test } from 'vitest'
import { createPinia } from 'pinia'
import { createSSRApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { renderToString } from 'vue/server-renderer'
import TodayTasks from '../components/TodayTasks.vue'
import DashboardView from './DashboardView.vue'

async function renderView(component: unknown, props: Record<string, unknown> = {}) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/paths', component: { template: '<div />' } },
      { path: '/libraries/:id', component: { template: '<div />' } },
      { path: '/documents/:id/preview', component: { template: '<div />' } },
      { path: '/wrongbook', component: { template: '<div />' } },
      { path: '/reader/:id', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(component as never, props)
  app.use(createPinia())
  app.use(router)
  await router.push('/')
  await router.isReady()
  return renderToString(app)
}

test('dashboard renders its heading and loading state without the shell sidebar', async () => {
  const html = await renderView(DashboardView)
  expect(html).toContain('工作台')
  expect(html).toContain('正在加载工作台')
  expect(html).toContain('/paths')
  expect(html).not.toContain('<aside')
})

test('today tasks can link to the learning paths page', async () => {
  const html = await renderView(TodayTasks, {
    tasks: [],
    emptyText: '还没有学习计划，先制定一个学习计划',
    planHref: '/paths',
  })
  expect(html).toContain('今日任务')
  expect(html).toContain('还没有学习计划')
  expect(html).toContain('href="/paths"')
})
