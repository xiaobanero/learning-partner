import { expect, test } from 'vitest'
import { createPinia } from 'pinia'
import { createSSRApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { renderToString } from 'vue/server-renderer'
import WrongBookView from './WrongBookView.vue'

async function render() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/reader/:id', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(WrongBookView)
  app.use(createPinia())
  app.use(router)
  await router.push('/')
  await router.isReady()
  return renderToString(app)
}

test('wrong book shows filters, retry action, mastery labels and stats headings', async () => {
  const html = await render()
  expect(html).toContain('错题本')
  expect(html).toContain('开始重练')
  expect(html).toContain('状态')
  expect(html).toContain('未掌握')
  expect(html).toContain('已掌握')
  expect(html).toContain('已剔除')
  expect(html).toContain('错次')
  expect(html).toContain('最近答错')
  expect(html).toContain('暂无错题')
  expect(html).toContain('正确率')
  expect(html).toContain('薄弱知识点')
  expect(html).not.toContain('<aside')
})
