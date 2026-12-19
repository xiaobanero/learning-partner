import { test, expect, type Page, type Route } from '@playwright/test'

const ok = (data: unknown) => ({ code: 0, message: 'ok', data })

const libraries = [
  { id: 'k1', name: '共享库', description: '主库', active: {}, pending: null, index_status: 'indexed' },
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

function settingsData() {
  return {
    llm: {
      api_key: null, last_test_at: null, base_url: '', model: '',
      temperature: 0.3, max_tokens: 2048, timeout: 60, enable_thinking: false,
    },
    embedding: {
      api_key: null, last_test_at: null, base_url: '', model: '', batch_size: 32, dimension: null,
    },
    rerank: { api_key: null, last_test_at: null, base_url: '', model: '', top_n: 6 },
    tavily: {
      api_key: null, last_test_at: null, max_results: 5, search_depth: 'basic', enabled: false,
    },
    retrieval: {
      threshold: 0.3, chunk_size: 1000, overlap: 120, rrf_k: 60, bm25: true, vector_only: false,
    },
    system: {
      timezone: 'Asia/Shanghai', language: 'zh-CN', log_level: 'INFO', upload_limit_mb: 100,
      suggest_tags: false, mastery_threshold: 2,
    },
    rebuild_required: [],
  }
}

function manifest(kbIds = ['k1']) {
  return {
    format: 'study-buddy-backup',
    version: 1,
    app_version: '0.1.0',
    schema_version: 18,
    exported_at: '2026-12-15T03:00:00+08:00',
    timezone: 'Asia/Shanghai',
    scope: 'full',
    kb_ids: kbIds,
    kbs: [{ id: 'k1', name: '共享库', documents: 1, chunks: 2 }],
    counts: { files: 3, bytes: 1024, document: 1, chunk: 2 },
  }
}

function backupItem(overrides: Record<string, unknown> = {}) {
  return {
    id: 'b1',
    kind: 'scheduled',
    scope: 'full',
    kb_id: null,
    status: 'done',
    progress: 100,
    stage: 'done',
    filename: 'study-buddy-auto-20261215-0300.zip',
    size_bytes: 18_400_000,
    error: null,
    manifest: { ...manifest(), backup: { kind: 'scheduled', plan_date: '2026-12-15' } },
    created_at: '2026-12-15T03:00:00+08:00',
    updated_at: '2026-12-15T03:00:04+08:00',
    plan_date: '2026-12-15',
    directory: 'backups/b1',
    duration_ms: 4200,
    downloadable: true,
    ...overrides,
  }
}

const initialBackups = [
  backupItem(),
  backupItem({
    id: 'b2',
    kind: 'scheduled',
    status: 'failed',
    progress: 10,
    stage: 'failed',
    filename: null,
    size_bytes: null,
    error: '磁盘剩余空间不足：需要 100 字节，剩余 10 字节',
    manifest: null,
    created_at: '2026-12-14T03:00:00+08:00',
    updated_at: '2026-12-14T03:00:01+08:00',
    plan_date: '2026-12-14',
    directory: null,
    duration_ms: 120,
    downloadable: false,
  }),
]

function scheduleView(schedule: Record<string, unknown>, backups: Record<string, unknown>[]) {
  return {
    ...schedule,
    effective_timezone: schedule.timezone || 'Asia/Shanghai',
    directory: `data/${String(schedule.path || 'backups')}`,
    last_backup: backups[0] || null,
    disk: {
      free_bytes: 42 * 1024 * 1024 * 1024,
      total_bytes: 100 * 1024 * 1024 * 1024,
      backup_bytes: 128 * 1024 * 1024,
    },
  }
}

function restoreJob(filename: string) {
  return {
    id: 'restore-1',
    filename,
    status: 'verified',
    mode: 'overwrite',
    snapshot: 'snap-1',
    error: null,
    created_at: '2026-12-15T17:00:00+08:00',
    updated_at: '2026-12-15T17:00:05+08:00',
    report: {
      mode: 'overwrite',
      scope: 'full',
      app_version: '0.1.0',
      exported_at: '2026-12-15T03:00:00+08:00',
      imported_libraries: [{
        source_kb_id: 'k1', source_name: '共享库', target_kb_id: 'k1', name: '共享库',
        action: 'overwrite', index_state: 'reusable', reason: '',
      }],
      skipped_libraries: [],
      accounts: [],
      ownership_verification_required: false,
      credentials_reconfigure: true,
      credentials_note: '模型、联网和微信凭证不会随备份迁移，请在系统设置中重新配置。',
      index_rebuild: [],
      excluded: {},
      quarantined: { records: 0, tables: {}, personal_partitions: 0 },
      pre_import_backup: 'study-buddy-pre-restore-20261215-1700.zip',
      snapshot: 'snap-1',
      verified: true,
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

interface Options {
  role?: 'admin' | 'member'
  dashboardBackup?: Record<string, unknown>
}

async function installMocks(page: Page, options: Options = {}) {
  const requests: RequestRecord[] = []
  const role = options.role || 'admin'
  const schedule: Record<string, unknown> = {
    enabled: true,
    time: '03:00',
    timezone: 'Asia/Shanghai',
    path: 'backups',
    retention: 7,
    max_size_bytes: 2 * 1024 * 1024 * 1024,
    last_scheduled_date: '2026-12-15',
    next_run_at: '2026-12-16T03:00:00+08:00',
  }
  let backups: Record<string, unknown>[] = initialBackups.map(item => ({ ...item }))
  let sequence = 10
  const completedJobs = new Map<string, Record<string, unknown>>()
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
    if (method === 'GET' && path === '/api/v1/settings') {
      return route.fulfill({ json: ok(settingsData()) })
    }
    if (method === 'GET' && path === '/api/v1/kb') {
      return route.fulfill({ json: ok(libraries) })
    }
    if (method === 'GET' && path.startsWith('/api/v1/kb/')) {
      const id = decodeURIComponent(path.slice('/api/v1/kb/'.length))
      const found = libraries.find(item => item.id === id) || libraries[0]
      return route.fulfill({ json: ok(found) })
    }
    if (method === 'GET' && path === '/api/v1/export/jobs') {
      return route.fulfill({ json: ok([]) })
    }
    if (method === 'GET' && path === '/api/v1/backups/schedule') {
      return route.fulfill({ json: ok(scheduleView(schedule, backups)) })
    }
    if (method === 'PUT' && path === '/api/v1/backups/schedule') {
      Object.assign(schedule, body)
      return route.fulfill({ json: ok(scheduleView(schedule, backups)) })
    }
    if (method === 'GET' && path === '/api/v1/backups') {
      return route.fulfill({ json: ok(backups) })
    }
    if (method === 'POST' && path === '/api/v1/backups/run') {
      sequence += 1
      const id = `b${sequence}`
      const running = backupItem({
        id,
        kind: 'manual',
        status: 'running',
        progress: 30,
        stage: 'packaging',
        filename: null,
        size_bytes: null,
        manifest: null,
        created_at: '2026-12-15T17:00:00+08:00',
        updated_at: '2026-12-15T17:00:00+08:00',
        plan_date: null,
        directory: null,
        duration_ms: null,
        downloadable: false,
      })
      backups = [running, ...backups]
      completedJobs.set(id, backupItem({
        id,
        kind: 'manual',
        status: 'done',
        progress: 100,
        filename: 'study-buddy-manual-20261215-1700.zip',
        size_bytes: 19_000_000,
        manifest: { ...manifest(), backup: { kind: 'manual', plan_date: null } },
        created_at: '2026-12-15T17:00:00+08:00',
        updated_at: '2026-12-15T17:00:03+08:00',
        plan_date: null,
        directory: `backups/${id}`,
        duration_ms: 3500,
        downloadable: true,
      }))
      return route.fulfill({ status: 202, json: ok(running) })
    }
    if (method === 'POST' && /^\/api\/v1\/backups\/[^/]+\/restore$/.test(path)) {
      const id = decodeURIComponent(path.split('/')[4])
      if (body.confirm !== 'RESTORE') {
        return route.fulfill({
          status: 422,
          json: { code: 1001, message: '请输入 RESTORE 确认恢复', data: null },
        })
      }
      const target = backups.find(item => item.id === id)
      const preRestore = backupItem({
        id: 'pre-1',
        kind: 'pre-restore',
        filename: 'study-buddy-pre-restore-20261215-1700.zip',
        size_bytes: 18_300_000,
        manifest: { ...manifest(), backup: { kind: 'pre-restore', plan_date: null } },
        created_at: '2026-12-15T17:00:00+08:00',
        updated_at: '2026-12-15T17:00:02+08:00',
        plan_date: null,
        directory: 'backups/pre-1',
        duration_ms: 2100,
      })
      backups = [preRestore, ...backups]
      return route.fulfill({
        json: ok(restoreJob(String(target?.filename || 'study-buddy-auto-20261215-0300.zip'))),
      })
    }
    if (method === 'GET' && /^\/api\/v1\/backups\/[^/]+\/download$/.test(path)) {
      return route.fulfill({ status: 200, contentType: 'application/zip', body: 'PK-test' })
    }
    if (method === 'GET' && /^\/api\/v1\/backups\/[^/]+$/.test(path)) {
      const id = decodeURIComponent(path.split('/').pop() || '')
      const finished = completedJobs.get(id)
      if (finished) {
        backups = backups.map(item => (item.id === id ? finished : item))
        return route.fulfill({ json: ok(finished) })
      }
      const found = backups.find(item => item.id === id)
      if (found) return route.fulfill({ json: ok(found) })
      return route.fulfill({ status: 404, json: { code: 2004, message: '备份不存在', data: null } })
    }
    if (method === 'DELETE' && /^\/api\/v1\/backups\/[^/]+$/.test(path)) {
      const id = decodeURIComponent(path.split('/').pop() || '')
      backups = backups.filter(item => item.id !== id)
      return route.fulfill({ json: ok({ id, deleted: true }) })
    }
    if (method === 'GET' && path === '/api/v1/stats/overview') {
      const backupFeature = options.dashboardBackup || {
        state: 'success',
        label: '备份成功',
        href: '/settings/data',
        last_backup_at: '2026-12-15T03:00:04+08:00',
        last_status: 'done',
        last_error: null,
        last_kind: 'scheduled',
        auto_enabled: true,
      }
      return route.fulfill({
        json: ok({
          state: 'ok',
          timezone: 'Asia/Shanghai',
          today: '2026-12-15',
          scope: { kb_id: 'k1', kb_ids: ['k1'], libraries },
          stats: { documents: 1, chunks: 2, entities: 0, qa: 0 },
          today_tasks: [],
          plans: { count: 0, has_plan: false },
          recent_documents: [],
          wrongbook: { pending_review: 0, items: [] },
          features: {
            backup: backupFeature,
            wechat: { state: 'pending', label: '待开发 · 阶段 25' },
          },
          errors: {},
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
  return requests
}

test('admin configures schedule, sees status size duration and saves in themed responsive layout', async ({ page }) => {
  const requests = await installMocks(page)
  await page.emulateMedia({ colorScheme: 'light' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings/data')
  await expect(page.getByRole('heading', { name: '数据管理', level: 1 })).toBeVisible()
  const panel = page.getByRole('region', { name: '自动备份' })
  await expect(panel).toBeVisible()
  await expect(panel.getByLabel('启用自动备份')).toBeChecked()
  await expect(panel.getByLabel('备份时间')).toHaveValue('03:00')
  await expect(panel.getByLabel('计划时区')).toHaveValue('Asia/Shanghai')
  await expect(panel.getByLabel('备份目录')).toHaveValue('backups')
  await expect(panel.getByLabel('保留份数')).toHaveValue('7')
  await expect(panel).toContainText('磁盘剩余')
  await expect(panel).toContainText('备份占用')
  await expect(panel).toContainText('data/backups')

  const list = panel.getByRole('list', { name: '备份记录' })
  const doneRow = list.getByRole('listitem').filter({ hasText: 'study-buddy-auto-20261215-0300.zip' })
  await expect(doneRow).toContainText('自动')
  await expect(doneRow).toContainText('成功')
  await expect(doneRow).toContainText('17.5 MB')
  await expect(doneRow).toContainText('4.2 秒')
  const failedRow = list.getByRole('listitem').filter({ hasText: '磁盘剩余空间不足' })
  await expect(failedRow).toContainText('失败')

  await panel.getByLabel('备份时间').fill('04:15')
  await panel.getByLabel('计划时区').fill('UTC')
  await panel.getByLabel('备份目录').fill('backups/nightly')
  await panel.getByLabel('保留份数').fill('3')
  await panel.getByRole('button', { name: '保存计划' }).click()
  await expect.poll(
    () => requests.filter(item => item.method === 'PUT' && item.path === '/api/v1/backups/schedule').length,
  ).toBe(1)
  const saved = requests.find(item => item.method === 'PUT' && item.path === '/api/v1/backups/schedule')
  expect(saved?.body).toMatchObject({
    enabled: true, time: '04:15', timezone: 'UTC', path: 'backups/nightly', retention: 3,
  })
  await expect(panel.getByRole('status')).toContainText('已保存')
  await expect(panel).toContainText('当前生效：UTC')

  await page.emulateMedia({ colorScheme: 'dark' })
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  expect(await page.evaluate(
    () => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim(),
  )).toBe('#0f1726')
  await page.setViewportSize({ width: 768, height: 1024 })
  await expect(panel).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('manual backup triggers polling, appears with download link and can be deleted', async ({ page }) => {
  const requests = await installMocks(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings/data')
  const panel = page.getByRole('region', { name: '自动备份' })
  await panel.getByRole('button', { name: '立即备份' }).click()
  await expect.poll(
    () => requests.some(item => item.method === 'POST' && item.path === '/api/v1/backups/run'),
  ).toBe(true)
  const list = panel.getByRole('list', { name: '备份记录' })
  const row = list.getByRole('listitem').filter({ hasText: 'study-buddy-manual-20261215-1700.zip' })
  await expect(row).toBeVisible()
  await expect(row).toContainText('手动')
  await expect(row).toContainText('成功')
  const download = row.getByRole('link', { name: '下载' })
  await expect(download).toHaveAttribute('href', /\/api\/v1\/backups\/[^/]+\/download$/)
  const href = await download.getAttribute('href')
  expect(href).toBeTruthy()
  await row.getByRole('button', { name: '删除' }).click()
  await expect.poll(
    () => requests.some(item => item.method === 'DELETE' && item.path === href!.replace('/download', '')),
  ).toBe(true)
  await expect(row).toHaveCount(0)
})

test('restore requires typing RESTORE, focuses confirmation and reports pre-restore copy', async ({ page }) => {
  const requests = await installMocks(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings/data')
  const panel = page.getByRole('region', { name: '自动备份' })
  const row = panel.getByRole('list', { name: '备份记录' })
    .getByRole('listitem').filter({ hasText: 'study-buddy-auto-20261215-0300.zip' })
  await row.getByRole('button', { name: '恢复' }).click()
  const dialog = page.getByRole('dialog', { name: '确认恢复备份' })
  await expect(dialog).toBeVisible()
  const input = dialog.getByLabel('输入 RESTORE 确认恢复')
  await expect(input).toBeFocused()
  const confirm = dialog.getByRole('button', { name: '确认恢复' })
  await expect(confirm).toBeDisabled()
  await input.fill('restore')
  await expect(confirm).toBeDisabled()
  await input.fill('RESTORE')
  await expect(confirm).toBeEnabled()
  await confirm.click()
  await expect.poll(
    () => requests.some(item => item.method === 'POST' && /\/restore$/.test(item.path)),
  ).toBe(true)
  const restoreRequest = requests.find(
    item => item.method === 'POST' && /\/restore$/.test(item.path),
  )
  expect(restoreRequest?.body).toEqual({ confirm: 'RESTORE' })
  await expect(dialog).toContainText('恢复完成')
  await expect(dialog).toContainText('study-buddy-pre-restore-20261215-1700.zip')
  await expect(dialog).toContainText('凭证需重新配置')
  await dialog.getByRole('button', { name: '关闭' }).click()
  await expect(dialog).toBeHidden()
  await expect(
    panel.getByRole('list', { name: '备份记录' })
      .getByRole('listitem').filter({ hasText: 'study-buddy-pre-restore-20261215-1700.zip' }),
  ).toBeVisible()
})

test('dashboard shows real failure badge and links to the backup page reason', async ({ page }) => {
  const requests = await installMocks(page, {
    dashboardBackup: {
      state: 'failed',
      label: '备份失败',
      href: '/settings/data',
      last_backup_at: '2026-12-15T03:00:04+08:00',
      last_status: 'failed',
      last_error: '磁盘剩余空间不足：需要 100 字节，剩余 10 字节',
      last_kind: 'scheduled',
      auto_enabled: true,
    },
  })
  await page.addInitScript(() => localStorage.setItem('study-buddy.libraryId', 'k1'))
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()
  const features = page.getByRole('region', { name: '功能状态' })
  await expect(features).toContainText('备份失败')
  await expect(features).toContainText('磁盘剩余空间不足')
  await expect(features).toContainText('待开发 · 阶段 25')
  const link = features.getByRole('link', { name: '查看失败原因' })
  await expect(link).toHaveAttribute('href', '/settings/data')
  await link.click()
  await expect(page).toHaveURL(/\/settings\/data$/)
  await expect(page.getByRole('heading', { name: '数据管理', level: 1 })).toBeVisible()
  const panel = page.getByRole('region', { name: '自动备份' })
  await expect(panel).toContainText('磁盘剩余空间不足')
  expect(requests.some(item => item.method === 'GET' && item.path === '/api/v1/backups/schedule')).toBe(true)
})
