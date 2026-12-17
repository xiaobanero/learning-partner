import { expect, test } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18744' })

function crc32(data: Buffer) {
  let crc = ~0
  for (const byte of data) {
    crc ^= byte
    for (let bit = 0; bit < 8; bit += 1) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0)
  }
  return (~crc) >>> 0
}

function zipStore(files: Record<string, string>) {
  const u16 = (value: number) => {
    const bytes = Buffer.alloc(2)
    bytes.writeUInt16LE(value)
    return bytes
  }
  const u32 = (value: number) => {
    const bytes = Buffer.alloc(4)
    bytes.writeUInt32LE(value)
    return bytes
  }
  const locals: Buffer[] = []
  const centrals: Buffer[] = []
  let offset = 0
  for (const [name, text] of Object.entries(files)) {
    const data = Buffer.from(text)
    const filename = Buffer.from(name)
    const crc = crc32(data)
    const local = Buffer.concat([
      u32(0x04034b50), u16(20), u16(0), u16(0), u16(0), u16(0), u32(crc),
      u32(data.length), u32(data.length), u16(filename.length), u16(0), filename, data,
    ])
    centrals.push(Buffer.concat([
      u32(0x02014b50), u16(20), u16(20), u16(0), u16(0), u16(0), u16(0), u32(crc),
      u32(data.length), u32(data.length), u16(filename.length), u16(0), u16(0), u16(0),
      u16(0), u32(0), u32(offset), filename,
    ]))
    locals.push(local)
    offset += local.length
  }
  const directory = Buffer.concat(centrals)
  const end = Buffer.concat([
    u32(0x06054b50), u16(0), u16(0), u16(centrals.length), u16(centrals.length),
    u32(directory.length), u32(offset), u16(0),
  ])
  return Buffer.concat([...locals, directory, end])
}

function skillZip(body: string, id = 'builtin.explain', name = '导入讲解', version = '2.0.0') {
  const text = [
    '---', `id: ${id}`, `name: ${name}`, `version: ${version}`,
    'description: 导入后的讲解格式', 'when_to_use: 深度讲解', 'output_format: markdown',
    '---', body, '',
  ].join('\n')
  return zipStore({ 'SKILL.md': text })
}

test('skill import preview, dry-run, disable, and builtin restore', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/skills')
  await expect(page.getByRole('heading', { name: '技能' })).toBeVisible()
  await expect(page.getByText('内置', { exact: true })).toHaveCount(4)
  await expect(page.locator('main aside')).toHaveCount(0)
  const explain = page.getByRole('article', { name: '深度讲解' })
  await expect(explain.getByRole('button', { name: '另存为导入版' })).toBeVisible()
  await explain.getByRole('button', { name: '详情' }).click()
  const detail = page.getByRole('region', { name: '技能详情' })
  await expect(detail).toContainText('五段式深度讲解')
  await expect(detail.locator('b')).toHaveCount(0)
  await page.getByRole('textbox', { name: '样例输入' }).fill('事件循环')
  await explain.getByRole('button', { name: '试运行' }).click()
  await expect(page.getByLabel('试运行结果')).toContainText('五段式深度讲解')

  const imported = '<b>不应加粗</b>\n```js\nconsole.log(1)\n```\n导入版先写结论'
  await page.getByLabel('导入技能 zip').setInputFiles({
    name: 'explain.zip', mimeType: 'application/zip', buffer: skillZip(imported),
  })
  await page.getByRole('button', { name: '预检' }).click()
  await expect(page.getByRole('status')).toContainText('将覆盖 builtin.explain')
  await page.getByRole('button', { name: '确认导入' }).click()
  const copy = page.getByRole('article', { name: '导入讲解' })
  await expect(copy.getByText('导入覆盖', { exact: true })).toBeVisible()
  await expect(copy.getByRole('button', { name: '编辑' })).toBeVisible()
  await copy.getByRole('button', { name: '详情' }).click()
  await expect(detail).toContainText('<b>不应加粗</b>')
  await expect(detail).toContainText('console.log(1)')
  await expect(detail.locator('b')).toHaveCount(0)
  await copy.getByRole('button', { name: '试运行' }).click()
  await expect(page.getByLabel('试运行结果')).toContainText('导入版先写结论')

  await copy.getByRole('switch', { name: '启用 导入讲解' }).click()
  await expect(copy.getByRole('switch', { name: '启用 导入讲解' })).toHaveAttribute('aria-checked', 'false')
  await explain.getByRole('button', { name: '试运行' }).click()
  await expect(page.getByLabel('试运行结果')).toContainText('五段式深度讲解')
  await expect(page.getByLabel('试运行结果')).not.toContainText('导入版先写结论')

  await page.getByLabel('导入技能 zip').setInputFiles({
    name: 'bad.zip', mimeType: 'application/zip',
    buffer: zipStore({ '../evil.txt': 'secret', 'SKILL.md': '没有头\n' }),
  })
  await page.getByRole('button', { name: '预检' }).click()
  await expect(page.getByRole('alert').first()).toContainText('越界路径')
  await explain.getByRole('button', { name: '试运行' }).click()
  await expect(page.getByLabel('试运行结果')).toContainText('五段式深度讲解')

  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/skills')
  await expect(page.getByRole('heading', { name: '技能' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})
