import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import LibraryDocumentsView from './LibraryDocumentsView.vue'

test('library documents keep primary actions on the toolbar', async () => {
  const html = await renderToString(createSSRApp(LibraryDocumentsView, { libraryId: 'kb-1', canEdit: true }))
  expect(html).toContain('上传文件')
  expect(html).toContain('导入链接')
  expect(html).toContain('新建文件夹')
  expect(html).toContain('移动文档')
  expect(html).toContain('打标签')
  expect(html).toContain('筛选')
  expect(html).toContain('批量重试')
  expect(html).toContain('doc-scroll')
  expect(html).not.toContain('批量标签')
})
