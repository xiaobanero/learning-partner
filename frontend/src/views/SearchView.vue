<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import RecentActivity from '../components/RecentActivity.vue'
import { api } from '../api/client'
import { listFolders } from '../api/organization'
import SearchHitCard from '../components/SearchHit.vue'
import { folderName, readScope, scopeLabel, scopeQuery } from '../components/libraryScope'
import { qaEntry } from '../stores/qa'
import { requestLibraries, type Library } from '../api/libraries'
import { incomingQuery, searchDocuments, type SearchHit, type SearchWarning, type SearchRecord, type SearchFilters } from '../api/search'

const route = useRoute()
const router = useRouter()
const libraries = ref<Library[]>([])
const libraryId = ref('')
const docType = ref('')
const start = ref('')
const end = ref('')
const query = ref(incomingQuery(route.query.q))
const hits = ref<SearchHit[]>([])
const warnings = ref<SearchWarning[]>([])
const error = ref('')
const searched = ref(false)
const elapsed = ref(0)
const busy = ref(false)
const scopeText = ref('已选范围：全部可读库')

const types = [
  ['', '全部类型'],
  ['pdf', 'PDF'],
  ['docx', 'DOCX'],
  ['md', 'Markdown'],
  ['txt', 'TXT'],
  ['html', 'HTML'],
  ['csv', 'CSV'],
  ['xlsx', 'XLSX'],
  ['pptx', 'PPTX'],
]

const records = ref<SearchRecord[]>([])
const historyError = ref('')
const restored = ref<SearchFilters>()
const history = computed(() => records.value.map(({ id, filters, hit_count, created_at }) => {
  const names = filters.kb_ids?.map(key => libraries.value.find(kb => kb.id === key)?.name).join('、')
  const info = [names || '全部可读库', filters.doc_type?.toUpperCase(), filters.tags?.join('、'),
    filters.date_range?.start, filters.date_range?.end, '上次 ' + hit_count + ' 条'].filter(Boolean).join(' · ')
  return { id, label: filters.q, info, created_at }
}))

async function loadHistory() {
  try {
    records.value = await api<SearchRecord[]>('/api/v1/search/history')
    historyError.value = ''
  } catch (failure) { historyError.value = (failure as Error).message }
}

async function removeRecord(id: string) {
  if (!window.confirm('删除这条搜索记录？')) return
  try {
    await api('/api/v1/search/history/' + id, 'DELETE')
    await loadHistory()
  } catch (failure) { historyError.value = (failure as Error).message }
}

async function replay(id: string) {
  const filters = records.value.find(row => row.id === id)?.filters
  if (!filters || busy.value) return
  query.value = filters.q
  libraryId.value = filters.kb_ids?.[0] || ''
  docType.value = filters.doc_type || ''
  start.value = filters.date_range?.start || ''
  end.value = filters.date_range?.end || ''
  restored.value = filters
  void showScope()
  await run()
}

async function showScope() {
  if (!libraryId.value || typeof localStorage === 'undefined') {
    scopeText.value = '已选范围：全部可读库'
    return
  }
  const scope = restored.value
    ? { folderId: restored.value.folder_id || '', tags: restored.value.tags || [] }
    : readScope(localStorage, libraryId.value)
  let name = scope.folderId === 'uncategorized' ? '未分类' : ''
  if (scope.folderId && scope.folderId !== 'uncategorized') {
    try {
      name = folderName((await listFolders(libraryId.value)).folders, scope.folderId)
    } catch {
      name = ''
    }
  }
  scopeText.value = scopeLabel(name, scope.tags)
}

onMounted(async () => {
  try {
    libraries.value = await requestLibraries()
    await loadHistory()
    await showScope()
  } catch (failure) {
    error.value = (failure as Error).message
  }
})
watch(libraryId, () => { void showScope() })

