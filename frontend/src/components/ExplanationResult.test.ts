import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter } from 'vue-router'
import ExplanationResult from './ExplanationResult.vue'

const headings = ['一句话概括', '逐段拆解', '类比与例子', '易错点与常见误解', '延伸追问']

test('explanation result shows five sections without injecting html', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/reader/:id', component: { template: '<div />' } },
      { path: '/qa', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(ExplanationResult, {
    level: '进阶',
    generating: true,
    error: '',
    sections: headings.map(heading => ({ heading, text: heading + ' 的正文' })),
    followups: ['为什么顺序不能反？', '它和日常哪里像？', '哪个条件容易漏？'],
    sources: [{
      document_id: 'doc-1', chunk_id: 'chunk-1', title: '<script>标题</script>', excerpt: '原文要点',
    }],
    skillLabel: 'builtin.explain 1.0.0',
    kbId: 'kb-1',
  })
  app.use(router)
  await router.push('/explain')
  await router.isReady()
  const html = await renderToString(app)
  for (const heading of headings) expect(html).toContain(heading)
  expect(html).toContain('生成中')
  expect(html).toContain('入门')
  expect(html).toContain('进阶')
  expect(html).toContain('专家')
  expect(html).toContain('builtin.explain 1.0.0')
  expect(html).toContain('重试')
  expect(html).toContain('复制')
  expect(html).toContain('存为笔记')
  expect(html).toContain('为什么顺序不能反？')
  expect(html).toContain('href="/reader/doc-1?chunk=chunk-1"')
  expect(html).toContain('&lt;script&gt;')
  expect(html.toLowerCase()).not.toContain('<script')
  expect(html).not.toContain('<aside')
  expect(html).not.toContain('v-html')
})
