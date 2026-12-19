import { expect, test } from 'vitest'
import { createPinia } from 'pinia'
import { createSSRApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { renderToString } from 'vue/server-renderer'
import QuestionBankView from './QuestionBankView.vue'

async function render() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/reader/:id', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(QuestionBankView)
  app.use(createPinia())
  app.use(router)
  await router.push('/')
  await router.isReady()
  return renderToString(app)
}

test('question bank shows filters, batch actions and empty state', async () => {
  const html = await render()
  expect(html).toContain('个人题库')
  expect(html).toContain('新增题目')
  expect(html).toContain('导入 JSON')
  expect(html).toContain('导出 JSON')
  expect(html).toContain('批量改难度')
  expect(html).toContain('批量删除')
  expect(html).toContain('搜索题干')
  expect(html).toContain('难度')
  expect(html).toContain('来源')
  expect(html).toContain('暂无题目')
  expect(html).toContain('共 0 题')
  expect(html).not.toContain('<aside')
})
