import { test, expect, type Page } from '@playwright/test'

const ok = (data: unknown) => ({ code: 0, message: 'ok', data })
const authStatus = (role: 'admin' | 'member' = 'admin') => ({
  code: 0, message: 'ok',
  data: {
    mode: 'local', authenticated: true,
    user: { id: 'u1', username: role === 'admin' ? 'admin' : '甲', role },
  },
})

const tree = () => ({
  id: 'root',
  name: '讲义.md',
  ref: {
    kind: 'document', document_id: 'd1', heading: '讲义.md', title: '讲义.md',
    available: true, version: 1, doc_type: 'md',
  },
  children: [{
    id: 'chapter',
    name: '第一章',
    ref: {
      kind: 'heading', document_id: 'd1', heading: '第一章', title: '讲义.md',
      available: true, version: 1, doc_type: 'md',
    },
    children: [{
      id: 'section',
      name: '第一节',
      ref: {
        kind: 'heading', document_id: 'd1', heading: '第一节', title: '讲义.md',
        available: true, version: 1, doc_type: 'md',
      },
      children: [{
        id: 'point', name: '核心要点', children: [],
        ref: { kind: 'point', document_id: 'd1', heading: '第一节', title: '讲义.md', available: true, version: 1, doc_type: 'md' },
      }],
    }, {
      id: 'pdf',
      name: '手册.pdf',
      ref: {
        kind: 'document', document_id: 'd2', heading: '手册.pdf', title: '手册.pdf',
        available: true, version: 1, doc_type: 'pdf',
      },
      children: [],
    }, {
      id: 'long',
      name: '这是一个非常长的节点标题用于检查截断和文字替代',
      children: [],
      ref: { kind: 'point', document_id: 'd1', heading: '第一章', title: '讲义.md', available: true, version: 1, doc_type: 'md' },
    }],
  }],
})

type MapPayload = ReturnType<typeof mapData> & {
  notice?: string
  write_back?: Record<string, unknown>
}

const mapData = (over: Record<string, unknown> = {}) => ({
  id: 'm1', owner_id: 'u1', kb_id: 'k1', title: '讲义.md', mode: 'single',
  tree: tree(),
  source_refs: [{ type: 'document', document_id: 'd1', title: '讲义.md', doc_type: 'md', version: 1 }],
  aliases: {},
  skill_id: 'builtin.mindmap', skill_version: '1.0.0',
  created_at: '2026-12-18T10:00:00Z', updated_at: '2026-12-18T10:00:00Z',
  ...over,
})

const summary = (over: Record<string, unknown> = {}) => ({
  id: 'm1', title: '讲义.md', kb_id: 'k1', mode: 'single', node_count: 7,
  created_at: '2026-12-18T10:00:00Z', updated_at: '2026-12-18T10:00:00Z', ...over,
})

async function mockBase(page: Page) {
  await page.route('**/api/v1/auth/status', route => route.fulfill({ json: authStatus() }))
  await page.route('**/api/v1/kb', route => route.fulfill({
    json: ok([{ id: 'k1', name: '共享库' }]),
  }))
  await page.route('**/api/v1/documents?*', route => route.fulfill({
    json: ok([
      { id: 'd1', title: '讲义.md', doc_type: 'md', status: 'indexed' },
      { id: 'd2', title: '手册.pdf', doc_type: 'pdf', status: 'indexed' },
    ]),
  }))
  await page.route('**/api/v1/folders?*', route => route.fulfill({
    json: ok({ folders: [], uncategorized_count: 0 }),
  }))
}

async function openSampleMap(page: Page, title = '讲义.md') {
  await page.goto('/mindmap')
  await expect(page.getByRole('heading', { name: '思维导图' })).toBeVisible()
  const saved = page.getByRole('region', { name: '已保存导图' })
  await saved.getByRole('button', { name: title }).click()
  await expect(page.getByRole('img', { name: /思维导图左右树状视图/ })).toBeVisible()
  await expect(page.getByRole('region', { name: '导图文字大纲' })).toContainText('核心要点')
}

