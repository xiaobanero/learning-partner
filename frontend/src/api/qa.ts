import { csrfHeaders } from './client'

export interface QaSource {
  document_id?: string
  chunk_id?: string
  title?: string
  url?: string
  excerpt?: string
  page_no?: number | null
  score?: number
  kb_id?: string
}

export interface QaMessage {
  id: string
  question: string
  answer: string
  mode: string
  status: string
  sources: QaSource[]
}

export interface QaSession {
  id: string
  title: string
  kb_id: string
  channel?: string
  wechat_user?: string | null
  messages: QaMessage[]
}

export function parseSseBlock(block: string): { event: string; data: Record<string, unknown> } | null {
  let event = 'message'
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data.push(line.slice(5).trim())
  }
  if (!data.length) return null
  return { event, data: JSON.parse(data.join('\n')) as Record<string, unknown> }
}

async function fail(response: Response): Promise<never> {
  let message = '无法连接服务，请稍后重试'
  try {
    const body = await response.json()
    if (body?.message) message = body.message
  } catch {
    message = '无法连接服务，请稍后重试'
  }
  throw new Error(message)
}

async function ok<T>(response: Response): Promise<T> {
  if (!response.ok) await fail(response)
  const body = await response.json()
  if (body.code !== 0) throw new Error(body.message || '请求失败')
  return body.data as T
}

export async function listSessions(kbId: string, channel?: string) {
  const query = new URLSearchParams({ kb_id: kbId })
  if (channel && channel !== 'all') query.set('channel', channel)
  const response = await fetch('/api/v1/qa/sessions?' + query.toString(), { cache: 'no-store' })
  return ok<QaSession[]>(response)
}

export async function createSession(kbId: string) {
  const response = await fetch('/api/v1/qa/sessions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ kb_id: kbId }),
  })
  return ok<QaSession>(response)
}

export function questionBody(
  question: string,
  documentId?: string,
  scope?: { folder_id?: string; tags?: string[] },
) {
  const body: { question: string; document_id?: string; folder_id?: string; tags?: string[] } = { question }
  if (documentId) body.document_id = documentId
  if (scope?.folder_id) body.folder_id = scope.folder_id
  if (scope?.tags?.length) body.tags = [...scope.tags]
  return body
}

export async function readSession(id: string) {
  const response = await fetch('/api/v1/qa/sessions/' + encodeURIComponent(id), { cache: 'no-store' })
  return ok<QaSession>(response)
}

async function readSse(response: Response, onEvent: (event: string, data: Record<string, unknown>) => void) {
  if (!response.ok || !response.body) return fail(response)
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let mark = buffer.indexOf('\n\n')
    while (mark >= 0) {
      const parsed = parseSseBlock(buffer.slice(0, mark))
      buffer = buffer.slice(mark + 2)
      if (parsed) onEvent(parsed.event, parsed.data)
      mark = buffer.indexOf('\n\n')
    }
  }
}

export async function streamMessage(
  sessionId: string, question: string, onEvent: (event: string, data: Record<string, unknown>) => void,
  documentId?: string, scope?: { folder_id?: string; tags?: string[] },
) {
  const response = await fetch(`/api/v1/qa/sessions/${sessionId}/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify(questionBody(question, documentId, scope)),
  })
  await readSse(response, onEvent)
}

export async function retryMessage(
  messageId: string, onEvent: (event: string, data: Record<string, unknown>) => void,
) {
  const response = await fetch(`/api/v1/qa/messages/${messageId}/retry`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: '{}',
  })
  await readSse(response, onEvent)
}

export async function stopMessage(messageId: string) {
  const response = await fetch(`/api/v1/qa/messages/${messageId}/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: '{}',
  })
  await ok(response)
}

export async function excerptMessage(
  messageId: string, body: { mode: string; text: string; note_id?: string; base_version?: number },
) {
  const response = await fetch(`/api/v1/qa/messages/${messageId}/excerpt`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify(body),
  })
  return ok<Record<string, unknown>>(response)
}

export interface QaCalibrationResult {
  fingerprint?: unknown[]
  validated?: boolean
  reason?: string
  semantics?: string
  sample_count?: number
  created_at?: string
  threshold?: number
}

export type QaCalibration = Partial<Record<'vector' | 'rerank', QaCalibrationResult>>

export async function runCalibration(kind: keyof QaCalibration, semantics: 'probability' | 'logits') {
  const response = await fetch('/api/v1/qa/calibration', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ kind, semantics, use_builtin: true }),
  })
  return ok<QaCalibrationResult>(response)
}

export async function readCalibration() {
  const response = await fetch('/api/v1/qa/calibration', { cache: 'no-store' })
  return ok<QaCalibration>(response)
}
