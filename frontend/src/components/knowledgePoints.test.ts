import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter } from 'vue-router'
import KnowledgePoints from './KnowledgePoints.vue'
import { pointGroups, pointNote, pointsLayout } from './knowledgePoints'

test('points stay in session order and a miss explains that nothing was retrieved', () => {
  const groups = pointGroups([
    { question: '第一问', mode: 'kb', status: 'done', sources: [{ title: '甲', excerpt: '甲的句子', document_id: 'doc-1', chunk_id: 'c1', page_no: 2 }] },
    { question: '第二问', mode: 'common', status: 'done', sources: [] },
  ])
  expect(groups.map(group => group.question)).toEqual(['第一问', '第二问'])
  expect(groups[0].points[0].order).toBe(1)
  expect(groups[0].points[0].excerpt).toBe('甲的句子')
  expect(groups[1].empty).toBe('这次没有检索到资料')
})

test('favoriting one point writes a note for that excerpt only', () => {
  expect(pointNote({
    title: '甲专属资料.txt', excerpt: '甲文档独有句子', document_id: 'doc-1', chunk_id: 'c1', page_no: 2,
  }, 'kb-1')).toEqual({
    title: '甲专属资料.txt',
    markdown: '甲文档独有句子\n\n来源：甲专属资料.txt 第 2 页\n位置：/reader/doc-1?chunk=c1',
    parent_document_id: 'doc-1',
  })
  expect(pointNote({ title: '指南', excerpt: '间隔复习', url: 'https://example.test/guide' }, 'kb-1')).toEqual({
    title: '指南',
    markdown: '间隔复习\n\n来源：指南\n网页：https://example.test/guide',
    kb_id: 'kb-1',
  })
})

test('the points pane is a side column on desktop and tabs below 1024', () => {
  expect(pointsLayout(1440)).toBe('split')
  expect(pointsLayout(1024)).toBe('split')
  expect(pointsLayout(1023)).toBe('tabs')
})

test('the points pane lists every question and escapes the excerpt', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/reader/:id', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(KnowledgePoints, {
    messages: [
      { question: '第一问', mode: 'kb', status: 'done', sources: [{ title: '甲', excerpt: '<b>甲的句子</b>', document_id: 'doc-1', chunk_id: 'c1', page_no: 2 }] },
      { question: '第二问', mode: 'web', status: 'done', sources: [{ title: '指南', excerpt: '间隔复习', url: 'https://example.test/guide' }] },
    ],
    libraryId: 'kb-1',
    saved: {},
    saving: '',
  })
  app.use(router)
  await router.push('/')
  await router.isReady()
  const html = await renderToString(app)
  expect(html).toContain('第一问')
  expect(html).toContain('第二问')
  expect(html).toContain('&lt;b&gt;甲的句子&lt;/b&gt;')
  expect(html).toContain('href="/reader/doc-1?chunk=c1"')
  expect(html).toContain('https://example.test/guide')
  expect(html).toContain('收藏这条要点')
  expect(html.toLowerCase()).not.toContain('<b>')
})
