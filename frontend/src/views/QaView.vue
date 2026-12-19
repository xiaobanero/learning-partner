<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { listFolders } from '../api/organization'
import KnowledgePoints from '../components/KnowledgePoints.vue'
import PointSplit from '../components/PointSplit.vue'
import { pointNote } from '../components/knowledgePoints'
import { folderName, readScope, scopeLabel, scopeQuery } from '../components/libraryScope'
import { requestLibraries, type Library } from '../api/libraries'
import { createNote, listNotes, type Note } from '../api/notes'
import type { QaSource } from '../api/qa'
import { quizCitationHref } from '../api/quiz'
import { useQa } from '../stores/qa'
import type { QaMessage } from '../api/qa'

const route = useRoute()
const router = useRouter()
const qa = useQa()
const libraries = ref<Library[]>([])
const notes = ref<Note[]>([])
const noteId = ref('')
const loadError = ref('')
const pointsPanel = ref('conversation')
const pointsCollapsed = ref(false)
const savedPoints = ref<Record<string, string>>({})
const savingPoint = ref('')
const scopeText = ref('已选范围：全部')

function askScope() {
  if (!qa.libraryId || typeof localStorage === 'undefined') return undefined
  return scopeQuery(readScope(localStorage, qa.libraryId))
}

async function showScope() {
  if (!qa.libraryId || typeof localStorage === 'undefined') {
    scopeText.value = '已选范围：全部'
    return
  }
  const scope = readScope(localStorage, qa.libraryId)
  let name = scope.folderId === 'uncategorized' ? '未分类' : ''
  if (scope.folderId && scope.folderId !== 'uncategorized') {
    try {
      name = folderName((await listFolders(qa.libraryId)).folders, scope.folderId)
    } catch {
      name = ''
    }
  }
  scopeText.value = scopeLabel(name, scope.tags)
}

function queryText(name: string) {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}

qa.question = queryText('q')
qa.documentId = queryText('document_id')
const initialChannel = queryText('channel')
if (initialChannel === 'web' || initialChannel === 'wechat') qa.channel = initialChannel
else qa.channel = 'all'
if (queryText('kb_id')) qa.libraryId = queryText('kb_id')

async function loadNotes() {
  notes.value = (await listNotes()).filter(item => item.kb_id === qa.libraryId)
  if (!notes.value.some(item => item.id === noteId.value)) noteId.value = notes.value[0]?.id || ''
}

async function load(restore: boolean) {
  loadError.value = ''
  try {
    libraries.value = await requestLibraries()
    if (qa.streaming) return
    const requested = queryText('kb_id')
    const chosen = requested || qa.libraryId || libraries.value[0]?.id || ''
    await qa.openLibrary(chosen, restore && !qa.messages.length)
    if (!qa.streaming) await loadNotes()
    await showScope()
  } catch (failure) {
    loadError.value = (failure as Error).message
  }
}

onMounted(async () => {
  await load(true)
  if (qa.documentId && qa.question.trim() && !qa.streaming) await qa.send(askScope())
})

async function favoritePoint(key: string, source: QaSource) {
  if (savingPoint.value) return
  savingPoint.value = key
  try {
    const note = await createNote(pointNote(source, qa.libraryId))
    savedPoints.value = { ...savedPoints.value, [key]: note.id }
    await loadNotes()
  } catch (failure) {
    qa.error = (failure as Error).message
  } finally {
    savingPoint.value = ''
  }
}

async function chooseLibrary(id: string) {
  qa.documentId = ''
  savedPoints.value = {}
  const query: Record<string, string> = { kb_id: id, q: qa.question }
  if (qa.channel !== 'all') query.channel = qa.channel
  await router.replace({ path: '/qa', query })
  await qa.openLibrary(id, false)
  await loadNotes()
  await showScope()
}

async function chooseChannel(value: string) {
  const next = value === 'web' || value === 'wechat' ? value : 'all'
  await qa.setChannel(next)
  const query: Record<string, string> = {}
  if (qa.libraryId) query.kb_id = qa.libraryId
  if (qa.question.trim()) query.q = qa.question
  if (next !== 'all') query.channel = next
  await router.replace({ path: '/qa', query })
}

function onKey(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void qa.send(askScope())
  } else if (event.key === 'Escape') {
    event.preventDefault()
    void qa.stop()
  }
}

async function copy(text: string) {
  await navigator.clipboard.writeText(text).catch(() => undefined)
}

function quizSource(message: QaMessage) {
  return (message.sources || []).find(source => source.document_id) || null
}

function goQuiz(message: QaMessage) {
  const source = quizSource(message)
  if (!source) return
  void router.push(quizCitationHref(source, qa.libraryId, message.question))
}

async function excerpt(mode: 'new' | 'append' | 'document', message: QaMessage) {
  const note = notes.value.find(item => item.id === noteId.value)
  await qa.excerpt(message, mode, note?.id, note?.draft_version)
  if (mode === 'new') await loadNotes()
}
</script>

