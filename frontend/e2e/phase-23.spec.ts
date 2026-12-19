import { test, expect, type Page, type Route } from '@playwright/test'

const ok = (data: unknown) => ({ code: 0, message: 'ok', data })

const libraries = [
  { id: 'k1', name: '共享库', description: '主库', active: {}, pending: null, index_status: 'indexed' },
  { id: 'k2', name: '第二库', description: '第二', active: {}, pending: null, index_status: 'indexed' },
]

function authStatus(role: 'admin' | 'member' = 'admin') {
  return {
    code: 0,
    message: 'ok',
    data: {
      mode: role === 'admin' ? 'local' : 'public',
      authenticated: true,
      user: { id: role === 'admin' ? 'u1' : 'member-1', username: role === 'admin' ? 'admin' : '成员甲', role },
    },
  }
}

function settingsData() {
  return {
    llm: { api_key: null, last_test_at: null, base_url: '', model: '', temperature: 0.3, max_tokens: 2048, timeout: 60, enable_thinking: false },
    embedding: { api_key: null, last_test_at: null, base_url: '', model: '', batch_size: 32, dimension: null },
    rerank: { api_key: null, last_test_at: null, base_url: '', model: '', top_n: 6 },
    tavily: { api_key: null, last_test_at: null, max_results: 5, search_depth: 'basic', enabled: false },
    retrieval: { threshold: 0.3, chunk_size: 1000, overlap: 120, rrf_k: 60, bm25: true, vector_only: false },
    system: { timezone: 'Asia/Shanghai', language: 'zh-CN', log_level: 'INFO', upload_limit_mb: 100, suggest_tags: false, mastery_threshold: 2 },
    rebuild_required: [],
  }
}

const manifest = {
  format: 'study-buddy-backup',
  version: 1,
  app_version: '0.1.0',
  schema_version: 18,
  exported_at: '2026-12-15T16:00:00+08:00',
  timezone: 'Asia/Shanghai',
  scope: 'full',
  kb_ids: ['s1'],
  kbs: [{ id: 's1', name: '共享库', documents: 3, chunks: 9, embedding_model: 'alpha', dimension: 3 }],
  counts: { files: 5, bytes: 1024, document: 3, chunk: 9 },
  excluded: { cross_scope_exams: 1, attempts: 2, wrong_book: 1, paths: 0 },
  source_grants: { s1: [{ user_id: 'u9', username: '甲' }] },
}

function previewData() {
  return {
    id: 'r1',
    token: 'r1',
    filename: 'backup.zip',
    status: 'preflight',
    manifest,
    conflicts: [{ source_kb_id: 's1', name: '共享库', target_kb_id: 'k1' }],
    accounts: [{ source_username: '甲', source_role: 'member', target_exists: true }],
    options: ['new', 'overwrite', 'skip'],
    pre_import_required: true,
    excluded: manifest.excluded,
  }
}

