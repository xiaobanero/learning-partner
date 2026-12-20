import { test, expect, type Page, type Route } from '@playwright/test'

const ok = (data: unknown) => ({ code: 0, message: 'ok', data })

const libraries = [
  { id: 'k1', name: '共享库', description: '主库', active: {}, pending: null, index_status: 'indexed' },
  { id: 'k2', name: '第二库', description: '第二', active: {}, pending: null, index_status: 'indexed' },
]

const members = [
  { id: 'u1', username: 'admin', role: 'admin', enabled: true, libraries: [] },
  { id: 'u2', username: '成员甲', role: 'member', enabled: true, libraries: [] },
  { id: 'u3', username: '成员乙', role: 'member', enabled: true, libraries: [] },
]

function authStatus(role: 'admin' | 'member' = 'admin') {
  return {
    code: 0,
    message: 'ok',
    data: {
      mode: role === 'admin' ? 'local' : 'public',
      authenticated: true,
      user: {
        id: role === 'admin' ? 'u1' : 'member-1',
        username: role === 'admin' ? 'admin' : '成员甲',
        role,
      },
    },
  }
}

const jsonBody = (route: Route) => {
  try {
    return (route.request().postDataJSON() as Record<string, unknown>) || {}
  } catch {
    return {}
  }
}

interface RequestRecord {
  method: string
  path: string
  body: Record<string, unknown>
  query: string
}

interface WechatControl {
  status: Record<string, unknown>
  allow: Record<string, unknown>[]
  settings: Record<string, unknown>
  qrRequests: number
}

interface Options {
  role?: 'admin' | 'member'
  status?: Record<string, unknown>
  overviewFeatures?: Record<string, unknown>
}