test('mindmap page provides a LR tree, source panel with original link and 768 text alternative', async ({ page }) => {
  await mockBase(page)
  await page.route('**/api/v1/mindmap**', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (request.method() === 'GET' && url.pathname === '/api/v1/mindmap') {
      return route.fulfill({ json: ok([summary()]) })
    }
    if (request.method() === 'GET' && url.pathname === '/api/v1/mindmap/m1') {
      return route.fulfill({ json: ok(mapData()) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await openSampleMap(page)
  for (const name of ['导出 PNG', '导出 SVG', '导出 JSON', '导出 Markdown', '保存']) {
    await expect(page.getByRole('button', { name, exact: true })).toBeVisible()
  }
  const outline = page.getByRole('region', { name: '导图文字大纲' })
  await outline.getByRole('button', { name: '第一节' }).click()
  const panel = page.getByRole('complementary', { name: '来源信息' })
  await expect(panel).toContainText('来源：讲义.md')
  await expect(panel).toContainText('章节：第一节')
  await expect(panel).toContainText('来源可用')
  await expect(panel.getByRole('link', { name: '跳到原文' })).toHaveAttribute(
    'href', '/documents/d1/preview',
  )
  const mainBox = await page.locator('.mindmap-main').boundingBox()
  const panelBox = await panel.boundingBox()
  expect(mainBox).toBeTruthy()
  expect(panelBox).toBeTruthy()
  expect(panelBox!.x).toBeGreaterThan(mainBox!.x)

  await page.setViewportSize({ width: 768, height: 900 })
  await expect(panel).toBeVisible()
  await expect(outline).toContainText('这是一个非常长的节点标题用于检查截断和文字替代')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('node rename shows second confirmation with focused confirm and stores PDF aliases', async ({ page }) => {
  await mockBase(page)
  let current: MapPayload = mapData({
    tree: {
      id: 'root',
      name: '学习笔记',
      ref: {
        kind: 'note', note_id: 'n1', heading: '学习笔记', title: '学习笔记',
        available: true, version: 3, doc_type: 'note',
      },
      children: [{
        id: 'pdf',
        name: '手册.pdf',
        ref: {
          kind: 'document', document_id: 'd2', heading: '手册.pdf', title: '手册.pdf',
          available: true, version: 1, doc_type: 'pdf',
        },
        children: [],
      }, {
        id: 'point', name: '核心要点', children: [],
        ref: { kind: 'point', document_id: 'd1', heading: '章节', title: '讲义.md', available: true, version: 1, doc_type: 'md' },
      }],
    },
  })
  const renames: Record<string, unknown>[] = []
  await page.route('**/api/v1/mindmap**', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (request.method() === 'GET' && url.pathname === '/api/v1/mindmap') {
      return route.fulfill({ json: ok([summary({ title: '学习笔记' })]) })
    }
    if (request.method() === 'GET' && url.pathname === '/api/v1/mindmap/m1') {
      return route.fulfill({ json: ok(current) })
    }
    if (request.method() === 'POST' && url.pathname === '/api/v1/mindmap/m1/rename') {
      const body = request.postDataJSON() as Record<string, unknown>
      renames.push(body)
      const updated = JSON.parse(JSON.stringify(current)) as MapPayload
      const stack: Record<string, unknown>[] = [updated.tree as unknown as Record<string, unknown>]
      let target: Record<string, unknown> | undefined
      while (stack.length) {
        const item = stack.pop()!
        if (item.id === body.node_id) {
          target = item
          break
        }
        for (const child of (item.children as Record<string, unknown>[]) || []) stack.push(child)
      }
      if (target) {
        target.name = body.name
        if (body.write_back) {
          const ref = target.ref as Record<string, unknown>
          ref.heading = body.name
          ref.version = 4
        } else if ((target.ref as Record<string, unknown>)?.doc_type === 'pdf') {
          target.alias = true
          target.original_name = '手册.pdf'
          updated.aliases = { [String(body.node_id)]: { alias: String(body.name), original: '手册.pdf' } }
        }
      }
      current = {
        ...updated,
        notice: body.write_back ? '已回写原文标题，并需要重新入库' : (
          (body.node_id === 'pdf') ? '已作为别名保存' : '已保存导图改名'
        ),
        write_back: body.write_back
          ? { applied: true, kind: 'note', status: 'stale', version: 4 }
          : { applied: false, kind: body.node_id === 'pdf' ? 'pdf' : 'map', status: 'saved' },
      }
      return route.fulfill({ json: ok(current) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await openSampleMap(page, '学习笔记')
  const outline = page.getByRole('region', { name: '导图文字大纲' })
  await outline.getByRole('button', { name: '学习笔记' }).click()
  await page.getByRole('button', { name: '重命名节点' }).click()
  const dialog = page.getByRole('dialog', { name: '节点改名' })
  await expect(dialog).toBeVisible()
  await dialog.getByLabel('新名称').fill('新笔记标题')
  await dialog.getByLabel('同时更新文档标题').check()
  await dialog.getByRole('button', { name: '下一步' }).click()
  await expect(dialog.getByRole('alert')).toContainText('将修改原文标题，并需要重新入库，是否继续？')
  const confirm = dialog.getByRole('button', { name: '确认回写' })
  await expect(confirm).toBeFocused()
  await confirm.click()
  await expect(dialog).not.toBeVisible()
  expect(renames[0]).toEqual({
    node_id: 'root', name: '新笔记标题', write_back: true, base_version: 3,
  })
  await expect(page.getByText(/资料状态：待重新入库/)).toBeVisible()
  await expect(page.getByText('已回写原文标题，并需要重新入库')).toBeVisible()
  await expect(outline.getByRole('button', { name: '新笔记标题' })).toBeVisible()

  await outline.getByRole('button', { name: '手册.pdf' }).click()
  await page.getByRole('button', { name: '重命名节点' }).click()
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('源文件不做改写，已作为别名保存')
  await expect(dialog.getByLabel('同时更新文档标题')).toHaveCount(0)
  await dialog.getByLabel('新名称').fill('手册别名')
  await dialog.getByRole('button', { name: '保存改名' }).click()
  await expect(dialog).not.toBeVisible()
  expect(renames[1]).toMatchObject({ node_id: 'pdf', name: '手册别名', write_back: false })
  await expect(page.getByText('已作为别名保存', { exact: true })).toBeVisible()
  await expect(outline.getByRole('button', { name: '手册别名' })).toBeVisible()

  await outline.getByRole('button', { name: '核心要点' }).click()
  await page.getByRole('button', { name: '重命名节点' }).click()
  await expect(dialog).toContainText('该节点无对应原文标题')
  await expect(dialog.getByLabel('同时更新文档标题')).toHaveCount(0)
})

test('four exports download and exported JSON re-imports in order with save', async ({ page }) => {
  await mockBase(page)
  let current: MapPayload = mapData()
  const requests: { method: string; path: string; body?: unknown }[] = []
  let importedPayload: Record<string, unknown> | undefined
  await page.route('**/api/v1/mindmap**', route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace('/api/v1/mindmap', '') || '/'
    const body = request.postData() ? request.postDataJSON() : undefined
    requests.push({ method: request.method(), path, body })
    if (request.method() === 'GET' && path === '/') {
      return route.fulfill({ json: ok([summary()]) })
    }
    if (request.method() === 'GET' && path === '/m1') {
      return route.fulfill({ json: ok(current) })
    }
    if (request.method() === 'GET' && path === '/m1/export') {
      const format = url.searchParams.get('format')
      if (format === 'json') {
        return route.fulfill({
          contentType: 'application/json',
          body: JSON.stringify({
            format: 'study-buddy.mindmap', version: 1, title: current.title,
            mode: current.mode, kb_id: current.kb_id, source_refs: current.source_refs,
            aliases: current.aliases, tree: current.tree,
          }),
        })
      }
      return route.fulfill({
        contentType: 'text/markdown; charset=utf-8',
        body: '# 讲义.md\n- 第一章\n  - 第一节\n    - 核心要点\n',
      })
    }
    if (request.method() === 'POST' && path === '/import') {
      importedPayload = body as Record<string, unknown>
      current = mapData({
        id: 'm2', title: String((body as Record<string, unknown>).title || '讲义.md'),
        tree: (body as Record<string, unknown>).tree as ReturnType<typeof tree>,
      })
      return route.fulfill({ json: ok(current) })
    }
    if (request.method() === 'PATCH' && path === '/m1') {
      current = { ...current, title: String((body as Record<string, unknown>).title || current.title) }
      return route.fulfill({ json: ok(current) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await openSampleMap(page)

  await page.getByRole('button', { name: '折叠分支' }).click()
  await expect(page.getByRole('button', { name: '全部展开' })).toBeVisible()
  const pngPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 PNG', exact: true }).click()
  const png = await pngPromise
  expect(png.suggestedFilename()).toBe('讲义.md.png')

  const svgPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 SVG', exact: true }).click()
  const svg = await svgPromise
  expect(svg.suggestedFilename()).toBe('讲义.md.svg')
  const svgPath = await svg.path()
  if (!svgPath) throw new Error('SVG 下载不可读')
  const svgText = await import('node:fs/promises').then(fs => fs.readFile(svgPath, 'utf8'))
  expect(svgText).toContain('<svg')
  expect(svgText).toContain('核心要点')
  expect(svgText).toContain('这是一个非常长的节点标题')
  expect(svgText).toContain('文字替代')
  await page.getByRole('button', { name: '全部展开' }).click()

  const jsonPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 JSON', exact: true }).click()
  const jsonDownload = await jsonPromise
  expect(jsonDownload.suggestedFilename()).toBe('讲义.md.json')
  const jsonPath = await jsonDownload.path()
  if (!jsonPath) throw new Error('JSON 下载不可读')
  const jsonText = await import('node:fs/promises').then(fs => fs.readFile(jsonPath, 'utf8'))
  const exported = JSON.parse(jsonText)
  expect(exported.format).toBe('study-buddy.mindmap')
  expect(exported.tree.children[0].children[0].name).toBe('第一节')
  expect(exported.source_refs[0].document_id).toBe('d1')

  const mdPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 Markdown', exact: true }).click()
  const markdown = await mdPromise
  expect(markdown.suggestedFilename()).toBe('讲义.md.md')
  const mdPath = await markdown.path()
  if (!mdPath) throw new Error('Markdown 下载不可读')
  const mdText = await import('node:fs/promises').then(fs => fs.readFile(mdPath, 'utf8'))
  expect(mdText).toContain('# 讲义.md')
  expect(mdText).toContain('- 第一章')

  await page.locator('input[type=file]').setInputFiles({
    name: 'mindmap.json', mimeType: 'application/json', buffer: Buffer.from(jsonText),
  })
  await expect(page.getByText('已导入导图')).toBeVisible()
  expect(importedPayload?.title).toBe('讲义.md')
  expect((importedPayload?.tree as ReturnType<typeof tree>).children[0].children[0].name).toBe('第一节')
  expect(importedPayload?.kb_id).toBe('k1')
  const outline = page.getByRole('region', { name: '导图文字大纲' })
  await expect(outline.getByRole('button', { name: '讲义.md' })).toBeVisible()
  await expect(outline.getByRole('button', { name: '第一节' })).toBeVisible()
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText('已保存导图')).toBeVisible()
  expect(requests.some(item => item.method === 'PATCH' && item.path === '/m2')).toBeTruthy()
})

test('saved mindmap list supports rename and delete', async ({ page }) => {
  await mockBase(page)
  let maps = [summary()]
  await page.route('**/api/v1/mindmap**', route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (request.method() === 'GET' && path === '/api/v1/mindmap') {
      return route.fulfill({ json: ok(maps) })
    }
    if (request.method() === 'PATCH' && path === '/api/v1/mindmap/m1') {
      const body = request.postDataJSON() as Record<string, unknown>
      maps = maps.map(item => item.id === 'm1' ? { ...item, title: String(body.title) } : item)
      return route.fulfill({ json: ok(mapData({ title: String(body.title) })) })
    }
    if (request.method() === 'DELETE' && path === '/api/v1/mindmap/m1') {
      maps = []
      return route.fulfill({ json: ok(null) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.goto('/mindmap')
  const saved = page.getByRole('region', { name: '已保存导图' })
  await expect(saved.getByRole('button', { name: '讲义.md' })).toBeVisible()
  await saved.getByRole('button', { name: '重命名' }).click()
  await saved.getByLabel('导图标题').fill('新的导图标题')
  await saved.getByRole('button', { name: '保存标题' }).click()
  await expect(saved.getByRole('button', { name: '新的导图标题' })).toBeVisible()
  await saved.getByRole('button', { name: '删除' }).click()
  await expect(saved.getByText('暂无保存的导图')).toBeVisible()
})
