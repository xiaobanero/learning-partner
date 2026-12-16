import { expect, test } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18736' })
const kb = '/api/v1/kb'
const notes = '/api/v1/notes'
const settings = '/api/v1/settings'
const embedding = { base_url: 'http://127.0.0.1:18732/v1', model: 'alpha', api_key: 'sk-local' }

test.beforeEach(async ({ request }) => {
  for (const item of (await (await request.get(kb)).json()).data) {
    await request.delete(kb + '/' + item.id)
  }
  expect((await request.post(settings + '/test/embedding', { data: embedding })).ok()).toBeTruthy()
  expect((await request.put(settings, { data: { embedding } })).ok()).toBeTruthy()
})

async function library(request: { post: (url: string, options: { data: unknown }) => Promise<{ json: () => Promise<{ data: { id: string } }> }> }) {
  const created = await request.post(kb, { data: { name: '前端知识' } })
  return (await created.json()).data.id
}

test('edit, autosave, reload, ingest, and keep typed text on conflict', async ({ page }) => {
  const libraryId = await library(page.request)
  const uploaded = await page.request.post(kb + '/' + libraryId + '/documents', {
    multipart: {
      files: { name: '原文.txt', mimeType: 'text/plain', buffer: Buffer.from('父文档正文') },
    },
  })
  const documentId = (await uploaded.json()).data[0].id
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/documents/' + documentId + '/preview')
  await page.getByRole('button', { name: '写笔记' }).click()
  await expect(page.locator('main')).toContainText('来源：原文.txt')
  const editor = page.locator('.cm-content')
  await editor.click()
  await page.keyboard.insertText('刷新后还在的草稿')
  await expect(page.getByRole('status')).toContainText('已保存', { timeout: 8000 })
  await page.reload()
  await expect(editor).toContainText('刷新后还在的草稿')
  await page.getByRole('button', { name: '分栏' }).click()
  await expect(page.locator('.md-editor-input-wrapper')).toBeVisible()
  await expect(page.locator('.md-editor-preview-wrapper')).toBeVisible()
  await page.getByRole('button', { name: '预览' }).click()
  await expect(page.locator('.md-editor-preview')).toContainText('刷新后还在的草稿')
  await expect(page.locator('.md-editor-preview script, .md-editor-preview iframe')).toHaveCount(0)
  await page.getByRole('button', { name: '编辑' }).click()
  await editor.click()
  await page.keyboard.insertText('\n<script>alert(1)</script><iframe src="https://evil.test"></iframe>')
  await page.getByRole('button', { name: '预览' }).click()
  await expect(page.locator('.md-editor-preview script')).toHaveCount(0)
  await expect(page.locator('.md-editor-preview iframe')).toHaveCount(0)
  await page.getByRole('button', { name: '编辑' }).click()
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('status')).toContainText('已保存')
  await page.getByRole('button', { name: '入库' }).click()
  await expect(page.locator('.badge')).toContainText('已完成', { timeout: 20000 })
  await page.getByRole('button', { name: '入库' }).click()
  await expect(page.locator('main')).toContainText('内容无变化')
  const noteId = page.url().split('/').pop() || ''
  const current = await (await page.request.get(notes + '/' + noteId)).json()
  const bumped = await page.request.patch(notes + '/' + noteId, {
    data: { base_version: current.data.draft_version, markdown: '服务器上的另一份', title: current.data.title },
  })
  expect(bumped.ok()).toBeTruthy()
  await editor.click()
  await page.keyboard.insertText('本地未覆盖')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('alert')).toContainText('当前输入已保留')
  await expect(editor).toContainText('本地未覆盖')
  await expect(editor).not.toContainText('服务器上的另一份')
  await page.getByRole('button', { name: '重新加载' }).click()
  await expect(editor).toContainText('服务器上的另一份')
  await page.getByRole('button', { name: '删除', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('删除笔记')
  await page.getByRole('button', { name: '取消' }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  await page.getByRole('button', { name: '删除', exact: true }).click()
  await page.getByRole('button', { name: '确认删除' }).click()
  await expect(page).toHaveURL(/\/notes$/)
  await expect(page.locator('main')).not.toContainText('服务器上的另一份')
  expect((await page.request.get(notes + '/' + noteId)).status()).toBe(404)
})

test('narrow editor switches panes and scrolls a long code line inside itself', async ({ page }) => {
  const libraryId = await library(page.request)
  const created = await page.request.post(notes, {
    data: { title: '窄屏笔记', kb_id: libraryId, markdown: '' },
  })
  const noteId = (await created.json()).data.id
  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/notes/' + noteId)
  await page.getByRole('button', { name: '编辑' }).click()
  const editor = page.locator('.cm-content')
  await editor.click()
  await page.keyboard.insertText('```\nconst value = "' + '很长的代码'.repeat(40) + '"\n```')
  await expect(page.locator('.cm-scroller')).toBeVisible()
  expect(await page.locator('.cm-scroller').evaluate(node => node.scrollWidth > node.clientWidth)).toBe(true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(768)
  await page.getByRole('button', { name: '预览' }).click()
  await expect(page.locator('.md-editor-preview')).toBeVisible()
  await expect(page.locator('.cm-content')).toHaveCount(0)
  await page.getByRole('button', { name: '编辑' }).click()
  await expect(page.locator('.cm-content')).toBeVisible()
  await page.getByRole('button', { name: '保存' }).focus()
  await expect(page.getByRole('button', { name: '保存' })).toBeFocused()
  await expect(page.getByTitle('图片')).toBeVisible()
  await expect(page.getByTitle('分割线')).toBeVisible()
})
