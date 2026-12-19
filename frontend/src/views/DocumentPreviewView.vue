<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, FileText } from 'lucide-vue-next'
import { loadContent, type DocumentContent } from '../api/documents'
import { createNote } from '../api/notes'

const route = useRoute()
const router = useRouter()
const content = ref<DocumentContent>()
const error = ref('')
const busy = ref(false)

async function writeNote() {
  if (!content.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const created = await createNote({
      title: `${content.value.title} 的笔记`,
      markdown: '',
      parent_document_id: String(route.params.id),
    })
    await router.push('/notes/' + created.id)
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function load() {
  try {
    content.value = await loadContent(String(route.params.id))
    error.value = ''
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

onMounted(load)
</script>

<template>
  <div class="page preview">
    <RouterLink class="return" to="/libraries"><ArrowLeft />返回知识库</RouterLink>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="!content">正在读取原文…</p>
    <article v-else>
      <div class="preview-head">
        <h1>{{ content.title }}</h1>
        <button type="button" :disabled="busy" @click="writeNote"><FileText />写笔记</button>
      </div>
      <section v-for="(item, index) in content.locations" :key="index">
        <p class="where">{{ item.page ? `第 ${item.page} 页` : (item.section || '章节') }}</p>
        <pre>{{ item.text }}</pre>
      </section>
    </article>
  </div>
</template>

<style scoped>
.return { color: var(--action); gap: 7px; width: fit-content; margin-bottom: 18px; }
article { background: var(--surface); border: 1px solid var(--line); border-radius: 16px; padding: 24px; }
.preview-head { display: flex; gap: 16px; align-items: flex-start; justify-content: space-between; }
h1 { overflow-wrap: anywhere; margin-bottom: 18px; }
.preview-head button { color: var(--action); gap: 6px; white-space: nowrap; }
.where { color: var(--subtle); font-size: 13px; margin: 16px 0 6px; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; line-height: 1.7; }
</style>
