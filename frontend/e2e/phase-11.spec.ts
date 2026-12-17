import { expect, test, type Page } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18741' })

const kb = '/api/v1/kb'
const settings = '/api/v1/settings'
const embedding = { base_url: 'http://127.0.0.1:18732/v1', model: 'alpha', api_key: 'sk-local' }

test.beforeEach(async ({ request }) => {
  for (const item of (await (await request.get(kb)).json()).data) {
    await request.delete(kb + '/' + item.id)
  }
  expect((await request.post(settings + '/test/embedding', { data: embedding })).ok()).toBeTruthy()
  expect((await request.put(settings, { data: { embedding } })).ok()).toBeTruthy()
})

async function indexedDocument(page: Page) {
  const created = await page.request.post(kb, { data: { name: '前端知识' } })
  const libraryId = (await created.json()).data.id as string
  const title = '浏览器渲染原理.txt'
  const uploaded = await page.request.post(kb + '/' + libraryId + '/documents', {
    multipart: {
      files: {
        name: title,
        mimeType: 'text/plain',
        buffer: Buffer.from('决定主轴方向的属性是 flex-direction。'),
      },
    },
  })
  const documentId = (await uploaded.json()).data[0].id as string
  await expect.poll(async () => {
    const listed = await (await page.request.get('/api/v1/documents?kb_id=' + libraryId)).json()
    return listed.data.find((item: { id: string }) => item.id === documentId)?.status ?? ''
  }, { timeout: 20000 }).toMatch(/indexed/)
  return { libraryId, documentId, title }
}

function palette(page: Page) {
  return page.getByRole('dialog', { name: '命令面板' })
}

function group(page: Page, name: string) {
  return palette(page).locator('section', { has: page.getByRole('heading', { name, exact: true }) })
}

test('keyboard opens a page, a document, and a located snippet', async ({ page }) => {
  const { documentId, title } = await indexedDocument(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/libraries')
  await page.keyboard.press('Control+s')
  await expect(palette(page)).toHaveCount(0)

  const opener = page.getByRole('button', { name: '搜索或跳转' })
  await opener.focus()
  await page.keyboard.press('Control+k')
  const dialog = palette(page)
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('textbox', { name: '搜索或跳转' })).toBeFocused()
  await expect(dialog.getByRole('heading', { name: '页面' })).toBeVisible()
  await expect(dialog.getByRole('heading', { name: '文档' })).toBeVisible()
  await expect(dialog.getByRole('heading', { name: '知识片段' })).toBeVisible()
  await expect(dialog.getByRole('option', { name: '深度讲解' })).toHaveCount(0)
  await expect(dialog.getByRole('option', { name: '系统设置' })).toBeVisible()

  await dialog.getByRole('textbox', { name: '搜索或跳转' }).fill('知识问答')
  await expect(group(page, '页面').getByRole('option', { name: '知识问答' })).toBeVisible()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/qa$/)

  await page.keyboard.press('Control+k')
  await dialog.getByRole('textbox', { name: '搜索或跳转' }).fill('浏览器')
  await expect(group(page, '文档').getByRole('option', { name: title })).toBeVisible()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(new RegExp('/reader/' + documentId + '$'))

  await page.keyboard.press('Control+k')
  await dialog.getByRole('textbox', { name: '搜索或跳转' }).fill('主轴')
  await expect(group(page, '知识片段').getByRole('option', { name: /flex-direction/ })).toBeVisible()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(new RegExp('/reader/' + documentId + '\\?chunk='))
  await expect(page.locator('main')).toContainText('flex-direction')

  await page.keyboard.press('Control+k')
  await dialog.getByRole('textbox', { name: '搜索或跳转' }).fill('主轴')
  await dialog.getByRole('button', { name: '在搜索页打开' }).click()
  await expect(page).toHaveURL(/\/search\?q=/)
  await expect(page.getByRole('textbox', { name: '搜索内容' })).toHaveValue('主轴')

  await page.goto('/libraries')
  await opener.focus()
  await page.keyboard.press('Control+k')
  await page.keyboard.press('Escape')
  await expect(palette(page)).toHaveCount(0)
  await expect(opener).toBeFocused()
})

test('a newer query replaces the previous results and closing stays closed', async ({ page }) => {
  const { title } = await indexedDocument(page)
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  let release: () => void = () => undefined
  let finished: () => void = () => undefined
  const held = new Promise<void>(resolve => { release = resolve })
  const lateDone = new Promise<void>(resolve => { finished = resolve })
  await page.route('**/api/v1/panel/search**', async route => {
    const query = decodeURIComponent(route.request().url())
    if (query.includes('浏览器')) await held
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        code: 0,
        message: 'ok',
        data: {
          documents: query.includes('浏览器')
            ? [{ id: 'late-doc', title, kb_id: 'late', kb_name: '前端知识' }]
            : [],
          snippets: [],
          document_error: null,
          snippet_error: null,
        },
      }),
    }).catch(() => undefined)
    if (query.includes('浏览器')) finished()
  })
  await page.keyboard.press('Control+k')
  const dialog = palette(page)
  const box = dialog.getByRole('textbox', { name: '搜索或跳转' })
  const first = page.waitForRequest(request => decodeURIComponent(request.url()).includes('浏览器'))
  await box.fill('浏览器')
  await first
  await box.fill('知识问答')
  await expect(group(page, '页面').getByRole('option', { name: '知识问答' })).toBeVisible()
  const second = page.waitForResponse(response => decodeURIComponent(response.url()).includes('知识问答'))
  await second
  await expect(group(page, '文档').getByRole('option', { name: title })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  release()
  await lateDone
  await expect(palette(page)).toHaveCount(0)
})

test('revoked results stay closed, failures stay in their group, and auth pages do not search', async ({ page }) => {
  const { libraryId, title } = await indexedDocument(page)
  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/libraries')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await page.getByRole('button', { name: '搜索或跳转' }).focus()
  await page.keyboard.press('Control+k')
  const dialog = palette(page)
  await expect(dialog.getByRole('textbox', { name: '搜索或跳转' })).toBeFocused()
  await expect(dialog.getByRole('heading', { name: '知识片段' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)

  await dialog.getByRole('textbox', { name: '搜索或跳转' }).fill('浏览器')
  await expect(group(page, '文档').getByRole('option', { name: title })).toBeVisible()
  expect((await page.request.delete(kb + '/' + libraryId)).ok()).toBeTruthy()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/libraries$/)
  await expect(dialog.getByRole('alert')).toHaveText('资源不存在')
  await expect(dialog.getByRole('alert')).not.toContainText(title)
  await page.keyboard.press('Escape')

  await page.route('**/api/v1/panel/search**', route => route.abort())
  await page.keyboard.press('Control+k')
  await dialog.getByRole('textbox', { name: '搜索或跳转' }).fill('知识问答')
  await expect(group(page, '文档').getByRole('alert')).toHaveText('无法连接服务，请稍后重试')
  await expect(group(page, '知识片段').getByRole('alert')).toHaveText('无法连接服务，请稍后重试')
  await expect(group(page, '页面').getByRole('option', { name: '知识问答' })).toBeVisible()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/qa$/)

  await page.goto('/login')
  const heard = page.waitForRequest('**/api/v1/panel/search**', { timeout: 1000 }).then(() => true, () => false)
  await page.keyboard.press('Control+k')
  expect(await heard).toBe(false)
  await expect(palette(page)).toHaveCount(0)
})
