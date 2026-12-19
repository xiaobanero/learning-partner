import { api } from './client'

export type PathTaskType = 'read' | 'practice' | 'review'
export type PathTaskStatus = 'todo' | 'doing' | 'done' | 'skipped'
export type PathStageStatus = 'todo' | 'doing' | 'done'

export interface PathChapterRef {
  document_id: string
  title: string
  section: string
  available: boolean
  href: string | null
}

export interface PathQuestionRef {
  question_id: string
  stem: string
  available: boolean
}

export interface PathTask {
  id: string
  stage_id: string
  seq: number
  title: string
  task_type: PathTaskType
  est_minutes: number
  question_count: number
  status: PathTaskStatus
  due_date: string
  original_due_date: string
  completed_at: string | null
  duration_s: number | null
  chapters: PathChapterRef[]
  questions: PathQuestionRef[]
  href: string | null
  links_available: boolean
}

export interface PathStage {
  id: string
  seq: number
  title: string
  objective: string
  est_minutes: number
  start_date: string
  end_date: string
  status: PathStageStatus
  progress: number
  tasks: PathTask[]
}

export interface PathProgress {
  total: number
  done: number
  resolved: number
  percent: number
}

export interface PathReviewState {
  enabled: boolean
  empty: boolean
  message: string
  task_count: number
  question_count: number
}

export interface LearningPathSummary {
  id: string
  goal: string
  level: string
  kb_id: string
  kb_ids: string[]
  daily_minutes: number
  start_date: string
  target_date: string
  timezone: string
  review_enabled: boolean
  revision: number
  skill_id?: string | null
  skill_version?: string | null
  skill_source?: string | null
  skill_badge?: string
  created_at: string
  updated_at: string
}

export interface LearningPathDetail extends LearningPathSummary {
  owner_id: string
  review_note: string
  review: PathReviewState
  today: string
  progress: PathProgress
  streak: { days: number; last_date: string | null }
  today_minutes: { planned: number; done: number; budget: number }
  stages: PathStage[]
  today_tasks: PathTask[]
}

export type PathCheckinAction = 'done' | 'skip' | 'postpone'

const TASK_TYPE_LABELS: Record<string, string> = {
  read: '阅读',
  practice: '练习',
  review: '复习',
}

const STAGE_STATUS_LABELS: Record<string, string> = {
  todo: '未开始',
  doing: '进行中',
  done: '已完成',
}

const TASK_STATUS_LABELS: Record<string, string> = {
  todo: '待完成',
  doing: '进行中',
  done: '已完成',
  skipped: '已跳过',
}

export function taskTypeLabel(value?: string | null) {
  if (!value) return '—'
  return TASK_TYPE_LABELS[value] || value
}

export function stageStatusLabel(value?: string | null) {
  if (!value) return '—'
  return STAGE_STATUS_LABELS[value] || value
}

export function taskStatusLabel(value?: string | null) {
  if (!value) return '—'
  return TASK_STATUS_LABELS[value] || value
}

export function taskLinkLabel(task: Pick<PathTask, 'task_type'>) {
  if (task.task_type === 'practice') return '去练习'
  if (task.task_type === 'review') return '去复习'
  return '开始阅读'
}

export function listPaths() {
  return api<LearningPathSummary[]>('/api/v1/paths')
}

export function generatePath(body: Record<string, unknown>) {
  return api<LearningPathDetail>('/api/v1/paths', 'POST', body)
}

export function readPath(id: string) {
  return api<LearningPathDetail>('/api/v1/paths/' + encodeURIComponent(id))
}

export function checkinPath(id: string, body: Record<string, unknown>) {
  return api<LearningPathDetail>(
    '/api/v1/paths/' + encodeURIComponent(id) + '/checkin', 'POST', body,
  )
}

export function reschedulePath(id: string, revision: number) {
  return api<LearningPathDetail>(
    '/api/v1/paths/' + encodeURIComponent(id) + '/reschedule', 'POST', { revision },
  )
}

export async function downloadPathMarkdown(id: string) {
  const response = await fetch(
    '/api/v1/paths/' + encodeURIComponent(id) + '/export',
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
  return { blob: await response.blob(), filename: 'study-path.md' }
}
