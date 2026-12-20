import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter } from 'vue-router'
import SearchHit from './SearchHit.vue'

const script = '<script>alert(1)</script>'
const snippet = `前${script}主轴后`
const start = snippet.indexOf('主轴')

test('hit text is escaped and marked from snippet offsets', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['/reader/:id', '/qa', '/explain'].map(path => ({ path, component: { template: '<div />' } })),
  })
  const app = createSSRApp(SearchHit, {
    hit: {
      chunk_id: 'chunk-1',
      document_id: 'doc-1',
      title: `${script}很长的标题`,
      snippet,
      highlights: [[start, start + 2]],
      score: 0.82,
      page_no: 12,
      source_type: 'upload',
      updated_at: '2026-12-16T00:00:00Z',
      kb_id: 'kb-1',
    },
  })
  app.use(router)
  await router.push('/reader/doc-1')
  await router.isReady()
  const html = await renderToString(app)
  expect(html).toMatch(/<mark[^>]*>主轴<\/mark>/)
  expect(html).toContain('href="/reader/doc-1?chunk=chunk-1"')
  expect(html).toContain('定位原文')
  expect(html).toContain('讲解这段')
  expect(html).toContain('href="/qa?kb_id=kb-1&amp;document_id=doc-1&amp;from_search=1"')
  expect(html).toContain('href="/explain?document_id=doc-1&amp;chunk_id=chunk-1&amp;target=chunk"')
  expect(html).not.toContain('disabled')
  expect(html).toContain('P12')
  expect(html.toLowerCase()).not.toContain('<script')
  expect(html).toContain('&lt;script&gt;')
})
