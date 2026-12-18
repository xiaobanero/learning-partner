import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter } from 'vue-router'
import GraphNodeDrawer from './GraphNodeDrawer.vue'

const node = {
  id: 'shared:松柏', name: '松柏', type: '概念', description: '松柏说明', degree: 1,
  manual: true,
  sources: [{ document_id: 'd1', chunk_id: 'c1', title: '共享资料', page_no: 2 }],
}
const bamboo = {
  id: 'shared:竹', name: '竹', type: '术语', description: '竹说明', degree: 1,
  sources: [{ document_id: 'd2', chunk_id: 'c2', title: '竹资料', page_no: 1 }],
}
const edge = {
  source: 'shared:松柏', target: 'shared:竹', description: '并称', weight: 3,
  sources: [{ document_id: 'd1', chunk_id: 'c1', title: '共享资料', page_no: 2 }],
}

test('node drawer shows evidence links and related entities', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/graph', component: { template: '<div />' } },
      { path: '/documents/:id/preview', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(GraphNodeDrawer, {
    node, nodes: [node, bamboo], edges: [edge],
  })
  app.use(router)
  await router.push('/graph')
  await router.isReady()
  const html = await renderToString(app)
  expect(html).toContain('节点证据')
  expect(html).toContain('人工编辑')
  expect(html).toContain('松柏说明')
  expect(html).toContain('关联文档')
  expect(html).toContain('共享资料')
  expect(html).toContain('href="/documents/d1/preview?page=2&amp;chunk=c1"')
  expect(html).toContain('关联实体')
  expect(html).toContain('竹')
  expect(html).toContain('并称')
  expect(html).toContain('权重 3')
  expect(html).not.toContain('<aside')
})
