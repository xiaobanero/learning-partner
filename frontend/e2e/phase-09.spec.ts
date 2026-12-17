import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18739' })
test.setTimeout(90_000)
const kb = '/api/v1/kb'
const settings = '/api/v1/settings'
const embedding = { base_url: 'http://127.0.0.1:18732/v1', model: 'alpha', api_key: 'sk-local' }
const pdf = Buffer.from(
  'JVBERi0xLjcKJcK1wrYKCjEgMCBvYmoKPDwvVHlwZS9DYXRhbG9nL1BhZ2VzIDIgMCBSPj4KZW5kb2JqCgoyIDAgb2JqCjw8L1R5cGUvUGFnZXMvQ291bnQgMi9LaWRzWzQgMCBSIDEwIDAgUl0+PgplbmRvYmoKCjMgMCBvYmoKPDwvRm9udDw8L2NoaW5hLXMgNSAwIFI+Pj4+CmVuZG9iagoKNCAwIG9iago8PC9UeXBlL1BhZ2UvTWVkaWFCb3hbMCAwIDU5NSA4NDJdL1JvdGF0ZSAwL1Jlc291cmNlcyAzIDAgUi9QYXJlbnQgMiAwIFIvQ29udGVudHNbOCAwIFJdPj4KZW5kb2JqCgo1IDAgb2JqCjw8L1R5cGUvRm9udC9TdWJ0eXBlL1R5cGUwL0Jhc2VGb250L0hlaXRpL0VuY29kaW5nL1VuaUdCLVVURjE2LUgvRGVzY2VuZGFudEZvbnRzWzYgMCBSXT4+CmVuZG9iagoKNiAwIG9iago8PC9UeXBlL0ZvbnQvU3VidHlwZS9DSURGb250VHlwZTAvQmFzZUZvbnQvSGVpdGkvQ0lEU3lzdGVtSW5mbzw8L1JlZ2lzdHJ5KEFkb2JlKS9PcmRlcmluZyhHQjEpL1N1cHBsZW1lbnQgNT4+L0ZvbnREZXNjcmlwdG9yIDcgMCBSPj4KZW5kb2JqCgo3IDAgb2JqCjw8L1R5cGUvRm9udERlc2NyaXB0b3IvRm9udE5hbWUoSGVpdGkpL0ZvbnRCQm94Wy0yMDAgLTIwMCAxMjAwIDEyMDBdL0ZsYWdzIDQvSXRhbGljQW5nbGUgMC9Bc2NlbnQgMTAwMC9EZXNjZW50IC0yMDAvU3RlbVYgODA+PgplbmRvYmoKCjggMCBvYmoKPDwvTGVuZ3RoIDg1L0ZpbHRlci9GbGF0ZURlY29kZT4+CnN0cmVhbQp42uMq5HIK4TJUMABCQwVzIwVzcwOFkFwu/eSMzLxE3WIFQ0OFkDSFaBsDA1MDAwMTQyA2B2IgxyQNiFOhbJB4MlSNBYhvFxvixeUawhXIBQAzzRWMCmVuZHN0cmVhbQplbmRvYmoKCjkgMCBvYmoKPDwvRm9udDw8L2NoaW5hLXMgNSAwIFI+Pj4+CmVuZG9iagoKMTAgMCBvYmoKPDwvVHlwZS9QYWdlL01lZGlhQm94WzAgMCA1OTUgODQyXS9Sb3RhdGUgMC9SZXNvdXJjZXMgOSAwIFIvUGFyZW50IDIgMCBSL0NvbnRlbnRzWzExIDAgUiAxMiAwIFIgMTMgMCBSIDE0IDAgUiAxNSAwIFJdPj4KZW5kb2JqCgoxMSAwIG9iago8PC9MZW5ndGggNzUvRmlsdGVyL0ZsYXRlRGVjb2RlPj4Kc3RyZWFtCnja4yrkMjdSMDc1UsgFMcyAOIfL0NIMKgRiQcSMjQygYiAWRAyuEyYJETKECxlChUDKkTXqmSmUc2VwGSiAYJC7QjBXIBcANl8ahwplbmRzdHJlYW0KZW5kb2JqCgoxMiAwIG9iago8PC9MZW5ndGggNTk+PgpzdHJlYW0KCnEKQlQKMSAwIDAgMSA3OCA3MzIgVG0KL2NoaW5hLXMgMTEgVGYgWzw1MjE3MDA0MT5dVEoKRVQKUQoKZW5kc3RyZWFtCmVuZG9iagoKMTMgMCBvYmoKPDwvTGVuZ3RoIDYwPj4Kc3RyZWFtCgpxCkJUCjEgMCAwIDEgMjAyIDczMiBUbQovY2hpbmEtcyAxMSBUZiBbPDUyMTcwMDQyPl1USgpFVApRCgplbmRzdHJlYW0KZW5kb2JqCgoxNCAwIG9iago8PC9MZW5ndGggNTU+PgpzdHJlYW0KCnEKQlQKMSAwIDAgMSA3OCA2OTIgVG0KL2NoaW5hLXMgMTEgVGYgWzw3NTMyPl1USgpFVApRCgplbmRzdHJlYW0KZW5kb2JqCgoxNSAwIG9iago8PC9MZW5ndGggODUvRmlsdGVyL0ZsYXRlRGVjb2RlPj4Kc3RyZWFtCnja4yrkcgrhMlQwAEJDBSMDIwUzSyOFkFwu/eSMzLxE3WIFQ0OFkDSFaBsDA1MDAwMTQyA2B2Igx9QEiEHsNCA2QoiZGNrFhnhxuYZwBXIBAObHFJgKZW5kc3RyZWFtCmVuZG9iagoKeHJlZgowIDE2CjAwMDAwMDAwMDAgNjU1MzUgZiAKMDAwMDAwMDAxNiAwMDAwMCBuIAowMDAwMDAwMDYyIDAwMDAwIG4gCjAwMDAwMDAxMjEgMDAwMDAgbiAKMDAwMDAwMDE2NSAwMDAwMCBuIAowMDAwMDAwMjcyIDAwMDAwIG4gCjAwMDAwMDAzNzggMDAwMDAgbiAKMDAwMDAwMDUyNyAwMDAwMCBuIAowMDAwMDAwNjcwIDAwMDAwIG4gCjAwMDAwMDA4MjMgMDAwMDAgbiAKMDAwMDAwMDg2NyAwMDAwMCBuIAowMDAwMDAxMDA0IDAwMDAwIG4gCjAwMDAwMDExNDggMDAwMDAgbiAKMDAwMDAwMTI1NyAwMDAwMCBuIAowMDAwMDAxMzY3IDAwMDAwIG4gCjAwMDAwMDE0NzIgMDAwMDAgbiAKCnRyYWlsZXIKPDwvU2l6ZSAxNi9Sb290IDEgMCBSL0lEWzxDMkE1MkJDMjk5NzQ3NzBEQzNBOEMzODFDMzkxN0ZDMj48N0FBQzE3QjhCOTk0Njg1MDExMDg4OUQ3QUE2NEFBNTE+XT4+CnN0YXJ0eHJlZgoxNjI2CiUlRU9GCg==',
  'base64',
)

