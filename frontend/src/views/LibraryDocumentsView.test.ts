import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import LibraryDocumentsView from './LibraryDocumentsView.vue'

test('library documents expose upload, link import and batch retry', async () => {
  const html = await renderToString(createSSRApp(LibraryDocumentsView, { libraryId: 'kb-1' }))
  expect(html).toContain('上传文件')
  expect(html).toContain('链接入库')
  expect(html).toContain('批量重试')
  expect(html).toContain('状态')
  expect(html).toContain('doc-scroll')
})
