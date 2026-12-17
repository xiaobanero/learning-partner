import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import FolderTree from './FolderTree.vue'

test('folder tree keeps navigation and leaves editing to the action dialogs', async () => {
  const html = await renderToString(createSSRApp(FolderTree, {
    folders: [{
      id: 'folder-1', name: '第三章', parent_id: null, depth: 1, document_count: 2, children: [],
    }],
    selected: 'folder-1',
    canEdit: true,
    uncategorizedCount: 1,
  }))
  expect(html).toContain('全部')
  expect(html).toContain('未分类')
  expect(html).toContain('第三章')
  expect(html).not.toContain('新建文件夹')
  expect(html).not.toContain('v-html')
})