test.beforeEach(async ({ request }) => {
  for (const item of (await (await request.get(kb)).json()).data || []) {
    await request.delete(kb + '/' + item.id)
  }
  expect((await request.post(settings + '/test/embedding', { data: embedding })).ok()).toBeTruthy()
  expect((await request.put(settings, { data: { embedding, llm: embedding } })).ok()).toBeTruthy()
  const samples = ['fit', 'holdout'].flatMap(split =>
    [1, 2, 3].map(n => ({ query: `${split}-${n}`, text: `样本${split}${n}`, split, label: 1 })),
  )
  const calibrated = await request.post('/api/v1/qa/calibration', { data: { kind: 'vector', samples } })
  expect(calibrated.ok()).toBeTruthy()
  expect((await calibrated.json()).data.validated).toBe(true)
})

async function libraryId(request: APIRequestContext) {
  const created = await request.post(kb, { data: { name: '阅读库' } })
  return (await created.json()).data.id as string
}

async function upload(request: APIRequestContext, library: string, name: string, mimeType: string, buffer: Buffer) {
  const uploaded = await request.post(kb + '/' + library + '/documents', {
    multipart: { files: { name, mimeType, buffer } },
  })
  const documentId = (await uploaded.json()).data[0].id as string
  await expect.poll(async () => {
    const listed = await (await request.get('/api/v1/documents?kb_id=' + library)).json()
    return listed.data.find((item: { id: string }) => item.id === documentId)?.status ?? ''
  }, { timeout: 20000 }).toMatch(/indexed/)
  return documentId
}

