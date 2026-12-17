import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import RecycleBinView from './RecycleBinView.vue'

test('recycle bin shows retention, restore, and permanent delete confirmation', async () => {
  const html = await renderToString(createSSRApp(RecycleBinView))
  expect(html).toContain('回收站')
  expect(html).toContain('剩余保留')
  expect(html).toContain('清空回收站')
  expect(html).toContain('确认永久删除')
  expect(html).toContain('无法恢复')
  expect(html).not.toContain('<aside')
})
