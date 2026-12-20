<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import KnowledgePoints from '../components/KnowledgePoints.vue'
import ReaderSelectionActions from '../components/ReaderSelectionActions.vue'
import ReaderSplitPane from '../components/ReaderSplitPane.vue'
import { readFavorite, writeFavorite } from '../components/readerFavorite'
import { pointNote } from '../components/knowledgePoints'
import { selectionState } from '../components/readerSelection'
import { loadReader, retryDocument, STATUS_LABEL, type ReaderDocument } from '../api/documents'
import {
  emptyExplain, reduceExplain, saveExplainNote, streamExplain,
  type ExplainLevel, type ExplainScope, type ExplainState,
} from '../api/explain'
import ExplanationResult from '../components/ExplanationResult.vue'
import { createNote, ingestNote, listNotes, type Note } from '../api/notes'
import { createSession, streamMessage, type QaSource } from '../api/qa'
import { useAuth } from '../stores/auth'

interface Turn {
  question: string
  answer: string
  mode: string
  status: string
  sources: QaSource[]
}

const route = useRoute()
const auth = useAuth()
const doc = ref<ReaderDocument>()
const notes = ref<Note[]>([])
const error = ref('')
const unavailable = ref(false)
const favorite = ref(false)
const panel = ref('notes')
const collapsed = ref(false)
const fullscreen = ref(false)
const selection = ref('')
const pageInput = ref('')
const currentPage = ref<number | null>(null)
const localNotice = ref('')
const question = ref('')
const asking = ref(false)
const chatError = ref('')
const sessionId = ref('')
const turns = ref<Turn[]>([])
const savedPoints = ref<Record<string, string>>({})
const savingPoint = ref('')
const textRoot = ref<HTMLElement>()
const textScroll = ref<HTMLElement>()
const explainState = ref<ExplainState>(emptyExplain())

const pageCount = computed(() => doc.value?.page_count || 0)
const locatedId = computed(() => typeof route.query.chunk === 'string' ? route.query.chunk : '')
const notice = computed(() => localNotice.value || doc.value?.location_notice || '')
const accountId = computed(() => auth.user?.id || '')

function queryValue(name: string) {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}

async function loadNotes() {
  if (!doc.value) return
  const rows = await listNotes()
  notes.value = rows.filter(item => item.parent?.id === doc.value?.id)
}

async function load() {
  error.value = ''
  unavailable.value = false
  doc.value = undefined
  try {
    doc.value = await loadReader(String(route.params.id), {
      chunk: queryValue('chunk'),
      page: queryValue('page'),
    })
    favorite.value = readFavorite(localStorage, accountId.value, doc.value.id)
    const located = doc.value.blocks.find(block => block.chunk_id === locatedId.value)
    currentPage.value = located?.page ?? doc.value.blocks.find(block => block.page)?.page ?? null
    await loadNotes()
    await nextTick()
    revealLocated()
  } catch (failure) {
    const message = (failure as Error).message
    unavailable.value = message === '资源不存在'
    error.value = unavailable.value ? '该资料不可用' : message
  }
}

function revealLocated() {
  if (!locatedId.value) return
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  document.getElementById('chunk-' + locatedId.value)?.scrollIntoView({
    block: 'center',
    behavior: reduced ? 'auto' : 'smooth',
  })
}

function toggleFavorite() {
  if (!doc.value || !accountId.value) return
  favorite.value = !favorite.value
  writeFavorite(localStorage, accountId.value, doc.value.id, favorite.value)
}

