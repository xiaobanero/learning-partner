import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter } from 'vue-router'
import QaTranscript from './QaTranscript.vue'

const script = '<script>alert(1)</script>'

test('citations keep three source kinds and escape web text', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/documents/:id/preview', component: { template: '<div />' } }],
  })
  const app = createSSRApp(QaTranscript, {
    mode: 'web',
    sources: [
      { document_id: 'doc-1', title: '资料', page_no: 3, score: 0.3 },
      { title: script, url: 'https://example.test/' + script },
    ],
  })
  app.use(router)
  await router.push('/documents/doc-1/preview')
  await router.isReady()
  const html = await renderToString(app)
  expect(html).toContain('知识库')
  expect(html).toContain('联网')
  expect(html).toContain('常识')
  expect(html).toContain('href="/documents/doc-1/preview"')
  expect(html).toContain('&lt;script&gt;')
  expect(html.toLowerCase()).not.toContain('<script')
  expect(html).not.toContain('v-html')
})
