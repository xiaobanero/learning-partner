import { chartColors, type ChartColors } from '../stores/theme'

export interface MindmapRef {
  kind?: string
  document_id?: string
  note_id?: string
  heading?: string
  title?: string
  available?: boolean
  version?: number
  doc_type?: string
  chunk_id?: string
  page_no?: number | null
}

export interface MindmapNode {
  id: string
  name: string
  children: MindmapNode[]
  ref?: MindmapRef | null
  alias?: boolean
  original_name?: string
}

export interface MindmapSource {
  kind?: string
  document_id?: string | null
  note_id?: string | null
  title?: string
  available?: boolean
  version?: number | null
  doc_type?: string | null
}

export interface MindmapWritebackResult {
  applied: boolean
  kind?: string
  status?: string
  version?: number
}

export interface MindmapData {
  id: string
  owner_id?: string
  kb_id: string
  title: string
  mode: 'single' | 'multi'
  tree: MindmapNode
  source_refs: unknown[]
  aliases: Record<string, { alias: string; original: string }>
  sources?: MindmapSource[]
  skill_id?: string | null
  skill_version?: string | null
  created_at?: string
  updated_at?: string
  notice?: string
  write_back?: MindmapWritebackResult
}

export interface MindmapSummary {
  id: string
  title: string
  kb_id: string
  mode: string
  source_refs?: unknown[]
  node_count: number
  created_at: string
  updated_at: string
}

export interface MindmapExport {
  format: 'study-buddy.mindmap'
  version: number
  title: string
  mode: string
  kb_id: string
  source_refs: unknown[]
  aliases: Record<string, { alias: string; original: string }>
  tree: MindmapNode
}

export interface ImportedMindmap {
  title: string
  mode?: string
  kb_id?: string
  tree: MindmapNode
  source_refs?: unknown[]
  aliases?: Record<string, { alias: string; original: string }>
  [key: string]: unknown
}

export interface EchartsTreeNode {
  id: string
  name: string
  fullName: string
  itemStyle: { borderColor: string; borderWidth: number }
  label?: undefined
  children?: EchartsTreeNode[]
}

export interface WritebackState {
  mode: 'supported' | 'alias' | 'point' | 'unsupported'
  canCheckbox: boolean
  hint: string
}

export const MAX_IMPORT_CHARS = 512 * 1024

export function flattenNodes(tree: MindmapNode, depth = 0, found: { node: MindmapNode; depth: number }[] = []) {
  found.push({ node: tree, depth })
  for (const child of tree.children || []) flattenNodes(child, depth + 1, found)
  return found
}

export function findNode(tree: MindmapNode, id: string): MindmapNode | null {
  if (tree.id === id) return tree
  for (const child of tree.children || []) {
    const found = findNode(child, id)
    if (found) return found
  }
  return null
}

export function renameNode(tree: MindmapNode, id: string, name: string): MindmapNode {
  const copy = JSON.parse(JSON.stringify(tree)) as MindmapNode
  const target = findNode(copy, id)
  if (target) target.name = name
  return copy
}

export function truncateLabel(name: string, limit = 12) {
  const chars = [...String(name || '')]
  if (chars.length <= limit) return chars.join('')
  return chars.slice(0, Math.max(1, limit - 1)).join('') + '…'
}

export function writebackState(node: MindmapNode): WritebackState {
  const ref = node.ref
  if (!ref || !ref.heading || ref.kind === 'point') {
    return { mode: 'point', canCheckbox: false, hint: '该节点无对应原文标题' }
  }
  const docType = ref.doc_type || ''
  if (docType === 'pdf' || docType === 'docx') {
    return { mode: 'alias', canCheckbox: false, hint: '源文件不做改写，已作为别名保存' }
  }
  if (ref.note_id || docType === 'note' || docType === 'md') {
    return { mode: 'supported', canCheckbox: true, hint: '可同时更新文档标题，回写后需要重新入库' }
  }
  if (ref.document_id && !docType) {
    return { mode: 'supported', canCheckbox: true, hint: '可同时更新文档标题，回写后需要重新入库' }
  }
  return { mode: 'unsupported', canCheckbox: false, hint: '该类型资料不支持回写' }
}

export function nodeSourceHref(ref?: MindmapRef | null) {
  if (!ref) return ''
  if (ref.note_id) return `/notes/${encodeURIComponent(ref.note_id)}`
  if (!ref.document_id) return ''
  const params = new URLSearchParams()
  if (ref.page_no) params.set('page', String(ref.page_no))
  if (ref.chunk_id) params.set('chunk', ref.chunk_id)
  const query = params.size ? '?' + params.toString() : ''
  return `/documents/${encodeURIComponent(ref.document_id)}/preview${query}`
}

export function toMarkdownOutline(tree: MindmapNode) {
  const lines = [`# ${tree.name}`]
  const visit = (node: MindmapNode, depth: number) => {
    for (const child of node.children || []) {
      lines.push('  '.repeat(depth) + `- ${child.name}`)
      visit(child, depth + 1)
    }
  }
  visit(tree, 0)
  return lines.join('\n') + '\n'
}

export function toExportJson(data: MindmapData): MindmapExport {
  return {
    format: 'study-buddy.mindmap',
    version: 1,
    title: data.title,
    mode: data.mode,
    kb_id: data.kb_id,
    source_refs: JSON.parse(JSON.stringify(data.source_refs || [])),
    aliases: JSON.parse(JSON.stringify(data.aliases || {})),
    tree: JSON.parse(JSON.stringify(data.tree)),
  }
}

export function parseImportJson(text: string): ImportedMindmap {
  if (text.length > MAX_IMPORT_CHARS) throw new Error('导入文件超过大小限制')
  let value: unknown
  try {
    value = JSON.parse(text)
  } catch {
    throw new Error('导图的 JSON 文件无效')
  }
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error('导图的 JSON 文件无效')
  }
  const record = value as Record<string, unknown>
  const candidate = record.tree && typeof record.tree === 'object' ? record.tree : record
  const tree = candidate as Record<string, unknown>
  if (typeof tree.name !== 'string' || !tree.name.trim() || (tree.children !== undefined && !Array.isArray(tree.children))) {
    throw new Error('导图的 JSON 文件无效')
  }
  const title = typeof record.title === 'string' && record.title.trim() ? record.title : tree.name
  return { ...record, title, tree: tree as unknown as MindmapNode }
}

export function toEchartsNode(
  node: MindmapNode,
  selected?: string,
  colors: ChartColors = chartColors('light'),
): EchartsTreeNode {
  const active = selected === node.id
  const result: EchartsTreeNode = {
    id: node.id,
    name: node.name,
    fullName: node.name,
    itemStyle: {
      borderColor: active ? colors.selectedBorder : colors.nodeBorder,
      borderWidth: active ? 3 : 1,
    },
  }
  if (node.children && node.children.length) {
    result.children = node.children.map(child => toEchartsNode(child, selected, colors))
  }
  return result
}