async function reingest() {
  if (!doc.value) return
  error.value = ''
  try {
    await retryDocument(doc.value.id)
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

function captureSelection(event?: Event) {
  const target = event?.target
  if (target instanceof Node && (event?.currentTarget as HTMLElement | undefined)?.contains(target)
    && (target as HTMLElement).closest?.('.selection-actions')) return
  const selected = window.getSelection()
  if (!selected || selected.isCollapsed || !textRoot.value?.contains(selected.anchorNode)) {
    selection.value = ''
    return
  }
  selection.value = selected.toString()
}

function jump() {
  const page = Number(pageInput.value)
  const target = doc.value?.blocks.find(block => block.page === page)
  if (!target) {
    localNotice.value = '未找到指定位置，已显示可读正文'
    return
  }
  localNotice.value = ''
  currentPage.value = page
  document.getElementById('chunk-' + target.chunk_id)?.scrollIntoView({ block: 'start' })
}

function onScroll() {
  const root = textScroll.value
  if (!root) return
  const top = root.getBoundingClientRect().top
  let page: number | null = currentPage.value
  for (const block of root.querySelectorAll<HTMLElement>('[data-page]')) {
    if (block.getBoundingClientRect().top - top <= 32 && block.dataset.page) {
      page = Number(block.dataset.page)
    }
  }
  currentPage.value = page
}

async function ask(text: string) {
  const value = text.trim()
  if (!value || asking.value || !doc.value) return
  if (text === selection.value && !selectionState(value).allowed) return
  chatError.value = ''
  panel.value = 'chat'
  const index = turns.value.push({ question: value, answer: '', mode: '', status: '', sources: [] }) - 1
  asking.value = true
  try {
    if (!sessionId.value) sessionId.value = (await createSession(doc.value.kb_id)).id
    await streamMessage(sessionId.value, value, (event, data) => {
      const current = turns.value[index]
      if (!current) return
      if (event === 'meta') current.mode = String(data.mode || '')
      else if (event === 'delta') current.answer += String(data.text || '')
      else if (event === 'sources') current.sources = Array.isArray(data.sources) ? data.sources as QaSource[] : []
      else if (event === 'done') current.status = 'done'
      else if (event === 'error') {
        current.status = 'error'
        chatError.value = String(data.message || '生成中断，请稍后重试')
      }
    }, doc.value.id)
    if (turns.value[index] && !turns.value[index].status) turns.value[index].status = 'done'
    if (text === question.value) question.value = ''
  } catch (failure) {
    chatError.value = (failure as Error).message
  } finally {
    asking.value = false
  }
}

async function favoritePoint(key: string, source: QaSource) {
  if (!doc.value || savingPoint.value) return
  savingPoint.value = key
  try {
    const created = await createNote(pointNote(source, doc.value.kb_id))
    savedPoints.value = { ...savedPoints.value, [key]: created.id }
    if (source.document_id === doc.value.id) {
      notes.value = [created, ...notes.value.filter(item => item.id !== created.id)]
    }
  } catch (failure) {
    chatError.value = (failure as Error).message
  } finally {
    savingPoint.value = ''
  }
}

async function runExplain(scope: ExplainScope) {
  panel.value = 'explain'
  explainState.value = { ...emptyExplain(scope.level), generating: true, scope }
  try {
    await streamExplain(scope, (event, data) => {
      explainState.value = reduceExplain(explainState.value, event, data)
    })
    if (explainState.value.generating) explainState.value = { ...explainState.value, generating: false }
  } catch (failure) {
    explainState.value = reduceExplain(explainState.value, 'error', {
      message: (failure as Error).message, retryable: true, scope,
    })
  }
}

async function explainSelection(text: string) {
  if (!doc.value) return
  await runExplain({
    target: 'selection', document_id: doc.value.id, chunk_id: null,
    level: explainState.value.level, text,
  })
}

async function setExplainLevel(level: ExplainLevel) {
  const scope = explainState.value.scope
  if (!scope) {
    explainState.value = { ...explainState.value, level }
    return
  }
  await runExplain({ ...scope, level })
}

async function copyExplain() {
  const text = explainState.value.sections.map(section => `${section.heading}\n${section.text}`).join('\n\n')
  await navigator.clipboard?.writeText(text).catch(() => undefined)
}

async function saveExplain() {
  if (!explainState.value.id) return
  try {
    await saveExplainNote(explainState.value.id)
    await loadNotes()
    panel.value = 'notes'
  } catch (failure) {
    explainState.value = { ...explainState.value, error: (failure as Error).message }
  }
}

async function saveSelection(text: string) {
  if (!doc.value || !selectionState(text).allowed) return
  error.value = ''
  try {
    const created = await createNote({
      title: `${doc.value.title} 的笔记`,
      markdown: text,
      parent_document_id: doc.value.id,
    })
    notes.value = [created, ...notes.value.filter(item => item.id !== created.id)]
    panel.value = 'notes'
    selection.value = ''
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

async function createBlank() {
  if (!doc.value) return
  await saveSelection(`${doc.value.title}\n`)
}

async function publish(note: Note) {
  error.value = ''
  try {
    const saved = await ingestNote(note.id)
    notes.value = notes.value.map(item => item.id === saved.data.id ? saved.data : item)
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

async function copySelection(text: string) {
  await navigator.clipboard.writeText(text).catch(() => undefined)
}

onMounted(async () => {
  if (!auth.ready) await auth.load().catch(() => undefined)
  await load()
})
watch(() => route.fullPath, () => { void load() })
watch(panel, value => {
  if (value === 'text') nextTick(revealLocated)
})
</script>

<template>
  <div class="reader-page">
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="!doc">正在读取原文…</p>
    <template v-else>
      <header class="reader-bar">
        <div>
          <h1>{{ doc.title }}</h1>
          <p>v{{ doc.version }} · {{ STATUS_LABEL[doc.status] || doc.status }}</p>
          <p>文件夹 {{ doc.folder?.name || '未分类' }}</p>
          <p>标签 {{ doc.tags?.length ? doc.tags.join('、') : '无' }}</p>
        </div>
        <div class="reader-actions">
          <a v-if="doc.download_url" :href="doc.download_url">下载原件</a>
          <button v-if="doc.can_reingest" type="button" @click="reingest">重新入库</button>
          <button type="button" :aria-pressed="favorite" @click="toggleFavorite">收藏</button>
          <button v-if="collapsed" type="button" @click="collapsed = false">展开侧栏</button>
          <button type="button" :aria-pressed="fullscreen" @click="fullscreen = !fullscreen">
            {{ fullscreen ? '退出全屏' : '全屏原文' }}
          </button>
        </div>
      </header>
      <ReaderSplitPane v-model:panel="panel" v-model:collapsed="collapsed">
        <template #text>
          <div class="text-pane" :class="{ fullscreen }">
            <div class="pager">
              <p>P{{ currentPage || '—' }} / 共 {{ pageCount }} 页</p>
              <label>跳转页码
                <input v-model="pageInput" type="number" min="1" :max="pageCount || undefined" />
              </label>
              <button type="button" @click="jump">跳到该页</button>
            </div>
            <p v-if="notice" role="status">{{ notice }}</p>
            <div ref="textScroll" class="text-scroll" @scroll="onScroll">
              <div ref="textRoot" @mouseup="captureSelection" @keyup="captureSelection">
                <article
                  v-for="block in doc.blocks"
                  :id="'chunk-' + block.chunk_id"
                  :key="block.chunk_id"
                  class="block"
                  :class="{ located: block.chunk_id === locatedId }"
                  :data-located="block.chunk_id === locatedId ? 'true' : undefined"
                  :data-page="block.page ?? undefined"
                >
                  <p class="where">{{ block.page ? `第 ${block.page} 页` : (block.section || '章节') }}</p>
                  <p class="block-text">{{ block.text }}</p>
                </article>
                <ReaderSelectionActions
                  v-if="selection"
                  :text="selection"
                  @ask="ask"
                  @note="saveSelection"
                  @copy="copySelection"
                  @explain="explainSelection"
                />
              </div>
            </div>
          </div>
        </template>
        <template #explain>
          <ExplanationResult
            v-if="explainState.scope"
            :level="explainState.level"
            :generating="explainState.generating"
            :error="explainState.error"
            :sections="explainState.sections"
            :followups="explainState.followups"
            :sources="explainState.sources"
            :skill-label="explainState.skillLabel"
            :kb-id="explainState.kbId || doc?.kb_id"
            :document-id="explainState.scope.document_id"
            @level="setExplainLevel"
            @retry="explainState.scope && runExplain({ ...explainState.scope, level: explainState.level })"
            @copy="copyExplain"
            @save="saveExplain"
          />
          <p v-else>选中原文后可以深度讲解</p>
        </template>
        <template #notes>
          <div class="notes">
            <button type="button" @click="createBlank">新建笔记</button>
            <p v-if="!notes.length">还没有关联笔记。</p>
            <ul>
              <li v-for="note in notes" :key="note.id">
                <RouterLink :to="'/notes/' + note.id">{{ note.title }}</RouterLink>
                <span>{{ note.ingest_status }}</span>
                <button type="button" @click="publish(note)">入库</button>
              </li>
            </ul>
          </div>
        </template>
        <template #chat>
          <div class="chat">
            <p>对话仅检索当前文档。</p>
            <p v-if="chatError" role="alert">{{ chatError }}</p>
            <article v-for="(turn, index) in turns" :key="index">
              <h2>{{ turn.question }}</h2>
              <p class="answer">{{ turn.answer }}</p>
              <p class="hint">检索到的片段在要点栏，按问题分开。</p>
            </article>
            <form @submit.prevent="ask(question)">
              <label>向当前文档提问
                <textarea v-model="question" rows="4" />
              </label>
              <button type="submit" :disabled="asking || !question.trim()">发送</button>
            </form>
          </div>
        </template>
        <template #points>
          <KnowledgePoints
            :messages="turns"
            :library-id="doc.kb_id"
            :saved="savedPoints"
            :saving="savingPoint"
            @favorite="favoritePoint"
          />
        </template>
      </ReaderSplitPane>
    </template>
  </div>
</template>

<style scoped>
.reader-page { width: 100%; min-width: 0; display: grid; gap: 14px; }
.reader-bar, .reader-actions, .pager { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.reader-bar {
  position: relative; z-index: 2;
  justify-content: space-between; align-items: flex-start; margin-bottom: 0; gap: 14px;
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 14px 18px;
  box-shadow: 0 1px 2px var(--shadow);
}
h1 { font-size: 22px; overflow-wrap: anywhere; line-height: 1.4; }
.reader-bar p, .where { color: var(--subtle); font-size: 12.5px; margin-top: 3px; line-height: 1.5; }
.reader-actions { justify-content: flex-end; }
.reader-actions > a, .reader-actions > button {
  border: 1px solid var(--line); background: var(--surface); border-radius: 8px; padding: 6px 11px;
  font-size: 12.5px; color: var(--text); gap: 5px;
}
.reader-actions > a { color: var(--action); }
.reader-actions > a:hover, .reader-actions > button:not(:disabled):hover {
  background: var(--action-soft); border-color: var(--chip-line); color: var(--action);
}
.reader-actions > button[aria-pressed="true"] { background: var(--action-soft); border-color: var(--chip-line); color: var(--action); font-weight: 600; }
.reader-actions a, .notes a { color: var(--action); }
.text-pane { display: flex; flex-direction: column; min-width: 0; height: 100%; background: var(--surface); border: 1px solid var(--line); border-radius: 14px; overflow: hidden; }
.text-pane.fullscreen { position: fixed; inset: 12px; z-index: 30; height: auto; box-shadow: 0 24px 80px var(--shadow); }
.pager { padding: 10px 14px; border-bottom: 1px solid var(--line); background: var(--surface-muted); }
.pager p { color: var(--text-muted); font-size: 13px; }
.pager label { display: inline-flex; align-items: center; gap: 6px; color: var(--subtle); font-size: 12px; }
.pager input { width: 5.5em; height: 34px; border: 1px solid var(--line-strong); border-radius: 8px; padding: 4px 8px; color: var(--text); background: var(--surface); }
.pager button { border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px; padding: 6px 11px; font-size: 12.5px; color: var(--text); }
.text-scroll { overflow: auto; min-height: 240px; max-height: calc(100vh - 240px); flex: 1; padding: 10px 18px 22px; }
.block { margin: 12px 0; scroll-margin: 16px; }
.block-text { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.8; }
.block.located { animation: reader-locate 3s linear forwards; }
.notes, .chat { display: grid; gap: 10px; }
.notes ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 8px; }
.notes li, .chat form { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.answer { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; }
.hint { color: var(--subtle); font-size: 13px; }
textarea { width: 100%; border: 1px solid var(--line-strong); border-radius: 8px; padding: 8px 10px; font: inherit; color: var(--text); background: var(--surface); }
button[type=submit] { background: var(--action); color: var(--on-action); border-radius: 8px; padding: 8px 14px; }
button[type=submit]:not(:disabled):hover { background: var(--action-hover); color: var(--on-action); }
@keyframes reader-locate {
  0%, 70% { background: var(--mark-bg); }
  100% { background: transparent; }
}
@media (prefers-reduced-motion: reduce) {
  .block.located { animation: none; background: var(--mark-bg); outline: 2px solid var(--warning); }
}
</style>