async function paneRatio(page: Page) {
  const root = page.locator('.reader-split')
  const text = await root.locator('.text-column').evaluate(element => element.getBoundingClientRect().width)
  const side = await root.locator('.side-pane').evaluate(element => element.getBoundingClientRect().width)
  return text / (text + side)
}

test('desktop reader splits, cites only this document, and keeps a selection note', async ({ page }) => {
  const library = await libraryId(page.request)
  const title = '甲专属资料.txt'
  const body = `甲文档独有句子。\n${Array.from({ length: 40 }, (_, index) => `填充行${index}用于滚动。`).join('\n')}`
  const documentId = await upload(page.request, library, title, 'text/plain', Buffer.from(body))
  await upload(page.request, library, '乙专属资料.txt', 'text/plain', Buffer.from('乙文档独有香蕉句子。'))
  const reader = await (await page.request.get('/api/v1/documents/' + documentId + '/reader')).json()
  const chunkId = reader.data.blocks[0].chunk_id as string

  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/reader/' + documentId + '?chunk=' + chunkId)
  await expect(page.getByRole('heading', { name: title })).toBeVisible()
  await expect(page.getByText(/v1/)).toBeVisible()
  await expect(page.getByRole('link', { name: '下载原件' })).toBeVisible()
  await expect(page.getByRole('button', { name: '重新入库' })).toBeVisible()
  const ratio = await paneRatio(page)
  expect(ratio).toBeGreaterThan(0.52)
  expect(ratio).toBeLessThan(0.58)
  const separator = page.getByRole('separator', { name: '调整原文宽度' })
  await separator.focus()
  await separator.press('ArrowRight')
  await expect(separator).toHaveAttribute('aria-valuenow', '60')
  const moved = await paneRatio(page)
  expect(moved).toBeGreaterThan(0.57)
  expect(moved).toBeLessThan(0.63)

  const located = page.locator('[data-located="true"]')
  await expect(located).toBeInViewport()
  expect(await located.evaluate(element => getComputedStyle(element).animationDuration)).toBe('3s')

  await page.getByRole('tab', { name: '对话' }).click()
  await page.getByLabel('向当前文档提问').fill('乙文档里的香蕉从哪来')
  await page.getByRole('button', { name: '发送' }).click()
  const chat = page.locator('.chat')
  await expect(chat.getByText(/根据关键字/)).toBeVisible({ timeout: 20000 })
  await page.getByRole('tab', { name: '要点' }).click()
  const points = page.getByRole('region', { name: '检索要点' })
  await expect(points.getByRole('link', { name: '打开原文' }).first()).toBeVisible()
  await expect(points).toContainText('甲专属资料')
  await expect(points).toContainText('甲文档独有句子')
  await expect(page.getByText('乙专属资料')).toHaveCount(0)
  await points.getByRole('button', { name: '收藏这条要点' }).first().click()
  await expect(points.getByRole('link', { name: '已存为笔记' })).toBeVisible()

  const scroller = page.locator('.text-scroll')
  await scroller.evaluate(element => { element.scrollTop = 180 })
  const before = await scroller.evaluate(element => element.scrollTop)
  expect(before).toBeGreaterThan(0)
  await page.getByRole('button', { name: '折叠侧栏' }).click()
  expect(await scroller.evaluate(element => element.scrollTop)).toBe(before)
  await page.getByRole('button', { name: '全屏原文' }).click()
  expect(await scroller.evaluate(element => element.scrollTop)).toBe(before)
  await page.getByRole('button', { name: '退出全屏' }).click()
  await page.getByRole('button', { name: '展开侧栏' }).click()

  await page.getByRole('button', { name: '收藏', exact: true }).click()
  await expect(page.getByRole('button', { name: '收藏', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await page.reload()
  await expect(page.getByRole('button', { name: '收藏', exact: true })).toHaveAttribute('aria-pressed', 'true')

  const sentence = page.locator('.block-text', { hasText: '甲文档独有句子' })
  await sentence.selectText()
  await sentence.dispatchEvent('mouseup')
  await page.getByRole('button', { name: '存为笔记' }).click()
  const note = page.getByRole('link', { name: title + ' 的笔记' })
  await expect(note).toBeVisible()
  await page.locator('li', { has: note }).getByRole('button', { name: '入库', exact: true }).click()
  await expect(page.getByText(/排队中|已完成/)).toBeVisible()
  await note.click()
  await expect(page).toHaveURL(/\/notes\//)
  await expect(page.getByLabel('笔记标题')).toHaveValue(title + ' 的笔记')
})

test('narrow reader uses tabs and reduced motion still shows the chunk', async ({ page }) => {
  const library = await libraryId(page.request)
  const documentId = await upload(
    page.request, library, '窄屏资料.txt', 'text/plain', Buffer.from('窄屏原文仍然可读。'),
  )
  const reader = await (await page.request.get('/api/v1/documents/' + documentId + '/reader')).json()
  const chunkId = reader.data.blocks[0].chunk_id as string
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/reader/' + documentId + '?chunk=' + chunkId)
  await expect(page.getByRole('tab', { name: '原文' })).toBeVisible()
  await expect(page.getByRole('tab', { name: '笔记' })).toBeVisible()
  await expect(page.getByRole('tab', { name: '对话' })).toBeVisible()
  await expect(page.getByRole('separator')).toHaveCount(0)
  const calls: string[] = []
  page.on('request', request => {
    if (request.url().includes('/api/v1/qa') || request.url().includes('/explain')) calls.push(request.url())
  })
  await page.getByRole('tab', { name: '讲解' }).click()
  await expect(page.getByText('选中原文后可以深度讲解')).toBeVisible()
  expect(calls).toEqual([])
  await page.getByRole('tab', { name: '原文' }).click()
  const located = page.locator('[data-located="true"]')
  await expect(located).toBeInViewport()
  await expect(located).toContainText('窄屏原文仍然可读')
  expect(await located.evaluate(element => getComputedStyle(element).animationName)).toBe('none')
})

test('page controls jump to a stored page and keep the text when it is missing', async ({ page }) => {
  const library = await libraryId(page.request)
  const documentId = await upload(page.request, library, 'pages.pdf', 'application/pdf', pdf)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/reader/' + documentId)
  await expect(page.locator('.block-text', { hasText: 'PAGEONEALPHA' }).first()).toBeVisible()
  await page.getByLabel('跳转页码').fill('2')
  await page.getByRole('button', { name: '跳到该页' }).click()
  await expect(page.getByText('P2 / 共 2 页')).toBeVisible()
  await expect(page.getByText('PAGETWOBETA')).toBeVisible()
  await page.getByLabel('跳转页码').fill('9')
  await page.getByRole('button', { name: '跳到该页' }).click()
  await expect(page.getByRole('status')).toContainText('未找到指定位置，已显示可读正文')
  await expect(page.locator('.block-text', { hasText: 'PAGEONEALPHA' }).first()).toBeVisible()
})

test('a favorite whose document is gone does not show a stored title', async ({ page }) => {
  const library = await libraryId(page.request)
  const documentId = await upload(
    page.request, library, '即将失效.txt', 'text/plain', Buffer.from('失效前的正文。'),
  )
  const status = await (await page.request.get('/api/v1/auth/status')).json()
  const accountId = status.data.user.id as string
  await page.addInitScript((key: string) => {
    localStorage.setItem(key, JSON.stringify({ title: '旧标题不该出现' }))
  }, `study-buddy:favorite:${accountId}:${documentId}`)
  await page.route('**/api/v1/documents/' + documentId + '/reader**', route => route.fulfill({
    status: 404,
    contentType: 'application/json',
    body: JSON.stringify({ code: 2004, message: '资源不存在', data: null }),
  }))
  await page.goto('/reader/' + documentId)
  await expect(page.getByRole('alert')).toContainText('该资料不可用')
  await expect(page.getByText('旧标题不该出现')).toHaveCount(0)
  await expect(page.getByText('即将失效')).toHaveCount(0)
  await expect(page.getByText('失效前的正文')).toHaveCount(0)
})