async function installMocks(page: Page, options: Options = {}) {
  const requests: RequestRecord[] = []
  const role = options.role || 'admin'
  const control: WechatControl = {
    status: options.status || {
      state: 'WAITING', phase: 'WAITING', connected: false, loop_alive: false,
      login_loop_alive: true, restored: false, has_qr: true, qr_available: true,
      bot_id: null, user_id: null, saved_at: null, last_error: '',
      last_heartbeat: null,
    },
    allow: [
      {
        user_id: 'wx_a', app_user_id: 'u2', username: '成员甲', default_kb_id: 'k1',
        default_kb_name: '共享库', alias: '甲微信', enabled: true,
        added_at: '2026-12-15T01:00:00Z', last_seen_at: '2026-12-15T02:00:00Z',
      },
    ],
    settings: { default_kb_id: 'k1', max_chunks: 8, chunk_length: 120 },
    qrRequests: 0,
  }
  const wechatSession = {
    id: 'wechat-s1', title: '微信里的问题', kb_id: 'k1', channel: 'wechat',
    wechat_user: 'wx_a', created_at: '2026-12-15T01:00:00Z', updated_at: '2026-12-15T02:00:00Z',
    messages: [{ id: 'wm1', question: '微信里的问题', answer: '微信回答', mode: 'kb', status: 'done', sources: [] }],
  }
  const webSession = {
    id: 'web-s1', title: '网页里的问题', kb_id: 'k1', channel: 'web',
    wechat_user: null, created_at: '2026-12-15T01:00:00Z', updated_at: '2026-12-15T01:30:00Z',
    messages: [{ id: 'm1', question: '网页里的问题', answer: '网页回答', mode: 'kb', status: 'done', sources: [] }],
  }
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const body = jsonBody(route)
    if (['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
      requests.push({ method, path, body, query: url.search })
    }
    if (method === 'GET' && path === '/api/v1/health') {
      return route.fulfill({ json: ok({ status: 'ok' }) })
    }
    if (method === 'GET' && path === '/api/v1/auth/status') {
      return route.fulfill({ json: authStatus(role) })
    }
    if (method === 'GET' && path === '/api/v1/onboarding') {
      return route.fulfill({
        json: ok({
          onboarded: true, models_ready: true, library_ready: true, waiting: false,
          role, sample: null,
        }),
      })
    }
    if (method === 'GET' && path === '/api/v1/kb') {
      return route.fulfill({ json: ok(libraries) })
    }
    if (method === 'GET' && path === '/api/v1/members') {
      return route.fulfill({ json: ok(members) })
    }
    if (method === 'GET' && path === '/api/v1/notes') {
      return route.fulfill({ json: ok([]) })
    }
    if (method === 'GET' && path === '/api/v1/wechat/status') {
      return route.fulfill({ json: ok(control.status) })
    }
    if (method === 'POST' && path === '/api/v1/wechat/login') {
      control.status = {
        ...control.status, state: 'WAITING', phase: 'WAITING', connected: false,
        has_qr: true, qr_available: true, last_error: '',
      }
      return route.fulfill({ json: ok(control.status) })
    }
    if (method === 'POST' && path === '/api/v1/wechat/logout') {
      control.status = {
        ...control.status, state: 'IDLE', phase: 'IDLE', connected: false,
        has_qr: false, qr_available: false, last_error: '',
      }
      return route.fulfill({ json: ok(control.status) })
    }
    if (method === 'GET' && path === '/api/v1/wechat/qr.png') {
      control.qrRequests += 1
      return route.fulfill({
        status: 200, contentType: 'image/svg+xml',
        body: '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200"><rect width="200" height="200" fill="#000"/></svg>',
      })
    }
    if (method === 'GET' && path === '/api/v1/wechat/accounts') {
      return route.fulfill({
        json: ok(members.filter(item => item.enabled !== false).map(item => ({
          id: item.id, username: item.username, role: item.role,
        }))),
      })
    }
    if (method === 'GET' && path === '/api/v1/wechat/allow') {
      return route.fulfill({ json: ok(control.allow) })
    }
    if (method === 'POST' && path === '/api/v1/wechat/allow') {
      const row = {
        user_id: body.user_id, app_user_id: body.app_user_id,
        username: members.find(item => item.id === body.app_user_id)?.username || '',
        default_kb_id: body.default_kb_id || null, default_kb_name: null,
        alias: body.alias || null, enabled: body.enabled !== false,
        added_at: '2026-12-15T03:00:00Z', last_seen_at: null,
      }
      control.allow = [...control.allow, row]
      return route.fulfill({ status: 201, json: ok(row) })
    }
    if (method === 'PATCH' && /^\/api\/v1\/wechat\/allow\/[^/]+$/.test(path)) {
      const userId = decodeURIComponent(path.split('/').pop() || '')
      control.allow = control.allow.map(item => (
        item.user_id === userId ? { ...item, ...body } : item
      ))
      return route.fulfill({
        json: ok(control.allow.find(item => item.user_id === userId)),
      })
    }
    if (method === 'DELETE' && /^\/api\/v1\/wechat\/allow\/[^/]+$/.test(path)) {
      const userId = decodeURIComponent(path.split('/').pop() || '')
      control.allow = control.allow.filter(item => item.user_id !== userId)
      return route.fulfill({ json: ok(null) })
    }
    if (method === 'GET' && path === '/api/v1/wechat/settings') {
      return route.fulfill({ json: ok(control.settings) })
    }
    if (method === 'PUT' && path === '/api/v1/wechat/settings') {
      control.settings = { ...control.settings, ...body }
      return route.fulfill({ json: ok(control.settings) })
    }
    if (method === 'GET' && path === '/api/v1/wechat/messages') {
      return route.fulfill({
        json: ok([
          {
            id: 2, direction: 'out', user_id: 'wx_a', kind: 'reply',
            text: '根据关键字问题回答（完）', created_at: '2026-12-15T02:00:05Z',
          },
          {
            id: 1, direction: 'in', user_id: 'wx_a', kind: 'inbound',
            text: '这个问题怎么理解', created_at: '2026-12-15T02:00:00Z',
          },
        ]),
      })
    }
    if (method === 'GET' && path === '/api/v1/qa/sessions') {
      const channel = url.searchParams.get('channel') || 'all'
      const rows = channel === 'wechat' ? [wechatSession]
        : channel === 'web' ? [webSession] : [wechatSession, webSession]
      return route.fulfill({ json: ok(rows) })
    }
    if (method === 'GET' && /^\/api\/v1\/qa\/sessions\/[^/]+$/.test(path)) {
      const id = decodeURIComponent(path.split('/').pop() || '')
      const found = [wechatSession, webSession].find(item => item.id === id)
      if (found) return route.fulfill({ json: ok(found) })
      return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
    }
    if (method === 'GET' && path === '/api/v1/stats/overview') {
      const features = {
        backup: { state: 'success', label: '备份成功', href: '/settings/data' },
        wechat: options.overviewFeatures || {
          state: 'success', label: '微信已连接', href: '/wechat', connected: true,
          phase: 'CONNECTED', last_error: null, last_heartbeat: '2026-12-15T02:00:00Z',
        },
      }
      return route.fulfill({
        json: ok({
          state: 'ok', timezone: 'Asia/Shanghai', today: '2026-12-15',
          scope: { kb_id: 'k1', kb_ids: ['k1'], libraries },
          stats: { documents: 1, chunks: 2, entities: 0, qa: 1 },
          today_tasks: [], plans: { count: 0, has_plan: false },
          recent_documents: [], wrongbook: { pending_review: 0, items: [] },
          features, errors: {},
          service: {
            health: { database: 'ok', storage: { db: 'ok', vdb: 'ok', graph: 'ok' } },
            models: {
              llm: { configured: true, ready: true },
              embedding: { configured: true, ready: true },
              ready: true, configured: true, title: '大模型与向量模型均已通过自检',
            },
            failed_ingestions: { count: 0, items: [] },
          },
        }),
      })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  return { requests, control }
}

test('admin manages QR connection, whitelist bindings, quick settings, logs and record link', async ({ page }) => {
  const { requests, control } = await installMocks(page)
  await page.emulateMedia({ colorScheme: 'light' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/wechat')
  await expect(page.getByRole('heading', { name: '微信助手', level: 1 })).toBeVisible()
  const statusRegion = page.getByRole('region', { name: '连接状态' })
  await expect(statusRegion).toContainText('等待扫码')
  const qr = page.getByRole('img', { name: '微信登录二维码' })
  await expect(qr).toBeVisible()
  await expect(qr).toHaveAttribute('src', /\/api\/v1\/wechat\/qr\.png/)
  expect(control.qrRequests).toBeGreaterThan(0)

  await statusRegion.getByRole('button', { name: '断开' }).click()
  await expect.poll(() => requests.some(item => item.method === 'POST' && item.path === '/api/v1/wechat/logout')).toBe(true)
  await expect(statusRegion).toContainText('未连接')
  await expect(page.getByRole('img', { name: '微信登录二维码' })).toHaveCount(0)

  await statusRegion.getByRole('button', { name: '重新连接' }).click()
  await expect.poll(() => requests.some(item => item.method === 'POST' && item.path === '/api/v1/wechat/login')).toBe(true)
  await expect(statusRegion).toContainText('等待扫码')
  await expect(page.getByRole('img', { name: '微信登录二维码' })).toBeVisible()

  const allowPanel = page.getByRole('region', { name: '白名单管理' })
  const row = allowPanel.getByRole('listitem').filter({ hasText: 'wx_a' }).first()
  await expect(row).toBeVisible()
  await expect(row.getByLabel('别名 wx_a')).toHaveValue('甲微信')
  await allowPanel.getByLabel('微信用户 ID').fill('wx_new')
  await expect(allowPanel.getByLabel('绑定应用账号').locator('option[value="u1"]'))
    .toContainText('admin（管理员）')
  await allowPanel.getByLabel('绑定应用账号').selectOption('u3')
  await allowPanel.getByLabel('备注').fill('乙微信')
  await allowPanel.getByRole('button', { name: '添加绑定' }).click()
  await expect.poll(() => requests.some(item => item.method === 'POST' && item.path === '/api/v1/wechat/allow')).toBe(true)
  const added = requests.find(item => item.method === 'POST' && item.path === '/api/v1/wechat/allow')
  expect(added?.body).toMatchObject({ user_id: 'wx_new', app_user_id: 'u3', alias: '乙微信' })
  const newRow = allowPanel.getByRole('listitem').filter({ hasText: 'wx_new' }).first()
  await expect(newRow).toBeVisible()
  await newRow.getByLabel(/启用/).uncheck()
  await expect.poll(() => requests.some(item => item.method === 'PATCH' && item.path === '/api/v1/wechat/allow/wx_new' && item.body.enabled === false)).toBe(true)
  await newRow.getByRole('button', { name: '删除' }).click()
  await expect.poll(() => requests.some(item => item.method === 'DELETE' && item.path === '/api/v1/wechat/allow/wx_new')).toBe(true)
  await expect(allowPanel.getByRole('listitem').filter({ hasText: 'wx_new' })).toHaveCount(0)

  const settingsPanel = page.getByRole('region', { name: '快速模式设置' })
  await settingsPanel.getByLabel('默认知识库').selectOption('k2')
  await settingsPanel.getByLabel('推送上限').fill('6')
  await settingsPanel.getByLabel('单条阈值').fill('80')
  await settingsPanel.getByRole('button', { name: '保存设置' }).click()
  await expect.poll(() => requests.some(item => item.method === 'PUT' && item.path === '/api/v1/wechat/settings')).toBe(true)
  const saved = requests.find(item => item.method === 'PUT' && item.path === '/api/v1/wechat/settings')
  expect(saved?.body).toEqual({ default_kb_id: 'k2', max_chunks: 6, chunk_length: 80 })
  await expect(settingsPanel.getByRole('status')).toContainText('已保存')

  const logs = page.getByRole('region', { name: '消息日志' })
  await expect(logs.getByRole('listitem')).toHaveCount(2)
  await expect(logs).toContainText('这个问题怎么理解')
  const recordLink = page.getByRole('link', { name: '查看微信记录' })
  await expect(recordLink).toHaveAttribute('href', '/qa?channel=wechat')
  await recordLink.click()
  await expect(page).toHaveURL(/\/qa\?channel=wechat$/)
  await expect(page.getByLabel('渠道')).toHaveValue('wechat')
  await expect(page.getByRole('button', { name: /微信里的问题/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /网页里的问题/ })).toHaveCount(0)
  expect(requests.some(item => item.method === 'GET' && item.path === '/api/v1/qa/sessions' && item.query.includes('channel=wechat'))).toBe(true)

  await page.emulateMedia({ colorScheme: 'dark' })
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  await page.goto('/wechat')
  await page.setViewportSize({ width: 768, height: 1024 })
  await expect(page.getByRole('heading', { name: '微信助手', level: 1 })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('expired QR state prompts reconnect and renders a fresh QR image', async ({ page }) => {
  const { requests } = await installMocks(page, {
    status: {
      state: 'EXPIRED', phase: 'EXPIRED', connected: false, loop_alive: false,
      login_loop_alive: false, restored: false, has_qr: false, qr_available: false,
      bot_id: null, user_id: null, saved_at: null,
      last_error: '二维码已过期，请重新扫码', last_heartbeat: null,
    },
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/wechat')
  const statusRegion = page.getByRole('region', { name: '连接状态' })
  await expect(statusRegion).toContainText('已过期')
  await expect(statusRegion).toContainText('请重新连接')
  await expect(page.getByRole('img', { name: '微信登录二维码' })).toHaveCount(0)
  await statusRegion.getByRole('button', { name: '重新连接' }).click()
  await expect.poll(() => requests.some(item => item.method === 'POST' && item.path === '/api/v1/wechat/login')).toBe(true)
  await expect(page.getByRole('img', { name: '微信登录二维码' })).toBeVisible()
})

test('QA page channel filter switches between all, web and wechat sessions', async ({ page }) => {
  const { requests } = await installMocks(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/qa?channel=wechat')
  await expect(page.getByRole('heading', { name: '知识问答', level: 1 })).toBeVisible()
  const filter = page.getByLabel('渠道')
  await expect(filter).toHaveValue('wechat')
  await expect(page.getByRole('button', { name: /微信里的问题/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /网页里的问题/ })).toHaveCount(0)
  await filter.selectOption('web')
  await expect.poll(() => requests.some(item => item.method === 'GET' && item.path === '/api/v1/qa/sessions' && item.query.includes('channel=web'))).toBe(true)
  await expect(page.getByRole('button', { name: /网页里的问题/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /微信里的问题/ })).toHaveCount(0)
  await filter.selectOption('all')
  await expect(page.getByRole('button', { name: /微信里的问题/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /网页里的问题/ })).toBeVisible()
})

test('dashboard shows real WeChat connected and expired failure states', async ({ page }) => {
  const { requests } = await installMocks(page)
  await page.addInitScript(() => localStorage.setItem('study-buddy.libraryId', 'k1'))
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  const features = page.getByRole('region', { name: '功能状态' })
  await expect(features).toContainText('微信已连接')
  const link = features.getByRole('link', { name: '微信设置' })
  await expect(link).toHaveAttribute('href', '/wechat')
  await link.click()
  await expect(page).toHaveURL(/\/wechat$/)

  await page.unroute('**/api/v1/**')
  await installMocks(page, {
    overviewFeatures: {
      state: 'failed', label: '微信会话已过期，请重新扫码', href: '/wechat',
      connected: false, phase: 'EXPIRED', last_error: '会话已过期，请重新扫码',
      last_heartbeat: null,
    },
  })
  await page.goto('/')
  await expect(features).toContainText('微信会话已过期，请重新扫码')
  await expect(features).toContainText('会话已过期，请重新扫码')
  expect(requests.some(item => item.method === 'GET' && item.path === '/api/v1/wechat/status')).toBe(true)
})

test('members never receive WeChat admin controls', async ({ page }) => {
  await installMocks(page, { role: 'member' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/wechat')
  await expect(page.getByRole('heading', { name: '微信助手', level: 1 })).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('仅管理员')
  await expect(page.getByRole('button', { name: '重新连接' })).toHaveCount(0)
  await expect(page.getByRole('table')).toHaveCount(0)
})
