import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18742' })

const embedding = { base_url: 'http://127.0.0.1:18732/v1', model: 'alpha', api_key: 'sk-local' }

async function ready(request: APIRequestContext) {
  for (const item of (await (await request.get('/api/v1/kb')).json()).data) {
    await request.delete('/api/v1/kb/' + item.id)
  }
  expect((await request.post('/api/v1/settings/test/embedding', { data: embedding })).ok()).toBeTruthy()
  expect((await request.put('/api/v1/settings', { data: { embedding } })).ok()).toBeTruthy()
}

async function folder(request: APIRequestContext, kbId: string, name: string, parentId: string | null = null) {
  const response = await request.post('/api/v1/folders', { data: { kb_id: kbId, name, parent_id: parentId } })
  expect(response.ok()).toBeTruthy()
  return (await response.json()).data.id as string
}

function findFolder(nodes: { id: string; parent_id: string | null; children: typeof nodes }[], id: string):
  { id: string; parent_id: string | null; children: typeof nodes } | undefined {
  for (const node of nodes) {
    if (node.id === id) return node
    const nested = findFolder(node.children || [], id)
    if (nested) return nested
  }
  return undefined
}

async function upload(page: Page, name: string, text: string) {
  await page.locator('input[type=file]').setInputFiles({
    name, mimeType: 'text/plain', buffer: Buffer.from(text),
  })
  await expect(page.getByRole('row', { name: new RegExp(name) })).toContainText(/已索引|部分就绪/, { timeout: 20000 })
}