async function run() {
  if (busy.value) return
  error.value = ''
  warnings.value = []
  const text = query.value.trim()
  if (!text) {
    hits.value = []
    searched.value = true
    error.value = '请输入搜索内容'
    return
  }
  busy.value = true
  const started = performance.now()
  try {
    const body: SearchFilters = { q: text }
    if (restored.value) {
      const { kb_ids, folder_id, tags, top_k } = restored.value
      Object.assign(body, { kb_ids, folder_id, tags, top_k })
    } else if (libraryId.value && typeof localStorage !== 'undefined') {
      body.kb_ids = [libraryId.value]
      Object.assign(body, scopeQuery(readScope(localStorage, libraryId.value)))
    }
    if (docType.value) body.doc_type = docType.value
    if (start.value || end.value) {
      body.date_range = {}
      if (start.value) body.date_range.start = start.value
      if (end.value) body.date_range.end = end.value
    }
    const result = await searchDocuments(body)
    void loadHistory()
    hits.value = result.hits
    warnings.value = result.warnings
    searched.value = true
    elapsed.value = Math.max(0, Math.round(performance.now() - started))
  } catch (failure) {
    hits.value = []
    searched.value = false
    error.value = (failure as Error).message || '搜索失败'
  } finally {
    busy.value = false
  }
}

function ask() {
  const target = qaEntry(libraryId.value, query.value)
  void router.push({ path: target.path, query: target.query })
}
</script>

<template>
  <div class="page search-page">
    <div class="heading">
      <div>
        <h1>搜索</h1>
        <p class="scope">{{ scopeText }}</p>
      </div>
      <label>检索范围
        <select v-model="libraryId" @change="restored = undefined">
          <option value="">全部可读库</option>
          <option v-for="item in libraries" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
      </label>
    </div>
    <form class="controls" @submit.prevent="run">
      <label class="query">搜索内容
        <input v-model="query" />
      </label>
      <label>文档类型
        <select v-model="docType">
          <option v-for="[value, label] in types" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <label>开始日期
        <input v-model="start" type="date" />
      </label>
      <label>结束日期
        <input v-model="end" type="date" />
      </label>
      <button type="submit" :disabled="busy">搜索</button>
      <p v-if="searched && !error" class="summary">结果 {{ hits.length }} 条 · 耗时 {{ elapsed }}ms</p>
    </form>
    <RecentActivity title="搜索历史" :items="history" :error="historyError" :disabled="busy"
      @pick="replay" @remove="removeRecord" />
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-for="item in warnings" :key="item.kb_id" role="status">
      {{ item.name }} 的向量模型暂不兼容，重建索引后可参与同一排序。
    </p>
    <p v-if="searched && !error && !hits.length" role="status">没有找到相关片段</p>
    <SearchHitCard v-for="hit in hits" :key="hit.chunk_id" :hit="hit" />
    <button class="ask" type="button" @click="ask">以此问题去问答</button>
  </div>
</template>

<style scoped>
.search-page { max-width: 1120px; min-width: 0; display: grid; gap: 14px; }
.heading, .controls { display: flex; flex-wrap: wrap; gap: 12px 16px; align-items: end; }
.heading { justify-content: space-between; margin-bottom: 2px; align-items: center; }
.heading > div { min-width: 0; }
.heading > label { width: min(240px, 100%); }
h1 { font-size: 26px; }
.scope { margin: 6px 0 0; font-size: 13px; color: var(--subtle); }
label { display: grid; gap: 6px; min-width: 0; color: var(--subtle); font-size: 12px; font-weight: 500; }
.query { flex: 1 1 300px; }
input, select {
  width: 100%; max-width: 100%; min-width: 0; height: 40px; border: 1px solid var(--line-strong);
  border-radius: 9px; padding: 0 12px; font: inherit; font-weight: 400; font-size: 14px;
  color: var(--text); background: var(--surface);
}
.controls {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 16px; align-items: end; box-shadow: 0 1px 2px var(--shadow);
}
.controls label:not(.query) { flex: 1 1 140px; max-width: 190px; }
button[type=submit] {
  height: 40px; padding: 0 22px; background: var(--action); color: var(--on-action); border-radius: 9px;
  font-weight: 600; border: 1px solid var(--action);
}
button[type=submit]:not(:disabled):hover { background: var(--action-hover); color: var(--on-action); }
.summary { color: var(--subtle); margin: 0 0 2px; font-size: 13px; overflow-wrap: anywhere; }
.ask {
  margin-top: 4px; color: var(--action); background: var(--action-soft); border: 1px solid var(--chip-line);
  border-radius: 9px; padding: 8px 14px; font-size: 13px; width: fit-content;
}
.ask:hover { background: var(--action-soft); color: var(--action-hover); }
@media (max-width: 720px) {
  .heading, .controls { display: grid; }
  .heading { align-items: start; }
  .controls label:not(.query) { max-width: none; }
  h1 { font-size: 22px; }
  button[type=submit] { width: 100%; justify-content: center; }
}
</style>
