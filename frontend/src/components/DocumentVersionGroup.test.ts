import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import DocumentVersionGroup from './DocumentVersionGroup.vue'

test('a version group shows the current searchable version and a download link', async () => {
  const html = await renderToString(createSSRApp(DocumentVersionGroup, {
    title: '讲义.txt',
    usageBytes: 12,
    versions: [
      { id: 'a', version: 1, is_current: false, status: 'indexed', size_bytes: 4, download_url: '/api/v1/documents/a/original' },
      { id: 'b', version: 2, is_current: true, status: 'indexed', size_bytes: 8, download_url: '/api/v1/documents/b/original' },
    ],
  }))
  expect(html).toContain('当前检索版 v2')
  expect(html).toContain('下载')
  expect(html).toContain('展开版本')
  expect(html).toContain('占用')
})
