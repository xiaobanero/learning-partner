<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  emptyExplain, reduceExplain, saveExplainNote, streamExplain,
  type ExplainLevel, type ExplainScope, type ExplainState,
} from '../api/explain'
import { api } from '../api/client'
import RecentActivity from '../components/RecentActivity.vue'
import ExplanationResult from '../components/ExplanationResult.vue'

const route = useRoute()
const router = useRouter()
const state = ref<ExplainState>(emptyExplain())
const notice = ref('')

interface ExplainRecord {
  id: string
  target: ExplainScope['target']
  level: ExplainLevel
  title: string
  created_at: string
  status: string
  preview: string
}

interface SavedExplain extends ExplainRecord {
  scope: ExplainScope
  kb_id: string
  skill_id: string
  skill_version: string
  sections: ExplainState['sections']
  followups: string[]
  sources: ExplainState['sources']
}

const targets = { document: '整篇', selection: '选区', chunk: '片段' }
const loading = ref(false)
const records = ref<ExplainRecord[]>([])
const historyError = ref('')
const history = computed(() => records.value.map(row => ({
  id: row.id, created_at: row.created_at, label: row.title,
  info: [targets[row.target], row.level, row.preview?.replace(/^## 一句话概括\s*/, '').slice(0, 46)].join(' · '),
})))

async function loadHistory() {
  try {
    records.value = (await api<ExplainRecord[]>('/api/v1/explain')).filter(row => row.status === 'done')
    historyError.value = ''
  } catch (failure) { historyError.value = (failure as Error).message }
}

async function openRecord(id: string) {
  if (state.value.generating || loading.value) return
  notice.value = ''
  loading.value = true
  state.value = emptyExplain()
  try {
    const row = await api<SavedExplain>('/api/v1/explain/' + encodeURIComponent(id))
    if (row.status !== 'done') throw new Error('该条讲解还未完成')
    state.value = {
      ...emptyExplain(row.level), id, scope: row.scope, kbId: row.kb_id,
      sections: row.sections, followups: row.followups, sources: row.sources,
      skillLabel: row.skill_id + ' ' + row.skill_version,
    }
    await router.replace({ path: '/explain', query: { history: id } })
  } catch (failure) { notice.value = (failure as Error).message }
  finally { loading.value = false }
}

async function removeRecord(id: string) {
  if (!window.confirm('删除这条讲解记录？已保存的笔记会保留。')) return
  try {
    await api('/api/v1/explain/' + id, 'DELETE')
    if (state.value.id === id) {
      state.value = emptyExplain()
      await router.replace('/explain')
    }
    await loadHistory()
  } catch (failure) { historyError.value = (failure as Error).message }
}

function queryValue(name: string) {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}

function scopeFor(level: ExplainLevel): ExplainScope | null {
  const documentId = queryValue('document_id')
  if (!documentId) return null
  const target = queryValue('target') === 'chunk' ? 'chunk' : 'document'
  return {
    target,
    document_id: documentId,
    chunk_id: queryValue('chunk_id') || null,
    level,
    text: null,
  }
}

async function generate(level: ExplainLevel = state.value.level) {
  if (state.value.generating || loading.value) return
  const scope = state.value.scope
    ? { ...state.value.scope, level }
    : scopeFor(level)
  if (!scope?.document_id) {
    state.value = { ...emptyExplain(level), error: '请从资料、搜索或阅读页开始讲解' }
    return
  }
  notice.value = ''
  state.value = { ...emptyExplain(level), generating: true, scope }
  try {
    await streamExplain(scope, (event, data) => {
      state.value = reduceExplain(state.value, event, data)
    })
    if (state.value.generating) state.value = { ...state.value, generating: false }
    if (state.value.id && !state.value.error) {
      void loadHistory()
      if (route.path === '/explain') {
        await router.replace({ path: '/explain', query: { ...route.query, history: state.value.id } })
      }
    }
  } catch (failure) {
    state.value = reduceExplain(state.value, 'error', {
      message: (failure as Error).message,
      retryable: true,
      scope,
    })
  }
}

async function copy() {
  const text = state.value.sections.map(section => `${section.heading}\n${section.text}`).join('\n\n')
  await navigator.clipboard?.writeText(text).catch(() => undefined)
  notice.value = text ? '已复制讲解' : ''
}

async function save() {
  if (!state.value.id) return
  notice.value = ''
  try {
    const note = await saveExplainNote(state.value.id)
    await router.push('/notes/' + note.id)
  } catch (failure) {
    state.value = { ...state.value, error: (failure as Error).message, scope: state.value.scope }
  }
}

onMounted(() => {
  void loadHistory()
  if (queryValue('history')) void openRecord(queryValue('history'))
  else if (queryValue('document_id')) void generate()
})
</script>

<template>
  <div class="page explain-page">
    <h1>深度讲解</h1>
    <RecentActivity title="讲解历史" :items="history" :error="historyError" :active="state.id"
      :expanded="!queryValue('document_id') && !queryValue('history')" :disabled="loading || state.generating"
      @pick="openRecord" @remove="removeRecord" />
    <p v-if="loading" role="status">正在读取讲解…</p>
    <p v-else-if="!state.scope && !notice">从资料页选择整篇讲解，或在阅读器中选中文字开始讲解。</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <ExplanationResult v-if="state.scope || state.error"
      :level="state.level"
      :generating="state.generating"
      :error="state.error"
      :sections="state.sections"
      :followups="state.followups"
      :sources="state.sources"
      :skill-label="state.skillLabel"
      :kb-id="state.kbId"
      :document-id="state.scope?.document_id || queryValue('document_id')"
      @level="generate"
      @retry="generate(state.level)"
      @copy="copy"
      @save="save"
    />
  </div>
</template>

<style scoped>
.explain-page { display: grid; gap: 16px; min-width: 0; }
h1 { font-size: 28px; margin: 0; }
</style>
