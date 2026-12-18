import { api } from './client'

export type QuestionType = 'single' | 'multiple' | 'judge' | 'blank' | 'short'
export type ExamScope = 'library' | 'documents' | 'chapters' | 'wrong_book'
export type AnswerMode = 'single' | 'list'

export const TYPE_ORDER: QuestionType[] = ['single', 'multiple', 'judge', 'blank', 'short']
export const TYPE_LABELS: Record<QuestionType, string> = {
  single: '单选',
  multiple: '多选',
  judge: '判断',
  blank: '填空',
  short: '简答',
}

export interface QuestionOption {
  key: string
  text: string
}

export interface ExamConfig {
  kb_ids?: string[]
  scope?: ExamScope
  folder_ids?: string[]
  tags?: string[]
  document_ids?: string[]
  chapters?: { document_id: string; section: string }[]
  chunk_ids?: string[]
  counts?: Partial<Record<QuestionType, number>>
  difficulty_min?: number
  difficulty_max?: number
  include_explanation?: boolean
  duration_s?: number | null
  mode?: AnswerMode
}

export interface ExamQuestion {
  id?: string
  question_id?: string
  seq: number
  score: number
  type: QuestionType
  stem: string
  options: QuestionOption[]
  difficulty?: number | null
}

export interface AttemptSummary {
  id: string
  status: 'in_progress' | 'submitted'
  started_at?: string
  submitted_at?: string | null
  finished_at?: string | null
  score?: number | null
  max_score?: number | null
  duration_s?: number | null
}

export interface ExamSummary {
  id: string
  title: string
  kb_id: string
  kb_ids?: string[]
  include_explanation?: boolean
  total_questions?: number
  config?: ExamConfig
  skill_id?: string | null
  skill_version?: string | null
  skill_source?: string | null
  skill_badge?: string | null
  created_at?: string
  attempts?: AttemptSummary[]
  latest_attempt?: AttemptSummary | null
}

export interface ExamDetail extends ExamSummary {
  owner_id?: string
  questions: ExamQuestion[]
}

export interface SourceRef {
  document_id?: string
  chunk_id?: string
  kb_id?: string
  title?: string
  section?: string
  snippet?: string
}

export interface RubricItem {
  point: string
  met: boolean
  reason?: string
}

export interface ResultQuestion extends Omit<ExamQuestion, 'score'> {
  question_id: string
  user_answer: string
  correct_answer: string
  is_correct: boolean | null
  score: number | null
  max_score: number
  grading_status: 'graded' | 'pending' | 'skipped'
  grading_error?: string
  feedback?: string
  llm_comment?: string
  rubric?: string[]
  rubric_items?: RubricItem[]
  explanation?: string
  sources?: SourceRef[]
  ai_graded?: boolean
}

export interface AttemptResult {
  id: string
  exam_id: string
  title: string
  exam_title?: string
  owner_id?: string
  status: 'submitted'
  started_at?: string
  submitted_at?: string
  finished_at?: string
  duration_s?: number | null
  duration_limit_s?: number | null
  mode?: AnswerMode
  score: number
  max_score: number
  include_explanation?: boolean
  skill_id?: string | null
  skill_version?: string | null
  skill_source?: string | null
  skill_badge?: string | null
  llm_configured?: boolean
  questions: ResultQuestion[]
  wrong_count: number
  pending_count: number
  skipped_count?: number
}

export interface AttemptInProgress {
  id: string
  exam_id: string
  title: string
  exam_title?: string
  owner_id?: string
  status: 'in_progress'
  started_at?: string
  duration_limit_s?: number | null
  mode?: AnswerMode
  include_explanation?: boolean
  max_score: number
  llm_configured?: boolean
  questions: (ExamQuestion & { question_id: string })[]
  answers: Record<string, string>
}

export type AttemptData = AttemptInProgress | AttemptResult

export function emptyCounts(): Record<QuestionType, number> {
  return { single: 5, multiple: 3, judge: 4, blank: 2, short: 1 }
}

