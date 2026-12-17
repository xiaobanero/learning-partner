import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import FolderTree from './FolderTree.vue'

test('folder tree shows all, uncategorized, and a disabled trash choice', async () => {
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
  expect(html).toContain('待开发 · 阶段 13')
  expect(html).toContain('disabled')
  expect(html).toContain('移动到')
  expect(html).not.toContain('v-html')
})