function restoreJob(body: Record<string, unknown>) {
  const mode = String(body.mode || 'new')
  return {
    id: 'imp-1',
    filename: 'backup.zip',
    status: 'verified',
    mode,
    snapshot: 'snap-1',
    error: null,
    created_at: '2026-12-15T16:01:00Z',
    updated_at: '2026-12-15T16:01:05Z',
    report: {
      mode,
      scope: 'full',
      app_version: '0.1.0',
      exported_at: manifest.exported_at,
      imported_libraries: [{
        source_kb_id: 's1', source_name: '共享库', target_kb_id: 'k1', name: '共享库', action: mode,
        index_state: 'needs_rebuild', reason: '目标向量模型与源索引不一致',
      }],
      skipped_libraries: [],
      accounts: [{ source_username: '甲', source_role: 'member', target_user_id: 'u2', status: 'pending', action: 'map_existing' }],
      ownership_verification_required: true,
      credentials_reconfigure: true,
      credentials_note: '模型、联网和微信凭证不会随备份迁移，请在系统设置中重新配置。',
      index_rebuild: [{ target_kb_id: 'k1', name: '共享库', reason: '目标向量模型与源索引不一致' }],
      excluded: manifest.excluded,
      source_grants_reference: manifest.source_grants,
      quarantined: { records: 0, tables: {}, personal_partitions: 0 },
      pre_import_backup: mode === 'overwrite' ? 'pre-import-20261215-1600.zip' : null,
      snapshot: 'snap-1',
      verified: true,
      verified_at: '2026-12-15T16:01:05+08:00',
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

interface Ownership {
  id: string
  restore_id: string
  source_username: string
  source_role: string
  target_user_id: string | null
  target_username: string | null
  status: string
  created_at: string
  verified_at: string | null
}

interface Options {
  role?: 'admin' | 'member'
  preflightError?: boolean
  exportFail?: boolean
  ownership?: Ownership[]
}

async function installMocks(page: Page, options: Options = {}) {
  const requests: RequestRecord[] = []
  const role = options.role || 'admin'
  const jobs = new Map<string, Record<string, unknown>>()
  let jobSeq = 0
  let ownership: Ownership[] = options.ownership ? [...options.ownership] : []
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const body = jsonBody(route)
    if (['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
      requests.push({ method, path, body, query: url.search })
    }
    if (method === 'GET' && path === '/api/v1/health') return route.fulfill({ json: ok({ status: 'ok' }) })
    if (method === 'GET' && path === '/api/v1/auth/status') return route.fulfill({ json: authStatus(role) })
    if (method === 'GET' && path === '/api/v1/onboarding') {
      return route.fulfill({ json: ok({ onboarded: true, models_ready: true, library_ready: true, waiting: false, role, sample: null }) })
    }
    if (method === 'GET' && path === '/api/v1/settings') return route.fulfill({ json: ok(settingsData()) })
    if (method === 'GET' && path === '/api/v1/kb') return route.fulfill({ json: ok(libraries) })
    if (method === 'GET' && path.startsWith('/api/v1/kb/')) {
      const id = decodeURIComponent(path.slice('/api/v1/kb/'.length))
      const found = libraries.find(item => item.id === id) || libraries[0]
      return route.fulfill({ json: ok(found) })
    }
    if (method === 'POST' && /^\/api\/v1\/kb\/[^/]+\/reindex$/.test(path)) {
      return route.fulfill({ json: ok({ kb_id: path.split('/')[4], status: 'queued' }) })
    }
    if (method === 'POST' && path === '/api/v1/export/jobs') {
      jobSeq += 1
      const id = `j${jobSeq}`
      const scope = String(body.scope || 'full')
      const kbId = scope === 'kb' ? String(body.kb_id || '') : null
      const label = scope === 'full' ? 'full' : `kb-${kbId}`
      const running = { id, scope, kb_id: kbId, status: 'running', progress: 40, stage: 'packaging', filename: null, size_bytes: null, error: null, manifest: null, created_at: '2026-12-15T16:00:00Z', updated_at: '2026-12-15T16:00:00Z' }
      const finished = {
        ...running, status: options.exportFail ? 'failed' : 'done', progress: options.exportFail ? 40 : 100,
        stage: options.exportFail ? 'failed' : 'done',
        filename: options.exportFail ? null : `study-buddy-backup-20261215-1600-${label}.zip`,
        size_bytes: options.exportFail ? null : 2048,
        error: options.exportFail ? '导出失败，请检查磁盘空间' : null,
        manifest: options.exportFail ? null : manifest,
      }
      jobs.set(id, finished)
      return route.fulfill({ status: 202, json: ok(running) })
    }
    if (method === 'GET' && path === '/api/v1/export/jobs') {
      return route.fulfill({ json: ok([...jobs.values()]) })
    }
    if (method === 'GET' && /^\/api\/v1\/export\/jobs\/[^/]+$/.test(path)) {
      const id = path.split('/').pop()!
      return route.fulfill({ json: ok(jobs.get(id) || { id, scope: 'full', kb_id: null, status: 'done', progress: 100, stage: 'done', filename: 'study-buddy-backup-20261215-1600-full.zip', error: null, manifest }) })
    }
    if (method === 'POST' && path === '/api/v1/export/import/preflight') {
      if (options.preflightError) {
        return route.fulfill({ status: 422, json: { code: 1001, message: '压缩包无法读取', data: null } })
      }
      return route.fulfill({ json: ok(previewData()) })
    }
    if (method === 'POST' && path === '/api/v1/export/import/commit') {
      if (body.mode === 'overwrite' && !body.confirm) {
        return route.fulfill({ status: 409, json: { code: 2009, message: '覆盖同名库需要确认', data: null } })
      }
      return route.fulfill({ json: ok(restoreJob(body)) })
    }
    if (method === 'GET' && path === '/api/v1/members') {
      return route.fulfill({ json: ok([{ id: 'u2', username: '甲', enabled: false, libraries: [] }]) })
    }
    if (method === 'GET' && path === '/api/v1/members/invites') return route.fulfill({ json: ok([]) })
    if (method === 'GET' && path === '/api/v1/members/ownership') return route.fulfill({ json: ok(ownership) })
    if (method === 'POST' && /^\/api\/v1\/members\/ownership\/[^/]+$/.test(path)) {
      const id = path.split('/').pop()!
      ownership = ownership.map(item => item.id === id && body.verified ? { ...item, status: 'verified', verified_at: '2026-12-15T16:02:00Z' } : item)
      return route.fulfill({ json: ok({ id, status: body.verified ? 'verified' : 'quarantined' }) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  return requests
}

test('library export entry starts single-library and full exports with progress and download', async ({ page }) => {
  const requests = await installMocks(page)
  await page.emulateMedia({ colorScheme: 'light' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/libraries')
  const card = page.getByRole('article', { name: '共享库' })
  await expect(card.getByRole('link', { name: '导出' })).toHaveAttribute('href', '/settings/data?kb=k1')
  await card.getByRole('link', { name: '导出' }).click()
  await expect(page).toHaveURL(/\/settings\/data\?kb=k1$/)
  await expect(page.getByRole('heading', { name: '数据管理', level: 1 })).toBeVisible()
  await expect(page.getByLabel('选择知识库')).toHaveValue('k1')
  await expect(page.getByRole('radio', { name: '单个知识库' })).toBeChecked()
  await page.getByRole('button', { name: '开始导出' }).click()
  await expect(page.getByText('导出中 · 40%')).toBeVisible()
  await expect(page.getByRole('link', { name: /下载 study-buddy-backup-.*-kb-k1\.zip/ })).toBeVisible()
  const single = requests.find(item => item.method === 'POST' && item.path === '/api/v1/export/jobs')
  expect(single?.body).toMatchObject({ scope: 'kb', kb_id: 'k1' })

  await page.getByRole('radio', { name: '全量数据' }).check()
  await page.getByRole('button', { name: '开始导出' }).click()
  await expect(page.getByRole('link', { name: /下载 study-buddy-backup-.*-full\.zip/ })).toBeVisible()
  const exportBodies = requests.filter(item => item.method === 'POST' && item.path === '/api/v1/export/jobs').map(item => item.body)
  expect(exportBodies.some(body => body.scope === 'full')).toBe(true)

  await page.emulateMedia({ colorScheme: 'dark' })
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim())).toBe('#0f1726')
  await page.setViewportSize({ width: 768, height: 1024 })
  await expect(page.getByRole('heading', { name: '数据管理', level: 1 })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('preflight shows scope and conflicts, overwrite needs confirmation, success report links rebuild and members', async ({ page }) => {
  const requests = await installMocks(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings/data')
  await page.getByLabel('选择备份包').setInputFiles({
    name: 'backup.zip', mimeType: 'application/zip', buffer: Buffer.from('zip-content'),
  })
  const dialog = page.getByRole('dialog', { name: '导入备份' })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('导入预检')
  await expect(dialog).toContainText('共享库')
  await expect(dialog).toContainText('跨范围排除')
  await expect(dialog).toContainText('同名库冲突')
  await expect(dialog).toContainText('甲')
  await dialog.getByRole('radio', { name: '覆盖同名库' }).check()
  await expect(dialog).toContainText('恢复前副本')
  const confirm = dialog.getByRole('button', { name: '开始导入' })
  await expect(confirm).toBeDisabled()
  await dialog.getByLabel('我确认覆盖同名库，并已了解恢复前副本').check()
  await expect(confirm).toBeEnabled()
  await confirm.click()
  await expect(dialog).toContainText('恢复报告')
  await expect(dialog).toContainText('已验证')
  await expect(dialog).toContainText('重新配置')
  await expect(dialog.getByRole('link', { name: '前往成员管理核对归属' })).toHaveAttribute('href', '/settings/members')
  await expect(dialog).toContainText('索引待重建')
  await expect(dialog).toContainText('共享库')
  await expect(dialog).toContainText('恢复前副本')
  const commitRequest = requests.find(item => item.method === 'POST' && item.path === '/api/v1/export/import/commit')
  expect(commitRequest?.body).toMatchObject({ token: 'r1', mode: 'overwrite', confirm: true })
  await dialog.getByRole('button', { name: '重建索引' }).click()
  await expect(dialog.getByRole('status').filter({ hasText: '已开始重建索引' })).toBeVisible()
  expect(requests.some(item => item.method === 'POST' && item.path === '/api/v1/kb/k1/reindex')).toBe(true)
  await page.setViewportSize({ width: 768, height: 1024 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
  expect(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth + 1)).toBe(true)
  await dialog.getByRole('button', { name: '关闭' }).click()
  await expect(dialog).toBeHidden()
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
})

test('corrupt package and failed export show actionable failure feedback without closing the page', async ({ page }) => {
  await installMocks(page, { preflightError: true, exportFail: true })
  await page.goto('/settings/data')
  await page.getByRole('button', { name: '开始导出' }).click()
  await expect(page.getByRole('alert').filter({ hasText: '导出失败，请检查磁盘空间' })).toBeVisible()
  await page.getByLabel('选择备份包').setInputFiles({
    name: 'broken.zip', mimeType: 'application/zip', buffer: Buffer.from('not-a-zip'),
  })
  await expect(page.getByRole('alert').filter({ hasText: '压缩包无法读取' })).toBeVisible()
  await expect(page.getByRole('dialog', { name: '导入备份' })).toBeHidden()
  await expect(page.getByRole('heading', { name: '导出备份' })).toBeVisible()
})

test('members get no export or import controls', async ({ page }) => {
  await installMocks(page, { role: 'member' })
  await page.goto('/settings/data')
  await expect(page.getByRole('heading', { name: '数据管理', level: 1 })).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('没有操作权限')
  await expect(page.getByRole('button', { name: '开始导出' })).toHaveCount(0)
  await expect(page.getByLabel('选择备份包')).toHaveCount(0)
})

test('member settings verifies imported account ownership', async ({ page }) => {
  const requests = await installMocks(page, {
    ownership: [{
      id: 'm1', restore_id: 'r1', source_username: '乙', source_role: 'member',
      target_user_id: 'u3', target_username: '乙', status: 'pending',
      created_at: '2026-12-15T16:01:00Z', verified_at: null,
    }],
  })
  await page.setViewportSize({ width: 768, height: 1024 })
  await page.goto('/settings/members')
  await expect(page.getByRole('heading', { name: '导入账号归属', level: 2 })).toBeVisible()
  const row = page.locator('.ownership article').filter({ hasText: '乙' }).filter({ hasText: '待核对' }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: '确认归属' }).click()
  await expect.poll(() => requests.some(item => item.method === 'POST' && item.path === '/api/v1/members/ownership/m1' && item.body.verified === true)).toBe(true)
  await expect(page.locator('.ownership')).toContainText('已核对')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})
