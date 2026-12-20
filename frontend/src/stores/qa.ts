import { ref } from 'vue'
import { defineStore } from 'pinia'
import {
  createSession, excerptMessage, listSessions, readSession, retryMessage, stopMessage, streamMessage,
  type QaMessage, type QaSession,
} from '../api/qa'

export function qaEntry(libraryId: string, query: string) {
  const q = query.trim()
  const params: Record<string, string> = {}
  if (libraryId) params.kb_id = libraryId
  if (q) params.q = q
  return { path: '/qa', query: params, sent: false as const }
}

export const useQa = defineStore('qa', () => {
  const libraryId = ref('')
  const sessions = ref<QaSession[]>([])
  const sessionId = ref('')
  const messages = ref<QaMessage[]>([])
  const question = ref('')
  const streaming = ref(false)
  const error = ref('')
  const activeMessage = ref('')
  const documentId = ref('')
  const channel = ref<'all' | 'web' | 'wechat'>('all')

  function apply(event: string, data: Record<string, unknown>, index: number) {
    const current = messages.value[index]
    if (!current) return
    if (event === 'meta') {
      current.id = String(data.id || '')
      current.mode = String(data.mode || '')
      activeMessage.value = current.id
    } else if (event === 'delta') {
      current.answer += String(data.text || '')
    } else if (event === 'sources') {
      current.sources = Array.isArray(data.sources) ? data.sources as QaMessage['sources'] : []
    } else if (event === 'done') {
      current.status = 'done'
    } else if (event === 'error') {
      current.status = 'error'
      error.value = String(data.message || '生成中断，请检查服务或访问权限后重试')
    }
  }

  async function refreshList() {
    if (!libraryId.value) {
      sessions.value = []
      return
    }
    sessions.value = await listSessions(libraryId.value, channel.value === 'all' ? undefined : channel.value)
  }

  async function setChannel(value: 'all' | 'web' | 'wechat') {
    channel.value = value
    await refreshList()
    if (sessionId.value && !sessions.value.some(item => item.id === sessionId.value)) {
      sessionId.value = ''
      messages.value = []
    }
  }

  async function open(id: string) {
    const detail = await readSession(id)
    if (detail.kb_id !== libraryId.value) return
    sessionId.value = detail.id
    messages.value = detail.messages || []
  }

  async function openLibrary(id: string, restore: boolean) {
    if (streaming.value) return
    if (libraryId.value !== id) {
      sessionId.value = ''
      messages.value = []
    }
    libraryId.value = id
    await refreshList()
    if (streaming.value) return
    if (restore && sessions.value[0]) await open(sessions.value[0].id)
    if (!restore) {
      sessionId.value = ''
      messages.value = []
    }
  }

  async function ensureSession() {
    if (sessionId.value) return sessionId.value
    const created = await createSession(libraryId.value)
    sessionId.value = created.id
    sessions.value = [created, ...sessions.value.filter(item => item.id !== created.id)]
    return created.id
  }

  async function send(scope?: { folder_id?: string; tags?: string[] }) {
    const text = question.value.trim()
    if (!text || streaming.value || !libraryId.value) return
    error.value = ''
    streaming.value = true
    try {
      const sid = await ensureSession()
      messages.value = [...messages.value, {
        id: '', question: text, answer: '', mode: '', status: 'generating', sources: [],
      }]
      const index = messages.value.length - 1
      await streamMessage(
        sid, text, (event, data) => apply(event, data, index), documentId.value || undefined, scope,
      )
      question.value = ''
      await refreshList()
    } catch (failure) {
      error.value = (failure as Error).message
    } finally {
      streaming.value = false
    }
  }

  async function stop() {
    if (!streaming.value || !activeMessage.value) return
    try {
      await stopMessage(activeMessage.value)
    } catch (failure) {
      error.value = (failure as Error).message
    }
  }

  async function retry(messageId: string) {
    if (!messageId || streaming.value) return
    const source = messages.value.find(item => item.id === messageId)
    if (!source) return
    error.value = ''
    messages.value = [...messages.value, {
      id: '', question: source.question, answer: '', mode: '', status: 'generating', sources: [],
    }]
    const index = messages.value.length - 1
    streaming.value = true
    try {
      await retryMessage(messageId, (event, data) => apply(event, data, index))
      await refreshList()
    } catch (failure) {
      error.value = (failure as Error).message
    } finally {
      streaming.value = false
    }
  }

  async function excerpt(message: QaMessage, mode: 'new' | 'append' | 'document', noteId = '', version?: number) {
    if (!message.id || !message.answer) return
    error.value = ''
    try {
      await excerptMessage(message.id, {
        mode, text: message.answer, note_id: noteId || undefined, base_version: version,
      })
    } catch (failure) {
      error.value = (failure as Error).message
    }
  }

  return {
    libraryId, documentId, sessions, sessionId, messages, question, streaming, error, channel,
    openLibrary, open, setChannel, send, stop, retry, excerpt,
  }
})