<template>
  <div class="page qa-page">
    <h1>知识问答</h1>
    <section class="sessions">
      <label>知识库
        <select :value="qa.libraryId" @change="chooseLibrary(($event.target as HTMLSelectElement).value)">
          <option v-for="item in libraries" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
      </label>
      <p class="scope">{{ scopeText }}</p>
      <label>渠道
        <select aria-label="渠道" :value="qa.channel" @change="chooseChannel(($event.target as HTMLSelectElement).value)">
          <option value="all">全部</option>
          <option value="web">网页</option>
          <option value="wechat">微信</option>
        </select>
      </label>
      <h2>会话</h2>
      <ul>
        <li v-for="item in qa.sessions" :key="item.id">
          <button type="button" :aria-current="item.id === qa.sessionId ? 'true' : undefined" @click="qa.open(item.id)">
            <span v-if="item.channel === 'wechat'" class="channel-badge">微信</span>
            {{ item.title }}
          </button>
        </li>
      </ul>
      <p v-if="qa.libraryId && !qa.sessions.length">这个库还没有会话。</p>
    </section>
    <PointSplit v-model:panel="pointsPanel" v-model:collapsed="pointsCollapsed">
    <template #conversation>
    <section class="conversation">
      <p v-if="loadError || qa.error" role="alert">{{ loadError || qa.error }}</p>
      <article>
        <p v-if="!qa.messages.length">提出问题后，回答会显示在这里。发送前不会调用模型。</p>
        <div v-for="message in qa.messages" :key="message.id || message.question" class="turn">
          <h2>{{ message.question }}</h2>
          <p class="answer">{{ message.answer }}</p>
          <p class="hint">检索到的片段在要点栏，按问题分开。</p>
          <div v-if="message.id && message.answer" class="actions">
            <button type="button" @click="copy(message.answer)">复制</button>
            <button type="button" :disabled="qa.streaming" @click="qa.retry(message.id)">重新生成</button>
            <button type="button" @click="excerpt('new', message)">存为新笔记</button>
            <button type="button" :disabled="!noteId" @click="excerpt('append', message)">追加到笔记</button>
            <button type="button" @click="excerpt('document', message)">入库为个人文档</button>
            <button v-if="quizSource(message)" type="button" @click="goQuiz(message)">用引用出题</button>
          </div>
        </div>
      </article>
      <p v-if="qa.sessionId" class="exports">
        <a :href="'/api/v1/qa/sessions/' + qa.sessionId + '/export?format=md'">导出 Markdown</a>
        <a :href="'/api/v1/qa/sessions/' + qa.sessionId + '/export?format=json'">导出 JSON</a>
      </p>
      <label v-if="notes.length">追加到笔记
        <select v-model="noteId">
          <option v-for="item in notes" :key="item.id" :value="item.id">{{ item.title }}</option>
        </select>
      </label>
      <form @submit.prevent="qa.send(askScope())">
        <label>输入问题
          <textarea v-model="qa.question" rows="4" @keydown="onKey" />
        </label>
        <div class="actions">
          <button type="submit" :disabled="qa.streaming || !qa.question.trim()">发送</button>
          <button type="button" :disabled="!qa.streaming" @click="qa.stop()">停止</button>
        </div>
      </form>
    </section>
    </template>
    <template #points>
      <KnowledgePoints
        :messages="qa.messages"
        :library-id="qa.libraryId"
        :saved="savedPoints"
        :saving="savingPoint"
        @favorite="favoritePoint"
      />
    </template>
    </PointSplit>
  </div>
</template>

<style scoped>
.qa-page {
  max-width: none; min-width: 0;
  display: grid; grid-template-columns: minmax(0, 220px) minmax(0, 1fr); gap: 16px; align-items: start;
}
h1 { grid-column: 1 / -1; font-size: 28px; }
.sessions, .conversation, article, textarea, select, button, a { min-width: 0; max-width: 100%; }
.sessions, article {
  background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 16px;
}
.sessions h2 { font-size: 14px; margin: 14px 0 8px; }
.channel-badge {
  font-size: 11px; color: var(--chip-text); background: var(--chip-bg);
  border: 1px solid var(--chip-line); border-radius: 999px; padding: 1px 6px; margin-right: 4px;
}
.sessions ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 4px; }
.sessions button { width: 100%; justify-content: flex-start; overflow-wrap: anywhere; text-align: left; }
label { display: grid; gap: 6px; color: var(--subtle); font-size: 13px; }
select, textarea {
  width: 100%; border: 1px solid var(--line-strong); border-radius: 8px; padding: 8px 12px;
  font: inherit; font-size: 14px; color: var(--text); background: var(--surface);
}
textarea { resize: vertical; }
.turn + .turn { margin-top: 18px; padding-top: 18px; border-top: 1px solid var(--line); }
h2 { font-size: 16px; margin-bottom: 8px; overflow-wrap: anywhere; }
.answer { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; }
.hint { color: var(--subtle); font-size: 13px; margin-top: 8px; }
.actions, .exports { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.exports a { color: var(--action); }
form { display: grid; gap: 10px; margin-top: 16px; }
button[type=submit] { background: var(--action); color: var(--on-action); padding: 8px 16px; border-radius: 8px; }
@media (max-width: 1023px) {
  .qa-page { grid-template-columns: minmax(0, 1fr); }
}
</style>