test('drag, filter, and reject an illegal folder move', async ({ page }) => {
  test.setTimeout(90000)
  await ready(page.request)
  const created = await page.request.post('/api/v1/kb', { data: { name: '归类资料' } })
  const kbId = (await created.json()).data.id as string
  const parent = await folder(page.request, kbId, '父目录')
  const child = await folder(page.request, kbId, '子目录', parent)
  const movable = await folder(page.request, kbId, '待移动')
  const target = await folder(page.request, kbId, '目标')
  let deep = await folder(page.request, kbId, '层1')
  for (const name of ['层2', '层3', '层4', '层5']) deep = await folder(page.request, kbId, name, deep)
  const shallow = await folder(page.request, kbId, '浅层')
  await folder(page.request, kbId, '浅层子', shallow)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/libraries/' + kbId)
  await upload(page, '只有甲.txt', '共享词 只有甲')
  await upload(page, '只有乙.txt', '共享词 只有乙')
  await upload(page, '兼有.txt', '共享词 甲乙兼有')
  const titles = ['只有甲.txt', '只有乙.txt', '兼有.txt']
  const ids = []
  for (const title of titles) {
    const listed = await page.request.get('/api/v1/documents?kb_id=' + kbId + '&title=' + encodeURIComponent(title.replace('.txt', '')))
    ids.push((await listed.json()).data[0].id as string)
  }
  expect((await page.request.post('/api/v1/documents/organize', {
    data: { document_ids: ids, folder_id: child },
  })).ok()).toBeTruthy()
  expect((await page.request.post(`/api/v1/documents/${ids[0]}/tags`, { data: { tags: ['甲'] } })).ok()).toBeTruthy()
  expect((await page.request.post(`/api/v1/documents/${ids[1]}/tags`, { data: { tags: ['乙'] } })).ok()).toBeTruthy()
  expect((await page.request.post(`/api/v1/documents/${ids[2]}/tags`, { data: { tags: ['甲', '乙'] } })).ok()).toBeTruthy()
  await page.reload()
  await expect(page.getByRole('button', { name: '全部' })).toBeVisible()
  await expect(page.getByRole('button', { name: /父目录/ })).toBeVisible()
  await page.getByRole('button', { name: /父目录/ }).click()
  await page.getByRole('button', { name: '筛选' }).click()
  await page.getByRole('checkbox', { name: '甲', exact: true }).check()
  await page.getByRole('checkbox', { name: '乙', exact: true }).check()
  await page.getByRole('button', { name: '应用筛选' }).click()
  await expect(page.getByRole('link', { name: '兼有.txt' })).toBeVisible()
  await expect(page.getByRole('link', { name: '只有甲.txt' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: '只有乙.txt' })).toHaveCount(0)
  await expect(page.locator('.scope')).toContainText('已选范围：父目录 · 甲、乙')

  await page.goto('/reader/' + ids[2])
  await expect(page.locator('main')).toContainText('文件夹 子目录')
  await expect(page.locator('main')).toContainText('标签')
  await expect(page.locator('main')).toContainText('甲')
  await expect(page.locator('main')).toContainText('乙')
  await expect(page.getByRole('tab', { name: '要点' })).toBeVisible()

  await page.goto('/search')
  await page.getByLabel('检索范围').selectOption({ label: '归类资料' })
  await expect(page.locator('.scope')).toContainText('已选范围：父目录 · 甲、乙')
  const searchRequest = page.waitForRequest(request => request.url().includes('/api/v1/search') && request.method() === 'POST')
  await page.getByLabel('搜索内容').fill('共享词')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  const searchBody = (await searchRequest).postDataJSON()
  expect(searchBody.folder_id).toBe(parent)
  expect(searchBody.tags).toEqual(['甲', '乙'])
  await expect(page.getByRole('heading', { name: '兼有.txt' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '只有甲.txt' })).toHaveCount(0)

  await page.goto('/qa?kb_id=' + kbId)
  await expect(page.locator('.scope')).toContainText('已选范围：父目录 · 甲、乙')
  const ask = page.waitForRequest(request => request.url().includes('/messages') && request.method() === 'POST')
  await page.getByLabel('输入问题').fill('共享词')
  await page.getByRole('button', { name: '发送' }).click()
  const askBody = (await ask).postDataJSON()
  expect(askBody.folder_id).toBe(parent)
  expect(askBody.tags).toEqual(['甲', '乙'])

  await page.goto('/libraries/' + kbId)
  await page.locator(`[data-folder-id="${parent}"]`).dragTo(page.locator(`[data-folder-id="${child}"]`))
  await expect(page.getByRole('alert')).toContainText('不能把文件夹移进自己的子目录')
  await expect(page.locator(`[data-folder-id="${child}"]`)).toBeVisible()

  await page.locator(`[data-folder-id="${movable}"]`).click()
  await page.getByRole('button', { name: '整理文件夹' }).click()
  await page.getByRole('dialog', { name: '整理文件夹' }).locator('select').selectOption(target)
  await page.getByRole('button', { name: '移动到这里' }).click()
  await expect(page.getByRole('dialog', { name: '整理文件夹' })).toBeHidden()
  await expect(page.locator(`[data-folder-id="${movable}"]`)).toBeVisible()
  const moved = await (await page.request.get('/api/v1/folders?kb_id=' + kbId)).json()
  const placed = findFolder(moved.data.folders, movable)
  expect(placed?.parent_id).toBe(target)

  await page.locator(`[data-folder-id="${shallow}"]`).click()
  await page.getByRole('button', { name: '整理文件夹' }).click()
  await page.getByRole('dialog', { name: '整理文件夹' }).locator('select').selectOption(deep)
  await page.getByRole('button', { name: '移动到这里' }).click()
  await expect(page.getByRole('alert')).toContainText('文件夹最多 5 层')
  const kept = await (await page.request.get('/api/v1/folders?kb_id=' + kbId)).json()
  expect(findFolder(kept.data.folders, shallow)?.parent_id).toBeNull()

  await expect(page.getByRole('radio', { name: '连同子项移入回收站' })).toBeEnabled()
  await page.getByRole('button', { name: '确认删除' }).click()
  await expect(page.locator(`[data-folder-id="${shallow}"]`)).toHaveCount(0)

  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/libraries/' + kbId)
  await expect(page.locator(`[data-folder-id="${parent}"]`)).toBeHidden()
  await page.getByRole('button', { name: '目录' }).click()
  await expect(page.locator(`[data-folder-id="${parent}"]`)).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})
