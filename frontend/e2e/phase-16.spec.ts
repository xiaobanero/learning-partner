import { test, expect, type Page } from '@playwright/test'

const authStatus = (role: 'admin' | 'member') => ({
  code: 0, message: 'ok',
  data: {
    mode: 'local', authenticated: true,
    user: { id: 'u1', username: role === 'admin' ? 'admin' : '甲', role },
  },
})
const baseNode = {
  id: 'shared:松柏', name: '松柏', type: '概念', description: '松柏说明', degree: 1,
  manual: false,
  sources: [{ document_id: 'd1', chunk_id: 'c1', title: '共享资料', page_no: 2 }],
}
const bamboo = {
  id: 'shared:竹', name: '竹', type: '术语', description: '竹说明', degree: 1,
  manual: false,
  sources: [{ document_id: 'd2', chunk_id: 'c2', title: '竹资料', page_no: 1 }],
}
const edge = {
  source: 'shared:松柏', target: 'shared:竹', description: '并称', weight: 3,
  manual: false,
  sources: [{ document_id: 'd1', chunk_id: 'c1', title: '共享资料', page_no: 2 }],
}
const emptyGraph = (over: Record<string, unknown> = {}) => ({
  nodes: [], edges: [], sampled: false, total_nodes: 0, revision: 0,
  can_undo: false, can_redo: false, ...over,
})
const emptyHistory = (over: Record<string, unknown> = {}) => ({
  kb_id: 'k1', revision: 0, cursor: 0, undo_steps: 0, redo_steps: 0, batches: [], ...over,
})

async function mockBase(page: Page, role: 'admin' | 'member' = 'admin') {
  await page.route('**/api/v1/auth/status', route => route.fulfill({ json: authStatus(role) }))
  await page.route('**/api/v1/kb', route => route.fulfill({
    json: { code: 0, message: 'ok', data: [{ id: 'k1', name: '共享库' }] },
  }))
}

test('graph page gives a library-scoped accessible entry', async ({ page }) => {
  await page.goto('/graph')
  await expect(page.getByRole('heading', { name: '知识图谱' })).toBeVisible()
  await expect(page.getByRole('button', { name: '导出 GraphML' })).toBeVisible()
  await expect(page.getByRole('button', { name: '导出 PNG' })).toBeVisible()
})

test('node evidence and GraphML export retain the readable source', async ({ page }) => {
  await mockBase(page, 'admin')
  await page.route('**/api/v1/graph/history?*', route => route.fulfill({
    json: { code: 0, message: 'ok', data: emptyHistory() },
  }))
  await page.route('**/api/v1/graph?*', route => route.fulfill({
    json: {
      code: 0, message: 'ok',
      data: emptyGraph({ nodes: [baseNode], edges: [], total_nodes: 1 }),
    },
  }))
  await page.route('**/api/v1/graph/export?*', route => route.fulfill({
    contentType: 'application/graphml+xml',
    body: '<graphml><node>松柏说明 共享资料</node></graphml>',
  }))
  await page.route('**/api/v1/documents/d1/content', route => route.fulfill({
    json: {
      code: 0, message: 'ok',
      data: {
        title: '共享资料', text: '松柏说明',
        locations: [{ page: 2, section: '', text: '松柏说明' }],
      },
    },
  }))
  await page.goto('/graph')
  await page.getByRole('button', { name: /松柏 · 概念/ }).click()
  const drawer = page.getByRole('complementary', { name: '节点证据' })
  await expect(drawer).toContainText('松柏说明')
  await expect(drawer).toContainText('类型')
  await expect(drawer).toContainText('度数')
  await expect(drawer.getByRole('link', { name: /共享资料/ })).toHaveAttribute(
    'href', /documents\/d1\/preview/,
  )
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 GraphML' }).click()
  const download = await downloadPromise
  const path = await download.path()
  if (!path) throw new Error('下载文件不可读')
  const contents = await import('node:fs/promises').then(fs => fs.readFile(path, 'utf8'))
  expect(contents).toContain('松柏说明')
  expect(contents).toContain('共享资料')
  expect(contents).not.toContain('乙的个人证据')
  await drawer.getByRole('link', { name: /共享资料/ }).click()
  await expect(page).toHaveURL(/\/documents\/d1\/preview\?page=2&chunk=c1/)
  await expect(page.getByText('松柏说明')).toBeVisible()
})

