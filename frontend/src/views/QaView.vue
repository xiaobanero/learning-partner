<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import QaTranscript from '../components/QaTranscript.vue'
import { requestLibraries, type Library } from '../api/libraries'
import { listNotes, type Note } from '../api/notes'
import { useQa } from '../stores/qa'
import type { QaMessage } from '../api/qa'

const route = useRoute()
const router = useRouter()
const qa = useQa()
const libraries = ref<Library[]>([])
const notes = ref<Note[]>([])
const noteId = ref('')
const loadError = ref('')

function queryText(name: string) {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}

qa.question = queryText('q')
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
  } catch (failure) {
    loadError.value = (failure as Error).message
  }
}

onMounted(() => load(true))

async function chooseLibrary(id: string) {
  await router.replace({ path: '/qa', query: { kb_id: id, q: qa.question } })
  await qa.openLibrary(id, false)
  await loadNotes()
}

function onKey(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void qa.send()
  } else if (event.key === 'Escape') {
    event.preventDefault()
    void qa.stop()
  }
}

async function copy(text: string) {
  await navigator.clipboard.writeText(text).catch(() => undefined)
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
    <aside class="sessions">
      <label>知识库
        <select :value="qa.libraryId" @change="chooseLibrary(($event.target as HTMLSelectElement).value)">
          <option v-for="item in libraries" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
      </label>
      <h2>会话</h2>
      <ul>
        <li v-for="item in qa.sessions" :key="item.id">
          <button type="button" :aria-current="item.id === qa.sessionId ? 'true' : undefined" @click="qa.open(item.id)">
            {{ item.title }}
          </button>
        </li>
      </ul>
      <p v-if="qa.libraryId && !qa.sessions.length">这个库还没有会话。</p>
    </aside>
    <section class="conversation">
      <p v-if="loadError || qa.error" role="alert">{{ loadError || qa.error }}</p>
      <article>
        <p v-if="!qa.messages.length">提出问题后，回答会显示在这里。发送前不会调用模型。</p>
        <div v-for="message in qa.messages" :key="message.id || message.question" class="turn">
          <h2>{{ message.question }}</h2>
          <p class="answer">{{ message.answer }}</p>
          <QaTranscript :mode="message.mode" :sources="message.sources" />
          <div v-if="message.id && message.answer" class="actions">
            <button type="button" @click="copy(message.answer)">复制</button>
            <button type="button" :disabled="qa.streaming" @click="qa.retry(message.id)">重新生成</button>
            <button type="button" @click="excerpt('new', message)">存为新笔记</button>
            <button type="button" :disabled="!noteId" @click="excerpt('append', message)">追加到笔记</button>
            <button type="button" @click="excerpt('document', message)">入库为个人文档</button>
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
      <form @submit.prevent="qa.send()">
        <label>输入问题
          <textarea v-model="qa.question" rows="4" @keydown="onKey" />
        </label>
        <div class="actions">
          <button type="submit" :disabled="qa.streaming || !qa.question.trim()">发送</button>
          <button type="button" :disabled="!qa.streaming" @click="qa.stop()">停止</button>
        </div>
      </form>
    </section>
  </div>
</template>

<style scoped>
.qa-page {
  max-width: 1120px; min-width: 0;
  display: grid; grid-template-columns: minmax(0, 240px) minmax(0, 1fr); gap: 16px;
}
h1 { grid-column: 1 / -1; font-size: 28px; }
.sessions, .conversation, article, textarea, select, button, a { min-width: 0; max-width: 100%; }
.sessions, article {
  background: white; border: 1px solid var(--line); border-radius: 12px; padding: 16px;
}
.sessions h2 { font-size: 14px; margin: 14px 0 8px; }
.sessions ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 4px; }
.sessions button { width: 100%; justify-content: flex-start; overflow-wrap: anywhere; text-align: left; }
label { display: grid; gap: 6px; color: var(--subtle); font-size: 13px; }
select, textarea {
  width: 100%; border: 1px solid #cbd6e6; border-radius: 8px; padding: 8px 12px;
  font: inherit; font-size: 14px; color: #162745; background: white;
}
textarea { resize: vertical; }
.turn + .turn { margin-top: 18px; padding-top: 18px; border-top: 1px solid var(--line); }
h2 { font-size: 16px; margin-bottom: 8px; overflow-wrap: anywhere; }
.answer { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; }
.actions, .exports { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.exports a { color: var(--action); }
form { display: grid; gap: 10px; margin-top: 16px; }
button[type=submit] { background: var(--action); color: white; padding: 8px 16px; border-radius: 8px; }
@media (max-width: 800px) {
  .qa-page { grid-template-columns: minmax(0, 1fr); }
}
</style>
