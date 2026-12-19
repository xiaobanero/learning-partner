import { expect, test } from 'vitest'
import { createPinia } from 'pinia'
import { createSSRApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { renderToString } from 'vue/server-renderer'
import PathsView from './PathsView.vue'

async function render() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/reader/:id', component: { template: '<div />' } },
      { path: '/quiz', component: { template: '<div />' } },
      { path: '/wrongbook', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(PathsView)
  app.use(createPinia())
  app.use(router)
  await router.push('/')
  await router.isReady()
  return renderToString(app)
}

test('paths view shows goal form, accessible labels and empty state', async () => {
  const html = await render()
  expect(html).toContain('学习路径')
  expect(html).toContain('学习目标')
  expect(html).toContain('当前水平')
  expect(html).toContain('每日分钟数')
  expect(html).toContain('开始日期')
  expect(html).toContain('结束日期')
  expect(html).toContain('联动错题本')
  expect(html).toContain('生成学习路径')
  expect(html).toContain('暂无学习路径')
  expect(html).not.toContain('<aside')
})
