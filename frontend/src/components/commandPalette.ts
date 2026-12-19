import { features } from '../router/features'

export const DEBOUNCE_MS = 300

const MEMBER_HIDDEN = new Set(['系统设置', '成员管理', '首启向导', '技能管理', '数据管理', '微信助手'])
const AUTH_PATHS = new Set(['/login', '/invite', '/password-reset'])

export interface PageCommand {
  title: string
  path: string
}

export interface PaletteDocument {
  id: string
  title: string
  kb_name?: string
}

export interface PaletteSnippet {
  id?: string
  document_id: string
  chunk_id: string
  title: string
  snippet?: string
  kb_name?: string
}

export interface PaletteRow {
  group: '页面' | '文档' | '知识片段'
  title: string
  subtitle: string
  href: string
  documentId: string
}

export interface PaletteResults {
  documents: PaletteDocument[]
  snippets: PaletteSnippet[]
  documentError: string
  snippetError: string
}

export interface ShortcutEvent {
  key: string
  ctrlKey: boolean
  metaKey: boolean
  shiftKey: boolean
  altKey: boolean
}

export interface PaletteKeyEvent {
  key: string
  isComposing?: boolean
}

export function pageCommands(role: string | undefined): PageCommand[] {
  return features.filter(feature => {
    if (!feature.ready || feature.path.includes(':') || AUTH_PATHS.has(feature.path)) return false
    if (role !== 'admin' && MEMBER_HIDDEN.has(feature.title)) return false
    return Boolean(feature.group) || (role === 'admin' && MEMBER_HIDDEN.has(feature.title))
  }).map(feature => ({ title: feature.title, path: feature.path }))
}

export function matchPages(commands: PageCommand[], query: string) {
  const needle = query.trim().toLowerCase()
  if (!needle) return commands
  return commands.filter(item => item.title.toLowerCase().includes(needle))
}

export function shortcutOpens(event: ShortcutEvent, path: string) {
  if (AUTH_PATHS.has(path) || event.shiftKey || event.altKey) return false
  return (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k'
}

export function paletteKey(event: PaletteKeyEvent) {
  if (event.isComposing || event.key === 'Process') return 'ignore'
  if (event.key === 'Escape') return 'close'
  if (event.key === 'ArrowUp') return 'up'
  if (event.key === 'ArrowDown') return 'down'
  if (event.key === 'Enter') return 'enter'
  if (event.key === 'Tab') return 'tab'
  return 'ignore'
}

export function stepSelection(index: number, delta: number, count: number) {
  if (count <= 0) return -1
  const start = index < 0 ? 0 : index
  return (start + delta + count) % count
}

export function stepGroup(items: { group: string }[], index: number) {
  if (!items.length) return -1
  const start = index < 0 ? 0 : index
  const current = index < 0 ? '' : items[index].group
  for (let offset = 1; offset <= items.length; offset += 1) {
    const next = (start + offset) % items.length
    if (items[next].group !== current) return next
  }
  return start
}

export function buildRows(
  pages: PageCommand[],
  documents: PaletteDocument[],
  snippets: PaletteSnippet[],
): PaletteRow[] {
  return [
    ...pages.map(item => ({
      group: '页面' as const,
      title: item.title,
      subtitle: '',
      href: item.path,
      documentId: '',
    })),
    ...documents.map(item => ({
      group: '文档' as const,
      title: item.title,
      subtitle: item.kb_name || '',
      href: `/reader/${item.id}`,
      documentId: item.id,
    })),
    ...snippets.map(item => ({
      group: '知识片段' as const,
      title: item.title,
      subtitle: item.snippet || '',
      href: `/reader/${item.document_id}?chunk=${encodeURIComponent(item.chunk_id)}`,
      documentId: item.document_id,
    })),
  ]
}

export function searchHref(query: string) {
  return `/search?q=${encodeURIComponent(query)}`
}

export function shellEscape(paletteOpen: boolean, menuOpen: boolean) {
  if (paletteOpen) return 'palette'
  if (menuOpen) return 'menu'
  return 'ignore'
}

export function createFocusMemory() {
  let previous: { focus: () => void } | null = null
  return {
    capture(current: { focus: () => void } | null) {
      previous = current
    },
    restore() {
      previous?.focus()
    },
  }
}

export async function confirmOpen(
  row: PaletteRow,
  allowed: boolean,
  load: (id: string) => Promise<unknown>,
) {
  if (row.group === '页面') return allowed ? { href: row.href } : { error: '没有操作权限' }
  try {
    await load(row.documentId)
    return { href: row.href }
  } catch {
    return { error: '资源不存在' }
  }
}

export function createPaletteSearch(
  request: (query: string, signal: AbortSignal) => Promise<PaletteResults>,
) {
  let timer: ReturnType<typeof setTimeout> | undefined
  let controller: AbortController | undefined
  let ticket = 0
  let closed = false
  const usable = (mine: number, signal: AbortSignal) => !closed && mine === ticket && !signal.aborted
  return {
    schedule(query: string, apply: (result: PaletteResults) => void) {
      closed = false
      clearTimeout(timer)
      controller?.abort()
      const mine = ++ticket
      timer = setTimeout(() => {
        if (closed || mine !== ticket) return
        const active = new AbortController()
        controller = active
        request(query, active.signal).then(result => {
          if (usable(mine, active.signal)) apply(result)
        }, () => {
          if (!usable(mine, active.signal)) return
          apply({
            documents: [],
            snippets: [],
            documentError: '文档标题暂时无法读取',
            snippetError: '知识片段暂时无法读取',
          })
        })
      }, DEBOUNCE_MS)
    },
    close() {
      closed = true
      clearTimeout(timer)
      controller?.abort()
      ticket += 1
    },
  }
}
