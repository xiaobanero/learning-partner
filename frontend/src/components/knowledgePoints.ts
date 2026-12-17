import type { QaSource } from '../api/qa'

export interface PointMessage {
  question: string
  mode: string
  status?: string
  sources: QaSource[]
}

export function pointsLayout(width: number) {
  return width < 1024 ? 'tabs' : 'split'
}

export function pointTitle(source: QaSource) {
  const title = (source.title || '').trim()
  if (title) return title
  if (source.url) {
    try {
      return new URL(source.url).host
    } catch {
      return '联网结果'
    }
  }
  return '未命名要点'
}

export function pointHref(source: QaSource) {
  if (source.document_id) {
    return '/reader/' + source.document_id + (source.chunk_id ? '?chunk=' + source.chunk_id : '')
  }
  return source.url || ''
}

export function pointGroups(messages: PointMessage[]) {
  return messages.map((message, index) => ({
    key: String(index),
    question: message.question,
    mode: message.mode,
    points: message.sources.map((source, order) => ({
      key: index + ':' + order,
      order: order + 1,
      source,
      excerpt: (source.excerpt || '').trim(),
    })),
    empty: message.sources.length ? '' : emptyLabel(message),
  }))
}

export function pointNote(source: QaSource, libraryId: string) {
  const title = pointTitle(source)
  const excerpt = (source.excerpt || '').trim()
  const place = source.page_no ? title + ' 第 ' + source.page_no + ' 页' : title
  const href = pointHref(source)
  const lines = [excerpt]
  if (source.document_id) lines.push('', '来源：' + place, '位置：' + href)
  else if (source.url) lines.push('', '来源：' + title, '网页：' + href)
  const note: { title: string; markdown: string; kb_id?: string; parent_document_id?: string } = {
    title,
    markdown: lines.join('\n'),
  }
  if (source.document_id) note.parent_document_id = source.document_id
  else if (libraryId) note.kb_id = libraryId
  return note
}

function emptyLabel(message: PointMessage) {
  if (!message.mode && message.status !== 'done' && message.status !== 'error' && message.status !== 'stopped') {
    return '正在检索…'
  }
  return '这次没有检索到资料'
}
