import { csrfHeaders } from './client'

export interface StudyDocument {
  id: string
  kb_id: string
  title: string
  visibility: string
  source_type: string
  doc_type: string
  status: string
  error: string | null
  warning: string | null
  size_bytes: number | null
  page_count: number | null
  created_at: string
  updated_at: string
  message?: string
}

export interface DocumentContent {
  title: string
  text: string
  locations: { page: number | null; section: string; text: string }[]
}

export interface ReaderBlock {
  chunk_id: string
  seq: number
  page: number | null
  section: string
  text: string
}

export interface ReaderDocument {
  id: string
  title: string
  version: number
  status: string
  kb_id: string
  page_count: number | null
  blocks: ReaderBlock[]
  download_url: string | null
  can_reingest: boolean
  location_notice: string | null
  folder: { id: string; name: string } | null
  tags: string[]
}

export const STATUS_LABEL: Record<string, string> = {
  pending: '排队中',
  parsing: '解析中',
  chunking: '切块中',
  embedding: '向量化中',
  indexed: '已索引',
  indexed_partial: '部分就绪',
  failed: '失败',
  stale: '内容已改，待重新入库',
}

const TYPES = [
  ['', '全部'],
  ['pdf', 'PDF'],
  ['docx', 'DOCX'],
  ['md', 'MD'],
  ['txt', 'TXT'],
  ['html', 'HTML'],
  ['csv', 'CSV'],
  ['xlsx', 'XLSX'],
  ['pptx', 'PPTX'],
  ['url', '网页'],
] as const

export const TYPE_OPTIONS = TYPES
export const STATUS_OPTIONS = [['', '全部'], ...Object.entries(STATUS_LABEL)] as const

async function read<T>(response: Response): Promise<{ message: string; data: T }> {
  const body = await response.json()
  if (!response.ok || body.code !== 0) throw new Error(body.message || '请求失败')
  return body
}

export interface DocumentGroup {
  id: string
  kb_id: string
  title: string
  visibility: string
  current_id: string | null
  usage_bytes: number
  versions: {
    id: string
    version: number
    is_current: boolean
    status: string
    size_bytes: number
    download_url: string | null
    pending?: boolean
  }[]
}

export async function listGroups(kbId: string) {
  return (await read<DocumentGroup[]>(await fetch(
    '/api/v1/doc-groups?kb_id=' + encodeURIComponent(kbId), { cache: 'no-store' },
  ))).data
}

export async function switchGroup(groupId: string, documentId: string) {
  return read<DocumentGroup>(await fetch(`/api/v1/doc-groups/${encodeURIComponent(groupId)}/switch`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ document_id: documentId }),
  }))
}

export async function trashDocument(id: string) {
  return read<{ id: string }>(await fetch(`/api/v1/documents/${encodeURIComponent(id)}/trash`, {
    method: 'POST', headers: csrfHeaders(),
  }))
}

export async function listDocuments(kbId: string, filters: {
  status?: string; type?: string; title?: string; folder?: string; tags?: string[]
}) {
  const query = new URLSearchParams({ kb_id: kbId })
  if (filters.status) query.set('status', filters.status)
  if (filters.type) query.set('type', filters.type)
  if (filters.title) query.set('title', filters.title)
  if (filters.folder) query.set('folder', filters.folder)
  for (const tag of filters.tags || []) query.append('tags', tag)
  return (await read<StudyDocument[]>(await fetch('/api/v1/documents?' + query, { cache: 'no-store' }))).data
}

export async function uploadDocuments(kbId: string, files: File[]) {
  const body = new FormData()
  for (const file of files) body.append('files', file)
  return read<StudyDocument[]>(await fetch(`/api/v1/kb/${encodeURIComponent(kbId)}/documents`, {
    method: 'POST', body, headers: csrfHeaders(),
  }))
}

export async function importUrl(kbId: string, url: string) {
  return read<StudyDocument>(await fetch(`/api/v1/kb/${encodeURIComponent(kbId)}/documents/url`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ url }),
  }))
}

export async function retryDocument(id: string) {
  return read<StudyDocument>(await fetch(`/api/v1/documents/${encodeURIComponent(id)}/retry`, {
    method: 'POST', headers: csrfHeaders(),
  }))
}

export async function retryDocuments(kbId: string, ids: string[]) {
  return read<StudyDocument[]>(await fetch(`/api/v1/kb/${encodeURIComponent(kbId)}/documents/retry`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ ids }),
  }))
}

export async function cancelDocument(id: string) {
  return read<StudyDocument>(await fetch(`/api/v1/documents/${encodeURIComponent(id)}/cancel`, {
    method: 'POST', headers: csrfHeaders(),
  }))
}

export async function loadReader(id: string, query: { chunk?: string; page?: string } = {}) {
  const params = new URLSearchParams()
  if (query.chunk) params.set('chunk', query.chunk)
  if (query.page) params.set('page', query.page)
  const suffix = params.size ? `?${params}` : ''
  return (await read<ReaderDocument>(await fetch(
    `/api/v1/documents/${encodeURIComponent(id)}/reader${suffix}`,
    { cache: 'no-store' },
  ))).data
}

export async function loadContent(id: string) {
  return (await read<DocumentContent>(await fetch(`/api/v1/documents/${encodeURIComponent(id)}/content`, {
    cache: 'no-store',
  }))).data
}

export async function reindexLibrary(id: string) {
  return read<{ kb_id: string; status: string }>(await fetch(`/api/v1/kb/${encodeURIComponent(id)}/reindex`, {
    method: 'POST', headers: csrfHeaders(),
  }))
}

export function formatSize(bytes: number | null) {
  if (!bytes) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} K`
  return `${(bytes / 1024 / 1024).toFixed(1)} M`
}
