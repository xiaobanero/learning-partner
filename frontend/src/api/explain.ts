import { csrfHeaders } from './client'
import { parseSseBlock } from './qa'

export const LEVELS = ['入门', '进阶', '专家'] as const
export type ExplainLevel = (typeof LEVELS)[number]
export type ExplainTarget = 'selection' | 'document' | 'chunk'

export interface ExplainSource {
  document_id?: string
  chunk_id?: string
  title?: string
  section?: string
  excerpt?: string
}

export interface ExplainScope {
  target: ExplainTarget
  document_id: string
  chunk_id?: string | null
  level: ExplainLevel
  text?: string | null
}

export interface ExplainSection {
  heading: string
  text: string
}

export interface ExplainState {
  level: ExplainLevel
  generating: boolean
  error: string
  retryable: boolean
  sections: ExplainSection[]
  followups: string[]
  sources: ExplainSource[]
  skillLabel: string
  id: string
  kbId: string
  scope: ExplainScope | null
}

export function emptyExplain(level: ExplainLevel = '进阶'): ExplainState {
  return {
    level, generating: false, error: '', retryable: false, sections: [],
    followups: [], sources: [], skillLabel: '', id: '', kbId: '', scope: null,
  }
}

export function explainHref(documentId: string, chunkId?: string) {
  if (chunkId) {
    return `/explain?document_id=${encodeURIComponent(documentId)}&chunk_id=${encodeURIComponent(chunkId)}&target=chunk`
  }
  return `/explain?document_id=${encodeURIComponent(documentId)}&target=document`
}

export function explainBody(scope: ExplainScope) {
  const body: Record<string, string> = {
    target: scope.target,
    document_id: scope.document_id,
    level: scope.level,
  }
  if (scope.target === 'chunk' && scope.chunk_id) body.chunk_id = scope.chunk_id
  if (scope.target === 'selection' && scope.text) body.text = scope.text
  return body
}

export function followupHref(kbId: string, documentId: string, question = '') {
  const params = new URLSearchParams({ kb_id: kbId, document_id: documentId })
  if (question) params.set('q', question)
  return '/qa?' + params.toString()
}

export function reduceExplain(state: ExplainState, event: string, data: Record<string, unknown>): ExplainState {
  if (event === 'error') {
    const scope = data.scope && typeof data.scope === 'object' ? data.scope as ExplainScope : state.scope
    return {
      ...state,
      generating: false,
      error: String(data.message || '讲解不完整，请重试'),
      retryable: data.retryable !== false,
      scope,
    }
  }
  if (event === 'meta') {
    const skillId = String(data.skill_id || '')
    const version = String(data.skill_version || '')
    return {
      ...state,
      id: String(data.id || state.id),
      kbId: String(data.kb_id || state.kbId || ''),
      skillLabel: `${skillId} ${version}`.trim(),
    }
  }
  if (event === 'delta') {
    const heading = String(data.section || '').replace(/^##\s*/, '')
    const text = String(data.text || '')
    const sections = [...state.sections.filter(item => item.heading !== heading), { heading, text }]
    return { ...state, sections }
  }
  if (event === 'sources') {
    return { ...state, sources: Array.isArray(data.sources) ? data.sources as ExplainSource[] : [] }
  }
  if (event === 'done') {
    return {
      ...state,
      generating: false,
      id: String(data.id || state.id),
      kbId: String(data.kb_id || state.kbId || ''),
      followups: Array.isArray(data.followups) ? data.followups.map(item => String(item)) : state.followups,
    }
  }
  return state
}

async function readSse(response: Response, onEvent: (event: string, data: Record<string, unknown>) => void) {
  if (!response.ok || !response.body) {
    let message = '无法连接服务，请稍后重试'
    try {
      const body = await response.json()
      if (body?.message) message = body.message
    } catch {
      message = '无法连接服务，请稍后重试'
    }
    throw new Error(message)
  }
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

export async function streamExplain(
  scope: ExplainScope,
  onEvent: (event: string, data: Record<string, unknown>) => void,
) {
  const response = await fetch('/api/v1/explain', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify(explainBody(scope)),
  })
  await readSse(response, onEvent)
}

export async function saveExplainNote(id: string) {
  const response = await fetch(`/api/v1/explain/${encodeURIComponent(id)}/save-note`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: '{}',
  })
  if (!response.ok) {
    let message = '无法保存笔记'
    try {
      const body = await response.json()
      if (body?.message) message = body.message
    } catch {
      message = '无法保存笔记'
    }
    throw new Error(message)
  }
  const body = await response.json()
  if (body.code !== 0) throw new Error(body.message || '无法保存笔记')
  return body.data as { id: string; title: string }
}
