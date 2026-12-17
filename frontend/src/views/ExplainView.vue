<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  emptyExplain, reduceExplain, saveExplainNote, streamExplain,
  type ExplainLevel, type ExplainScope, type ExplainState,
} from '../api/explain'
import ExplanationResult from '../components/ExplanationResult.vue'

const route = useRoute()
const router = useRouter()
const state = ref<ExplainState>(emptyExplain())
const notice = ref('')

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
  const scope = state.value.scope && state.value.scope.document_id === queryValue('document_id')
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
  if (queryValue('document_id')) void generate()
})
</script>

<template>
  <div class="page explain-page">
    <h1>深度讲解</h1>
    <p v-if="notice" role="status">{{ notice }}</p>
    <ExplanationResult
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