export function sumCounts(counts: Partial<Record<QuestionType, number>>) {
  return TYPE_ORDER.reduce((total, type) => total + Number(counts[type] || 0), 0)
}

export function formatScore(value?: number | null) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  const numeric = Number(value)
  return Number.isInteger(numeric) ? String(numeric) : numeric.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
}

export function formatClock(seconds?: number | null) {
  const safe = Math.max(0, Math.floor(Number(seconds || 0)))
  const minutes = Math.floor(safe / 60)
  const remainder = safe % 60
  return `${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`
}

export function sourceHref(source: SourceRef) {
  if (!source.document_id) return ''
  return '/reader/' + source.document_id + (source.chunk_id ? '?chunk=' + encodeURIComponent(source.chunk_id) : '')
}

export function quizCitationHref(
  source: { kb_id?: string; document_id?: string; chunk_id?: string; title?: string },
  kbId: string,
  question = '',
) {
  const params = new URLSearchParams()
  const kb = source.kb_id || kbId
  if (kb) params.set('kb_id', kb)
  if (source.document_id) params.set('document_id', source.document_id)
  if (source.chunk_id) params.set('chunk_id', source.chunk_id)
  if (source.title) params.set('title', source.title)
  if (question) params.set('q', question)
  const query = params.toString()
  return '/quiz' + (query ? '?' + query : '')
}

export function listExams(kbId?: string) {
  const query = kbId ? '?kb_id=' + encodeURIComponent(kbId) : ''
  return api<ExamSummary[]>('/api/v1/exams' + query, 'GET')
}

export function createExam(body: Record<string, unknown>) {
  return api<ExamDetail>('/api/v1/exams', 'POST', body)
}

export function readExam(id: string) {
  return api<ExamDetail>('/api/v1/exams/' + encodeURIComponent(id), 'GET')
}

export function deleteExam(id: string) {
  return api<null>('/api/v1/exams/' + encodeURIComponent(id), 'DELETE')
}

export function startAttempt(examId: string) {
  return api<AttemptInProgress>('/api/v1/exams/' + encodeURIComponent(examId) + '/attempts', 'POST', {})
}

export function readAttempt(id: string) {
  return api<AttemptData>('/api/v1/attempts/' + encodeURIComponent(id), 'GET')
}

export function saveAttemptAnswer(id: string, questionId: string, answer: string) {
  return api<AttemptInProgress>(
    '/api/v1/attempts/' + encodeURIComponent(id) + '/answers', 'POST',
    { question_id: questionId, answer },
  )
}

export function submitAttempt(id: string, answers: Record<string, string>) {
  return api<AttemptResult>(
    '/api/v1/attempts/' + encodeURIComponent(id) + '/submit', 'POST', { answers },
  )
}

export function retryGrading(id: string, questionId?: string) {
  const path = questionId
    ? '/api/v1/attempts/' + encodeURIComponent(id) + '/answers/' + encodeURIComponent(questionId) + '/retry'
    : '/api/v1/attempts/' + encodeURIComponent(id) + '/retry-grading'
  return api<AttemptResult>(path, 'POST', questionId ? {} : {})
}

export function skipGrading(id: string, questionId: string) {
  return api<AttemptResult>(
    '/api/v1/attempts/' + encodeURIComponent(id) + '/answers/' + encodeURIComponent(questionId) + '/skip',
    'POST', {},
  )
}

export async function downloadExamExport(
  examId: string, format: 'markdown' | 'html' | 'pdf' = 'markdown', columns: 1 | 2 = 1,
) {
  const query = new URLSearchParams({ format })
  if (format !== 'markdown') query.set('columns', String(columns))
  const response = await fetch(
    `/api/v1/exams/${encodeURIComponent(examId)}/export?${query}`,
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
  const blob = await response.blob()
  const ext = format === 'markdown' ? 'md' : format
  return { blob, filename: 'exam.' + ext }
}
