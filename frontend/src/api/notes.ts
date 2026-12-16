import { csrfHeaders } from './client'

export class NoteRequestError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export interface NoteSummary {
  id: string
  title: string
}

export interface Note {
  id: string
  title: string
  kb_id: string
  markdown: string
  draft_version: number
  published_document_id: string | null
  published_content_hash: string | null
  ingest_status: '未入库' | '排队中' | '已完成' | '失败'
  parent: NoteSummary | null
  children: NoteSummary[]
}

async function read<T>(response: Response): Promise<{ message: string; data: T }> {
  let body: { code?: number; message?: string; data?: T }
  try {
    body = await response.json()
  } catch {
    throw new NoteRequestError(response.status, '无法连接服务，请稍后重试')
  }
  if (!response.ok || body.code !== 0) {
    throw new NoteRequestError(response.status, body.message || '请求失败')
  }
  return { message: body.message || 'ok', data: body.data as T }
}

export async function listNotes() {
  return (await read<Note[]>(await fetch('/api/v1/notes', { cache: 'no-store' }))).data
}

export async function createNote(input: {
  title: string
  markdown: string
  kb_id?: string
  parent_document_id?: string
}) {
  return (await read<Note>(await fetch('/api/v1/notes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify(input),
  }))).data
}

export async function loadNote(id: string) {
  return (await read<Note>(await fetch(`/api/v1/notes/${encodeURIComponent(id)}`, {
    cache: 'no-store',
  }))).data
}

export async function saveNote(id: string, input: { base_version: number; markdown: string; title: string }) {
  return (await read<Note>(await fetch(`/api/v1/notes/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify(input),
  }))).data
}

export async function ingestNote(id: string) {
  return read<Note>(await fetch(`/api/v1/notes/${encodeURIComponent(id)}/ingest`, {
    method: 'POST',
    headers: csrfHeaders(),
  }))
}

export async function deleteNote(id: string) {
  await read<null>(await fetch(`/api/v1/notes/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    headers: csrfHeaders(),
  }))
}

export async function uploadAttachment(id: string, file: File) {
  const body = new FormData()
  body.append('file', file)
  return (await read<{ url: string }>(await fetch(`/api/v1/notes/${encodeURIComponent(id)}/attachments`, {
    method: 'POST',
    headers: csrfHeaders(),
    body,
  }))).data
}

export async function downloadNote(id: string) {
  const response = await fetch(`/api/v1/notes/${encodeURIComponent(id)}/export`, { cache: 'no-store' })
  if (!response.ok) {
    const failed = await read<null>(response).catch((error: unknown) => {
      throw error
    })
    throw new NoteRequestError(response.status, failed.message)
  }
  const blob = await response.blob()
  const link = document.createElement('a')
  const quoted = /filename\*=UTF-8''([^;]+)/i.exec(response.headers.get('content-disposition') || '')
  link.href = URL.createObjectURL(blob)
  link.download = quoted ? decodeURIComponent(quoted[1]) : 'note.md'
  link.click()
  URL.revokeObjectURL(link.href)
}