test('sampling prompt, keyboard node summary, PNG export and 768 layout work', async ({ page }) => {
  await mockBase(page, 'admin')
  await page.route('**/api/v1/graph/history?*', route => route.fulfill({
    json: { code: 0, message: 'ok', data: emptyHistory() },
  }))
  await page.route('**/api/v1/graph?*', route => route.fulfill({
    json: {
      code: 0, message: 'ok',
      data: emptyGraph({
        nodes: [baseNode, bamboo], edges: [edge], sampled: true,
        total_nodes: 801, revision: 2,
      }),
    },
  }))
  await page.goto('/graph')
  await expect(page.getByText(/已启用抽样/)).toBeVisible()
  await expect(page.getByText(/已显示 2 节点/)).toBeVisible()
  await expect(page.getByRole('img', { name: /知识图谱力导向视图/ })).toBeVisible()
  const summary = page.getByRole('region', { name: '节点摘要' })
  const nodeButton = summary.getByRole('button', { name: /松柏 · 概念/ })
  await nodeButton.focus()
  await page.keyboard.press('Enter')
  const drawer = page.getByRole('complementary', { name: '节点证据' })
  await expect(drawer.getByRole('heading', { name: '松柏' })).toBeVisible()
  await expect(drawer).toContainText('关联实体')
  await expect(drawer.getByText('竹')).toBeVisible()
  const pngPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 PNG' }).click()
  const png = await pngPromise
  expect(png.suggestedFilename()).toBe('knowledge-graph.png')
  await page.setViewportSize({ width: 768, height: 900 })
  await expect(drawer).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('admin edits confirm, undo redo by keyboard, and stale revisions prompt refresh', async ({ page }) => {
  await mockBase(page, 'admin')
  let current = emptyGraph({
    nodes: [baseNode, bamboo], edges: [edge], total_nodes: 2,
  })
  let history = emptyHistory()
  let failUndo = false
  await page.route('**/api/v1/graph/history?*', route => route.fulfill({
    json: { code: 0, message: 'ok', data: history },
  }))
  await page.route('**/api/v1/graph/preview', route => route.fulfill({
    json: {
      code: 0, message: 'ok',
      data: {
        affected_nodes: [baseNode], affected_edges: [], conflict: false,
        subsequent_batches: [],
      },
    },
  }))
  await page.route('**/api/v1/graph/edits', route => {
    const body = route.request().postDataJSON() as Record<string, unknown>
    if (body.action === 'rename') {
      const renamed = { ...baseNode, id: 'shared:新名称', name: '新名称', manual: true }
      current = emptyGraph({
        nodes: [renamed, bamboo], edges: [edge], total_nodes: 2, revision: 1,
        can_undo: true, can_redo: false,
      })
      history = emptyHistory({
        revision: 1, cursor: 1, undo_steps: 1,
        batches: [{
          seq: 1, op: 'rename', action: 'rename', summary: '重命名节点：新名称',
          applied: true, time: '2026-12-18T10:00:00+08:00',
        }],
      })
    }
    return route.fulfill({ json: { code: 0, message: 'ok', data: current } })
  })
  await page.route('**/api/v1/graph/undo', route => {
    if (failUndo) {
      return route.fulfill({
        status: 409,
        json: { code: 2009, message: '图谱已更新，请刷新后重试', data: null },
      })
    }
    current = emptyGraph({
      nodes: [baseNode, bamboo], edges: [edge], total_nodes: 2, revision: 2,
      can_undo: false, can_redo: true,
    })
    history = emptyHistory({
      revision: 2, cursor: 0, undo_steps: 0, redo_steps: 1,
      batches: [{
        seq: 1, op: 'rename', action: 'rename', summary: '重命名节点：新名称',
        applied: false, time: '2026-12-18T10:00:00+08:00',
      }],
    })
    return route.fulfill({ json: { code: 0, message: 'ok', data: current } })
  })
  await page.route('**/api/v1/graph/redo', route => {
    current = emptyGraph({
      nodes: [{ ...baseNode, id: 'shared:新名称', name: '新名称', manual: true }, bamboo],
      edges: [edge], total_nodes: 2, revision: 3, can_undo: true, can_redo: false,
    })
    history = emptyHistory({
      revision: 3, cursor: 1, undo_steps: 1,
      batches: [{
        seq: 1, op: 'rename', action: 'rename', summary: '重命名节点：新名称',
        applied: true, time: '2026-12-18T10:00:00+08:00',
      }],
    })
    return route.fulfill({ json: { code: 0, message: 'ok', data: current } })
  })
  await page.route('**/api/v1/graph?*', route => route.fulfill({
    json: { code: 0, message: 'ok', data: current },
  }))
  await page.goto('/graph')
  const undoButton = page.getByRole('button', { name: /撤销/ })
  const redoButton = page.getByRole('button', { name: /重做/ })
  await expect(undoButton).toBeDisabled()
  await expect(redoButton).toBeDisabled()
  await page.getByRole('button', { name: /松柏 · 概念/ }).click()
  await page.getByRole('button', { name: '重命名' }).click()
  const dialog = page.getByRole('dialog', { name: /重命名/ })
  await expect(dialog).toBeVisible()
  await dialog.getByLabel('新名称').fill('新名称')
  await dialog.getByRole('button', { name: '预览影响' }).click()
  await expect(dialog).toContainText('将影响 1 个节点')
  await dialog.getByRole('button', { name: '确认执行' }).click()
  await expect(page.getByRole('button', { name: /新名称 · 概念/ })).toBeVisible()
  await expect(page.getByText(/可撤销 1 步/)).toBeVisible()
  await expect(page.getByText(/重命名节点：新名称/)).toBeVisible()
  await expect(undoButton).toBeEnabled()
  await page.getByRole('button', { name: /新名称 · 概念/ }).click()
  await page.getByRole('button', { name: '删除节点' }).click()
  const deleteDialog = page.getByRole('dialog', { name: /删除节点/ })
  await expect(deleteDialog).toContainText('仅影响图谱，不影响原始文档')
  await deleteDialog.getByRole('button', { name: '取消' }).click()
  await page.keyboard.press('Control+z')
  await expect(page.getByRole('button', { name: /松柏 · 概念/ })).toBeVisible()
  await expect(undoButton).toBeDisabled()
  await expect(redoButton).toBeEnabled()
  await expect(page.getByText('已撤销上一步')).toBeVisible()
  await page.keyboard.press('Control+Shift+z')
  await expect(page.getByRole('button', { name: /新名称 · 概念/ })).toBeVisible()
  await expect(redoButton).toBeDisabled()
  failUndo = true
  await undoButton.click()
  await expect(page.getByRole('alert')).toContainText('刷新后重试')
  await page.getByRole('button', { name: '刷新图谱' }).click()
  await expect(page.getByRole('button', { name: /新名称 · 概念/ })).toBeVisible()
})

test('members read shared graph and export without admin editing controls', async ({ page }) => {
  await mockBase(page, 'member')
  await page.route('**/api/v1/graph/history?*', route => route.fulfill({
    json: { code: 0, message: 'ok', data: emptyHistory() },
  }))
  await page.route('**/api/v1/graph?*', route => route.fulfill({
    json: {
      code: 0, message: 'ok',
      data: emptyGraph({ nodes: [baseNode], edges: [], total_nodes: 1 }),
    },
  }))
  await page.goto('/graph')
  await expect(page.getByRole('button', { name: /松柏 · 概念/ })).toBeVisible()
  await expect(page.getByRole('button', { name: '导出 GraphML' })).toBeVisible()
  await expect(page.getByRole('button', { name: '重命名' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /撤销/ })).toHaveCount(0)
  await page.keyboard.press('Control+z')
  await expect(page.getByRole('button', { name: /松柏 · 概念/ })).toBeVisible()
})
