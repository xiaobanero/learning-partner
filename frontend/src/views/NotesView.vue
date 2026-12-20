<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { FileText, Plus } from 'lucide-vue-next'
import { createNote, listNotes, type Note } from '../api/notes'
import { useLibraries } from '../stores/libraries'

const router = useRouter()
const libraries = useLibraries()
const notes = ref<Note[]>([])
const title = ref('')
const error = ref('')
const busy = ref(false)

async function load() {
  try {
    notes.value = await listNotes()
    error.value = ''
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

async function create() {
  const library = libraries.current
  if (!library) {
    error.value = '请先在顶栏选择知识库'
    return
  }
  const name = title.value.trim()
  if (!name || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const created = await createNote({ title: name, kb_id: library.id, markdown: '' })
    await router.push('/notes/' + created.id)
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page note-page">
    <h1>我的笔记</h1>
    <p class="lead">笔记只属于当前账号。停止输入后会自动保存，入库后才能被检索。</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <form class="compose" @submit.prevent="create">
      <label>标题<input v-model="title" maxlength="120" required /></label>
      <button class="kb-primary" type="submit" :disabled="busy"><Plus />新建笔记</button>
    </form>
    <p v-if="!notes.length" class="empty">还没有笔记。</p>
    <ul v-else class="note-list">
      <li v-for="note in notes" :key="note.id">
        <RouterLink :to="'/notes/' + note.id"><FileText />{{ note.title }}</RouterLink>
        <span>{{ note.ingest_status }}</span>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.note-page { display: grid; gap: 14px; min-width: 0; }
h1 { font-size: 26px; margin: 0; }
.lead, .empty { color: var(--subtle); line-height: 1.7; margin: 0; font-size: 14px; }
.empty {
  background: var(--surface); border: 1px dashed var(--line-strong); border-radius: 14px;
  padding: 28px 20px; text-align: center;
}
.compose {
  display: flex; gap: 12px; align-items: end; margin: 0; background: var(--surface);
  border: 1px solid var(--line); border-radius: 14px; padding: 16px; box-shadow: 0 1px 2px var(--shadow);
}
label { display: grid; gap: 6px; flex: 1; font-size: 12px; font-weight: 600; color: var(--text-muted); min-width: 0; }
input {
  height: 40px; border: 1px solid var(--line-strong); border-radius: 9px; padding: 0 12px; font: inherit;
  font-weight: 400; font-size: 14px; color: var(--text); background: var(--surface); min-width: 0;
}
.compose .kb-primary { height: 40px; padding: 0 16px; border-radius: 9px; font-size: 14px; }
.note-list {
  list-style: none; padding: 0; margin: 0; background: var(--surface); border: 1px solid var(--line);
  border-radius: 14px; overflow: hidden; box-shadow: 0 1px 2px var(--shadow);
}
.note-list li { display: flex; align-items: center; gap: 12px; padding: 0 16px; }
.note-list li:hover { background: var(--surface-muted); }
.note-list li + li { border-top: 1px solid var(--line-soft); }
.note-list a { flex: 1; min-height: 52px; gap: 9px; min-width: 0; color: var(--text); font-weight: 500; overflow-wrap: anywhere; }
.note-list a:hover { color: var(--action); }
.note-list a svg { color: var(--action); }
.note-list span { color: var(--subtle); font-size: 12px; background: var(--surface-muted); border-radius: 999px; padding: 2px 9px; white-space: nowrap; }
@media (max-width: 768px) {
  .note-page { overflow-x: clip; }
  .compose { flex-direction: column; align-items: stretch; padding: 12px; }
}
</style>
