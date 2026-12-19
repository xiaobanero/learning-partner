<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { MdEditor, MdPreview, NormalToolbar } from 'md-editor-v3'
import 'md-editor-v3/lib/style.css'
import {
  createAutosave, draftAfterSave, handleEditorKey, sanitizePreview, saveLabel, togglePreview,
  type EditorMode, type SaveState,
} from './noteEditor'
import {
  deleteNote, downloadNote, ingestNote, loadNote, NoteRequestError, saveNote, uploadAttachment,
  type Note,
} from '../api/notes'
import { useTheme } from '../stores/theme'

const route = useRoute()
const router = useRouter()
const theme = useTheme()
const toolbars = [
  'title', 'bold', 'italic', 'strikeThrough', '-',
  'unorderedList', 'orderedList', 'quote', 'code', 'table', 'link', 'image', 0, '-',
  'revoke', 'next',
] as const
const narrow = typeof window !== 'undefined' && window.matchMedia('(max-width: 768px)').matches
const mode = ref<EditorMode>(narrow ? 'edit' : 'split')
const markdown = ref('')
const title = ref('')
const version = ref(0)
const status = ref<SaveState>('idle')
const ingest = ref<Note['ingest_status']>('未入库')
const parent = ref<Note['parent']>(null)
const children = ref<Note['children']>([])
const conflict = ref(false)
const error = ref('')
const notice = ref('')
const focused = ref(false)
const ready = ref(false)
const editorRoot = ref<HTMLElement>()
const confirm = ref<HTMLDialogElement>()
const noteId = computed(() => String(route.params.id || ''))
const words = computed(() => Array.from(markdown.value.replace(/\s+/g, '')).length)
let silent = false
let chain = Promise.resolve()

const saver = createAutosave(text => { void enqueue(text) })

async function show(note: Note) {
  silent = true
  title.value = note.title
  markdown.value = note.markdown
  version.value = note.draft_version
  ingest.value = note.ingest_status
  parent.value = note.parent
  children.value = note.children
  await nextTick()
  silent = false
}

async function load() {
  ready.value = false
  error.value = ''
  conflict.value = false
  try {
    await show(await loadNote(noteId.value))
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    ready.value = true
  }
}

async function persist(text: string) {
  status.value = 'saving'
  try {
    const saved = await saveNote(noteId.value, {
      base_version: version.value, markdown: text, title: title.value,
    })
    const next = draftAfterSave(text, { ok: true, markdown: saved.markdown })
    version.value = saved.draft_version
    title.value = saved.title
    ingest.value = saved.ingest_status
    parent.value = saved.parent
    children.value = saved.children
    if (markdown.value !== next.text) {
      silent = true
      markdown.value = next.text
      await nextTick()
      silent = false
    }
    status.value = 'saved'
    conflict.value = false
    error.value = ''
  } catch (failure) {
    const request = failure as NoteRequestError
    const next = draftAfterSave(text, {
      ok: false, status: request.status || 0, markdown: '',
    })
    status.value = next.state
    conflict.value = next.conflict
    error.value = next.conflict ? '' : request.message
  }
}

function enqueue(text: string) {
  chain = chain.then(() => persist(text)).catch(() => undefined)
  return chain
}

watch(markdown, value => {
  if (!ready.value || silent) return
  saver.touch(value)
})
watch(noteId, () => { void load() }, { immediate: true })

function onKey(event: KeyboardEvent) {
  const handled = handleEditorKey(event, focused.value || editorRoot.value?.contains(event.target as Node) === true, {
    save() { saver.cancel(); void enqueue(markdown.value) },
    togglePreview() { mode.value = togglePreview(mode.value) },
    pastePlain() { void pastePlain() },
  })
  if (handled) {
    event.preventDefault()
    event.stopPropagation()
  }
}

async function pastePlain() {
  const text = await navigator.clipboard.readText().catch(() => '')
  if (!text) return
  document.execCommand('insertText', false, text)
}

function leave(event: FocusEvent) {
  const next = event.relatedTarget
  if (next instanceof Node && editorRoot.value?.contains(next)) return
  focused.value = false
}

function insertRule() {
  markdown.value = `${markdown.value.replace(/\s*$/, '')}\n\n---\n`
}

async function uploadImages(files: File[], callback: (urls: string[]) => void) {
  try {
    const urls = []
    for (const file of files) urls.push((await uploadAttachment(noteId.value, file)).url)
    callback(urls)
  } catch (failure) {
    error.value = (failure as Error).message
    callback([])
  }
}

async function publish() {
  saver.cancel()
  await enqueue(markdown.value)
  if (status.value === 'failed') return
  try {
    const result = await ingestNote(noteId.value)
    notice.value = result.message === '内容无变化' ? '内容无变化' : ''
    await show(result.data)
    if (result.data.ingest_status === '排队中') await follow()
  } catch (failure) {
    error.value = (failure as Error).message
    ingest.value = '失败'
  }
}

