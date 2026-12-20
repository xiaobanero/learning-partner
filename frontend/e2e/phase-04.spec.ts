import { expect, test, type Browser, type Page } from '@playwright/test'

const origin = 'https://127.0.0.1:18734'
test.use({ baseURL: origin, ignoreHTTPSErrors: true })
const settings = '/api/v1/settings'
const kb = '/api/v1/kb'
const embedding = { base_url: 'http://127.0.0.1:18732/v1', model: 'alpha', api_key: 'sk-local' }

async function contextFor(browser: Browser) {
  return browser.newContext({ baseURL: origin, ignoreHTTPSErrors: true })
}

async function headers(page: Page) {
  const cookies = await page.context().cookies()
  const csrf = cookies.find(item => item.name === 'sb_csrf')?.value || ''
  return { Origin: origin, 'X-CSRF-Token': csrf }
}

async function fits(page: Page, width: number) {
  await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
}

async function buttonFits(page: Page, name: string, width: number) {
  const box = await page.getByRole('button', { name }).boundingBox()
  expect(box).toBeTruthy()
  expect(box!.x).toBeGreaterThanOrEqual(0)
  expect(box!.x + box!.width).toBeLessThanOrEqual(width + 1)
}

test('two members keep separate libraries through revoke and restore', async ({ browser }) => {
  test.setTimeout(120_000)
  const adminContext = await contextFor(browser)
  const admin = await adminContext.newPage()
  await admin.goto('/login')
  await fits(admin, 1440)
  await expect(admin.getByText('忘记口令？请联系管理员')).toBeVisible()
  await buttonFits(admin, '登录', 1440)
  await fits(admin, 390)
  await buttonFits(admin, '登录', 390)
  await admin.getByLabel('用户名').fill('admin')
  await admin.getByLabel('口令').fill('e2e-admin-pass')
  await admin.getByRole('button', { name: '登录' }).click()
  await expect(admin.getByRole('heading', { level: 1 })).toHaveText('工作台')
  await expect(admin.getByRole('button', { name: '首启向导' })).toBeVisible()
  await fits(admin, 1440)

  const authHeaders = await headers(admin)
  expect((await admin.request.post(settings + '/test/embedding', { data: embedding, headers: authHeaders })).ok()).toBe(true)
  expect((await admin.request.put(settings, { data: { embedding }, headers: authHeaders })).ok()).toBe(true)
  expect((await admin.request.post(kb, { data: { name: '前端知识' }, headers: authHeaders })).ok()).toBe(true)
  expect((await admin.request.post(kb, { data: { name: '考研英语' }, headers: authHeaders })).ok()).toBe(true)

  await admin.goto('/settings/members')
  await admin.getByRole('checkbox', { name: '前端知识' }).check()
  await admin.getByRole('button', { name: '生成邀请' }).click()
  await expect(admin.getByLabel('邀请链接')).toHaveCount(1)
  const linkA = await admin.getByLabel('邀请链接').inputValue()
  expect(linkA).toContain('/invite#')
  await admin.getByRole('checkbox', { name: '考研英语' }).check()
  await admin.getByRole('button', { name: '生成邀请' }).click()
  await expect(admin.getByLabel('邀请链接')).toHaveCount(2)
  const linkB = await admin.getByLabel('邀请链接').nth(1).inputValue()

  const memberAContext = await contextFor(browser)
  const memberA = await memberAContext.newPage()
  await memberA.goto(linkA)
  await fits(memberA, 1440)
  await expect(memberA.getByRole('heading', { name: '接受邀请' })).toBeVisible()
  await fits(memberA, 390)
  await buttonFits(memberA, '激活并进入', 390)
  await memberA.getByLabel('用户名').fill('甲')
  await memberA.getByLabel('口令').fill('member-pass')
  await memberA.getByRole('button', { name: '激活并进入' }).click()
  await expect(memberA.getByRole('heading', { name: '前端知识' })).toBeVisible()
  await expect(memberA.getByRole('heading', { name: '考研英语' })).toHaveCount(0)
  await memberA.goto(linkA)
  await expect(memberA.getByText('失效')).toBeVisible()

  const memberBContext = await contextFor(browser)
  const memberB = await memberBContext.newPage()
  await memberB.goto(linkB)
  await memberB.getByLabel('用户名').fill('乙')
  await memberB.getByLabel('口令').fill('member-pass')
  await memberB.getByRole('button', { name: '激活并进入' }).click()
  await expect(memberB.getByRole('heading', { name: '考研英语' })).toBeVisible()
  await expect(memberB.getByRole('heading', { name: '前端知识' })).toHaveCount(0)

  await memberA.goto('/libraries')
  await memberA.getByRole('link', { name: '进入' }).click()
  await expect(memberA.locator('h1')).toHaveText('前端知识')
  await admin.goto('/settings/members')
  const memberRow = admin.getByRole('article').filter({ hasText: '甲' })
  await memberRow.getByRole('button', { name: '编辑授权' }).click()
  await memberRow.locator('form').getByRole('checkbox', { name: '前端知识' }).uncheck()
  await memberRow.getByRole('button', { name: '保存授权' }).click()
  const dialog = admin.getByRole('dialog', { name: '确认撤权' })
  await fits(admin, 1440)
  await expect(dialog).toContainText('前端知识')
  await expect(dialog).toContainText('记录会保留，重新授权后可再次查看')
  await fits(admin, 390)
  await buttonFits(admin, '确认撤权', 390)
  await dialog.getByRole('button', { name: '确认撤权' }).click()

  await memberA.reload()
  await expect(memberA.getByRole('alert')).toContainText('访问受限')
  await expect(memberA.getByRole('button', { name: '返回知识库' })).toBeVisible()
  await fits(memberA, 1440)
  await expect(memberA.getByRole('heading', { name: '暂无可访问的知识库' })).toBeVisible()
  await fits(memberA, 390)
  await expect(memberA.getByRole('heading', { name: '暂无可访问的知识库' })).toBeVisible()
  await memberB.goto('/libraries')
  await memberB.getByRole('link', { name: '进入' }).click()
  await expect(memberB.locator('h1')).toHaveText('考研英语')

  await fits(admin, 1440)
  await memberRow.getByRole('button', { name: '编辑授权' }).click()
  await memberRow.getByRole('checkbox', { name: '前端知识' }).check()
  await memberRow.getByRole('button', { name: '保存授权' }).click()
  await memberA.goto('/libraries')
  await expect(memberA.getByRole('heading', { name: '前端知识' })).toBeVisible()

  for (const page of [memberA, memberB]) {
    await page.goto('/settings')
    await expect(page.getByText('成员不能修改模型设置')).toBeVisible()
    await expect(page.getByRole('button', { name: '保存' })).toHaveCount(0)
  }
  await adminContext.close()
  await memberAContext.close()
  await memberBContext.close()
})
