<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { listFolders } from '../api/organization'
import SearchHitCard from '../components/SearchHit.vue'
import { folderName, readScope, scopeLabel, scopeQuery } from '../components/libraryScope'
import { qaEntry } from '../stores/qa'
import { requestLibraries, type Library } from '../api/libraries'
import { incomingQuery, searchDocuments, type SearchHit, type SearchWarning } from '../api/search'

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

async function showScope() {
  if (!libraryId.value || typeof localStorage === 'undefined') {
    scopeText.value = '已选范围：全部可读库'
    return
  }
  const scope = readScope(localStorage, libraryId.value)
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
    const body: {
      q: string
      kb_ids?: string[]
      doc_type?: string
      date_range?: { start?: string; end?: string }
    } = { q: text }
    if (libraryId.value) body.kb_ids = [libraryId.value]
    if (libraryId.value && typeof localStorage !== 'undefined') {
      Object.assign(body, scopeQuery(readScope(localStorage, libraryId.value)))
    }
    if (docType.value) body.doc_type = docType.value
    if (start.value || end.value) {
      body.date_range = {}
      if (start.value) body.date_range.start = start.value
      if (end.value) body.date_range.end = end.value
    }
    const result = await searchDocuments(body)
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
      <h1>搜索</h1>
      <p class="scope">{{ scopeText }}</p>
      <label>检索范围
        <select v-model="libraryId">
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
.search-page { max-width: 1120px; min-width: 0; }
.heading, .controls { display: flex; flex-wrap: wrap; gap: 12px 16px; align-items: end; }
.heading { justify-content: space-between; margin-bottom: 18px; }
h1 { font-size: 28px; }
label { display: grid; gap: 6px; min-width: 0; color: var(--subtle); font-size: 13px; }
.query { flex: 1 1 280px; }
input, select {
  width: 100%; max-width: 100%; min-width: 0; height: 40px; border: 1px solid var(--line-strong);
  border-radius: 8px; padding: 0 12px; font: inherit; font-size: 14px; color: var(--text); background: var(--surface);
}
button[type=submit] {
  height: 40px; padding: 0 18px; background: var(--action); color: var(--on-action); border-radius: 8px;
}
.summary, .scope { color: var(--subtle); margin: 0 0 2px; overflow-wrap: anywhere; }
.ask { margin-top: 16px; color: var(--subtle); }
@media (max-width: 720px) {
  .heading, .controls { display: grid; }
  h1 { font-size: 22px; }
}
</style>