async function follow() {
  for (let attempt = 0; attempt < 30; attempt += 1) {
    await new Promise(resolve => setTimeout(resolve, 400))
    const current = await loadNote(noteId.value)
    await show(current)
    if (current.ingest_status !== '排队中') return
  }
}

async function reload() {
  conflict.value = false
  await load()
}

async function remove() {
  confirm.value?.close()
  await deleteNote(noteId.value)
  await router.push('/notes')
}
</script>

<template>
  <div class="page note-page">
    <p v-if="error" role="alert">{{ error }}</p>
    <header class="note-bar">
      <input v-model="title" aria-label="笔记标题" />
      <div class="modes" role="group" aria-label="编辑视图">
        <button type="button" :aria-pressed="mode === 'edit'" @click="mode = 'edit'">编辑</button>
        <button type="button" :aria-pressed="mode === 'split'" @click="mode = 'split'">分栏</button>
        <button type="button" :aria-pressed="mode === 'preview'" @click="mode = 'preview'">预览</button>
      </div>
      <button type="button" @click="saver.cancel(); enqueue(markdown)">保存</button>
      <button type="button" @click="publish">入库</button>
      <button type="button" @click="downloadNote(noteId)">导出 .md</button>
      <button type="button" @click="confirm?.showModal()">删除</button>
    </header>
    <p class="meta">
      <span class="badge">{{ ingest }}</span>
      <span role="status">{{ saveLabel(status) }}</span>
      <span v-if="notice">{{ notice }}</span>
      <span>字数 {{ words }}</span>
    </p>
    <p v-if="conflict" role="alert" class="conflict">
      笔记已在其他窗口更新。当前输入已保留。
      <button type="button" @click="reload">重新加载</button>
    </p>
    <p v-if="parent" class="source">来源：{{ parent.title }}</p>
    <div
      ref="editorRoot"
      class="note-editor"
      :class="'mode-' + mode"
      @keydown.capture="onKey"
      @focusin="focused = true"
      @focusout="leave"
    >
      <MdEditor
        v-if="mode !== 'preview'"
        v-model="markdown"
        language="zh-CN"
        :theme="theme.resolved"
        :toolbars="[...toolbars]"
        :footers="['markdownTotal']"
        :preview="mode === 'split'"
        :sanitize="sanitizePreview"
        :on-upload-img="uploadImages"
      >
        <template #defToolbars>
          <NormalToolbar title="分割线" :on-click="insertRule">—</NormalToolbar>
        </template>
      </MdEditor>
      <MdPreview v-else v-model="markdown" language="zh-CN" :theme="theme.resolved" :sanitize="sanitizePreview" />
    </div>
    <section v-if="children.length" aria-label="子笔记">
      <h2>子笔记</h2>
      <ul>
        <li v-for="child in children" :key="child.id">
          <RouterLink :to="'/notes/' + child.id">{{ child.title }}</RouterLink>
        </li>
      </ul>
    </section>
    <dialog ref="confirm" class="kb-dialog">
      <h2>删除笔记</h2>
      <p>删除后，这篇笔记、附件和已入库内容会立即从学习页面消失。记录仍会保留。</p>
      <footer>
        <button type="button" @click="confirm?.close()">取消</button>
        <button type="button" class="kb-primary" @click="remove">确认删除</button>
      </footer>
    </dialog>
  </div>
</template>

<style scoped>
.note-bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 10px; }
.note-bar input {
  flex: 1; min-width: 180px; height: 40px; border: 1px solid var(--line-strong); border-radius: 8px; padding: 0 12px; font: inherit;
}
.modes { display: flex; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
.modes button[aria-pressed="true"] { background: var(--action-soft); color: var(--action); }
.meta, .source { display: flex; gap: 12px; align-items: center; color: var(--subtle); margin: 8px 0 12px; }
.badge { border: 1px solid var(--line); border-radius: 999px; padding: 2px 8px; background: var(--surface); }
.conflict { color: var(--danger); }
.note-editor { width: 100%; min-width: 0; max-width: 100%; }
.note-editor :deep(.md-editor) { height: min(68vh, 640px); max-width: 100%; }
.note-editor :deep(.cm-scroller) { overflow: auto; }
.note-editor :deep(pre) { overflow: auto; max-width: 100%; }
h2 { font-size: 16px; margin: 16px 0 8px; }
section ul { padding-left: 18px; }
@media (min-width: 1440px) {
  .note-editor.mode-split :deep(.md-editor-input-wrapper),
  .note-editor.mode-split :deep(.md-editor-preview-wrapper) { min-width: 0; }
}
@media (max-width: 768px) {
  .note-page { overflow-x: clip; }
  .note-editor :deep(.cm-content),
  .note-editor :deep(.cm-line) { white-space: pre; }
  .note-editor.mode-split :deep(.md-editor-preview-wrapper) { display: none; }
}
</style>
