import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18743' })
const embedding = { base_url: 'http://127.0.0.1:18732/v1', model: 'alpha', api_key: 'sk-local' }

async function ready(request: APIRequestContext) {
  for (const item of (await (await request.get('/api/v1/kb')).json()).data) {
    await request.delete('/api/v1/kb/' + item.id)
  }
  expect((await request.post('/api/v1/settings/test/embedding', { data: embedding })).ok()).toBeTruthy()
  expect((await request.put('/api/v1/settings', { data: { embedding } })).ok()).toBeTruthy()
}

async function searchFor(page: Page, query: string) {
  await page.goto('/search')
  await page.getByRole('textbox', { name: '搜索内容' }).fill(query)
  await page.getByRole('button', { name: '搜索', exact: true }).click()
}

test('version switch, recycle restore, and folder trash stay in order', async ({ page }) => {
  test.setTimeout(120000)
  await ready(page.request)
  const created = await page.request.post('/api/v1/kb', { data: { name: '版本文档' } })
  const kbId = (await created.json()).data.id as string
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/libraries/' + kbId)
  await page.locator('input[type=file]').setInputFiles({
    name: '讲义.txt', mimeType: 'text/plain', buffer: Buffer.from('甲版独有句子'),
  })
  await expect(page.getByRole('row', { name: /讲义/ })).toContainText(/已索引|部分就绪/, { timeout: 20000 })
  await page.locator('input[type=file]').setInputFiles({
    name: '讲义.txt', mimeType: 'text/plain', buffer: Buffer.from('乙版独有句子'),
  })
  await expect(page.getByText('当前检索版 v2')).toBeVisible({ timeout: 20000 })
  await searchFor(page, '乙版独有句子')
  await expect(page.getByRole('article')).toContainText('乙版独有句子')
  await searchFor(page, '甲版独有句子')
  await expect(page.getByRole('article').filter({ hasText: '甲版独有句子' })).toHaveCount(0)

  await page.goto('/libraries/' + kbId)
  await page.getByRole('button', { name: '展开版本' }).click()
  await page.getByRole('button', { name: '切换到此版本' }).click()
  await expect(page.getByText(/正在切换|已切换到当前检索版/)).toBeVisible()
  await expect(page.getByText('当前检索版 v1')).toBeVisible({ timeout: 20000 })
  await searchFor(page, '甲版独有句子')
  await expect(page.getByRole('article')).toContainText('甲版独有句子')
  await searchFor(page, '乙版独有句子')
  await expect(page.getByRole('article').filter({ hasText: '乙版独有句子' })).toHaveCount(0)

  await page.goto('/libraries/' + kbId)
  await page.locator('input[type=file]').setInputFiles({
    name: '目录资料.txt', mimeType: 'text/plain', buffer: Buffer.from('目录关联句子'),
  })
  await expect(page.getByRole('row', { name: /目录资料/ })).toContainText(/已索引|部分就绪/, { timeout: 20000 })
  await page.getByRole('row', { name: /目录资料/ }).getByRole('button', { name: '移入回收站' }).click()
  await expect(page.getByRole('row', { name: /目录资料/ })).toHaveCount(0)
  await searchFor(page, '目录关联句子')
  await expect(page.getByRole('article').filter({ hasText: '目录关联句子' })).toHaveCount(0)

  await page.getByRole('navigation').getByRole('link', { name: '回收站' }).click()
  await expect(page.getByRole('heading', { name: '回收站' })).toBeVisible()
  await expect(page.getByRole('cell', { name: /剩余 \d+ 天/ })).toBeVisible()
  await page.getByRole('button', { name: '永久删除' }).click()
  await expect(page.getByRole('dialog', { name: '删除确认' })).toContainText('无法恢复')
  await page.getByRole('button', { name: '取消' }).click()
  await page.getByRole('button', { name: '还原' }).click()
  await expect(page.getByText('已还原，索引完成前不会出现在检索中')).toBeVisible()
  await expect.poll(async () => {
    const response = await page.request.post('/api/v1/search', { data: { q: '目录关联句子', kb_ids: [kbId] } })
    const body = await response.json()
    return (body.data?.hits || []).some((hit: { snippet?: string }) => (hit.snippet || '').includes('目录关联句子'))
  }, { timeout: 20000 }).toBe(true)

  const folder = await page.request.post('/api/v1/folders', { data: { kb_id: kbId, name: '待回收目录' } })
  const folderId = (await folder.json()).data.id as string
  const listed = await page.request.get('/api/v1/documents?kb_id=' + kbId + '&title=' + encodeURIComponent('目录资料'))
  const docId = (await listed.json()).data[0].id as string
  expect((await page.request.post('/api/v1/documents/organize', {
    data: { document_ids: [docId], folder_id: folderId },
  })).ok()).toBeTruthy()
  await page.goto('/libraries/' + kbId)
  await page.locator(`[data-folder-id="${folderId}"]`).click()
  await page.getByRole('button', { name: '整理文件夹' }).click()
  await page.getByRole('radio', { name: '连同子项移入回收站' }).check()
  await page.getByRole('button', { name: '确认删除' }).click()
  await expect(page.locator(`[data-folder-id="${folderId}"]`)).toHaveCount(0)
  await page.getByRole('navigation').getByRole('link', { name: '回收站' }).click()
  await expect(page.getByRole('cell', { name: '待回收目录' })).toBeVisible()
  await page.getByRole('row', { name: /待回收目录/ }).getByRole('button', { name: '还原' }).click()
  await page.goto('/libraries/' + kbId)
  await expect(page.locator(`[data-folder-id="${folderId}"]`)).toBeVisible()
  await expect.poll(async () => {
    const response = await page.request.post('/api/v1/search', { data: { q: '甲版独有句子', kb_ids: [kbId] } })
    const body = await response.json()
    return (body.data?.hits || []).some((hit: { snippet?: string }) => (hit.snippet || '').includes('目录关联句子'))
  }, { timeout: 20000 }).toBe(true)

  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/recycle')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})
