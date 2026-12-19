import { api } from './client'
import type { AttemptInProgress, QuestionOption, QuestionType, SourceRef } from './quiz'

export interface BankQuestion {
  id: string
  kb_id: string
  kb_ids: string[]
  owner_id?: string
  type: QuestionType
  stem: string
  options: QuestionOption[]
  difficulty?: number | null
  origin?: string | null
  tags: string[]
  source_refs: SourceRef[]
  created_at?: string
}

export interface BankQuestionDetail extends BankQuestion {
  answer: string
  explanation: string
  rubric: string[]
}

export interface BankList {
  items: BankQuestion[]
  total: number
  page: number
  page_size: number
  pages: number
}

export interface FilterParams {
  kb_id?: string
  type?: string
  difficulty?: string | number
  origin?: string
  q?: string
  page?: number | string
  page_size?: number | string
  [key: string]: string | number | undefined
}

export interface ImportRowError {
  field: string
  message: string
}

export interface ImportRowResult {
  row: number
  status: 'created' | 'duplicate' | 'error'
  id?: string
  key?: string | null
  errors: ImportRowError[]
}

export interface ImportResult {
  total: number
  imported: number
  duplicates: number
  failed: number
  created_ids: string[]
  results: ImportRowResult[]
}

export interface ImportPreviewRow {
  row: number
  type: string
  stem: string
  valid: boolean
}

export interface WrongItem {
  id: string
  question_id: string
  kb_id: string
  kb_ids: string[]
  wrong_count: number
  consecutive_correct: number
  status: 'active' | 'mastered' | 'removed'
  last_wrong_at?: string | null
  mastered_at?: string | null
  updated_at?: string | null
  type: QuestionType
  stem: string
  options: QuestionOption[]
  answer?: string
  explanation?: string
  rubric?: string[]
  difficulty?: number | null
  origin?: string | null
  tags: string[]
  source_refs: SourceRef[]
}

export interface WrongList {
  items: WrongItem[]
  total: number
  status: string
  mastery_threshold: number
}

export interface WrongStats {
  total: { answered: number; correct: number; accuracy: number }
  by_kb: { kb_id: string; name: string; answered: number; correct: number; accuracy: number }[]
  by_type: { type: string; answered: number; correct: number; accuracy: number }[]
  weak_tags: { tag: string; wrong_count: number; question_count: number }[]
  counts: { active: number; mastered: number; removed: number }
  mastery_threshold: number
}

const ORIGIN_LABELS: Record<string, string> = {
  generated: '生成',
  manual: '手动',
  imported: '导入',
}

const WRONG_STATUS_LABELS: Record<string, string> = {
  active: '未掌握',
  mastered: '已掌握',
  removed: '已剔除',
}

export function queryString(params: Record<string, string | number | undefined | null>) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    search.set(key, String(value))
  }
  const text = search.toString()
  return text ? '?' + text : ''
}

export function questionQuery(filters: FilterParams) {
  return queryString(filters)
}

export function originLabel(value?: string | null) {
  if (!value) return '—'
  return ORIGIN_LABELS[value] || value
}

export function wrongStatusLabel(value?: string | null) {
  if (!value) return '—'
  return WRONG_STATUS_LABELS[value] || value
}

export function formatAccuracy(value?: number | null) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Math.round(Number(value) * 100) + '%'
}

export function shortDate(value?: string | null) {
  if (!value) return '—'
  const text = String(value)
  const match = text.match(/^\d{4}-(\d{2}-\d{2})/)
  return match ? match[1] : text.slice(0, 10)
}

export function parseQuestionImport(text: string): { questions: unknown[] } {
  let data: unknown
  try {
    data = JSON.parse(text)
  } catch {
    throw new Error('题库文件不是有效的 JSON')
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    throw new Error('题库文件需要包含 questions 列表')
  }
  const questions = (data as { questions?: unknown }).questions
  if (!Array.isArray(questions)) {
    throw new Error('题库文件需要包含 questions 列表')
  }
  return { questions }
}

export function importPreview(questions: unknown[]) {
  const rows: ImportPreviewRow[] = questions.map((item, index) => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      return { row: index + 1, type: '—', stem: '格式无效', valid: false }
    }
    const record = item as Record<string, unknown>
    const stem = typeof record.stem === 'string' ? record.stem : '格式无效'
    const type = typeof record.type === 'string' ? record.type : '—'
    const valid = typeof record.stem === 'string' && Boolean(record.stem.trim())
      && typeof record.type === 'string' && Boolean(record.type)
    return { row: index + 1, type, stem, valid }
  })
  return { total: rows.length, rows }
}

export function listQuestions(filters: FilterParams) {
  return api<BankList>('/api/v1/questions' + questionQuery(filters))
}

export function readQuestion(id: string) {
  return api<BankQuestionDetail>('/api/v1/questions/' + encodeURIComponent(id))
}

export function createQuestion(body: Record<string, unknown>) {
  return api<BankQuestionDetail>('/api/v1/questions', 'POST', body)
}

export function updateQuestion(id: string, body: Record<string, unknown>) {
  return api<BankQuestionDetail>('/api/v1/questions/' + encodeURIComponent(id), 'PATCH', body)
}

export function deleteQuestion(id: string) {
  return api<null>('/api/v1/questions/' + encodeURIComponent(id), 'DELETE')
}

export function batchQuestions(body: Record<string, unknown>) {
  return api<{ action: string; updated: number; updated_ids: string[]; skipped: { id: string; reason: string }[] }>(
    '/api/v1/questions/batch', 'POST', body,
  )
}

export function importQuestions(body: Record<string, unknown>) {
  return api<ImportResult>('/api/v1/questions/import', 'POST', body)
}

export async function downloadQuestions(filters: FilterParams) {
  const response = await fetch(
    '/api/v1/questions/export' + questionQuery(filters),
    { credentials: 'same-origin', cache: 'no-store' },
  )
  if (!response.ok) {
    let message = '导出失败'
    try {
      const body = await response.json()
      if (body?.message) message = body.message
    } catch {
      /* 保留默认错误提示。 */
    }
    throw new Error(message)
  }
  return { blob: await response.blob(), filename: 'questions.json' }
}

export function listWrongBook(params: { kb_id?: string; status?: string; type?: string }) {
  return api<WrongList>('/api/v1/wrongbook' + queryString(params))
}

export function removeWrongItem(id: string) {
  return api<WrongItem>('/api/v1/wrongbook/' + encodeURIComponent(id) + '/remove', 'POST', {})
}

export function retryWrongBook(body: Record<string, unknown>) {
  return api<AttemptInProgress>('/api/v1/wrongbook/retry', 'POST', body)
}

export function retryWrongItem(id: string) {
  return api<AttemptInProgress>(
    '/api/v1/wrongbook/' + encodeURIComponent(id) + '/retry', 'POST', {},
  )
}

export function retryWrongQuestions(questionIds: string[]) {
  return retryWrongBook({ question_ids: questionIds })
}

export function wrongStats(kbId?: string) {
  return api<WrongStats>('/api/v1/wrongbook/stats' + queryString({ kb_id: kbId }))
}
