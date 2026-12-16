<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowLeft } from 'lucide-vue-next'
import { loadContent, type DocumentContent } from '../api/documents'

const route = useRoute()
const content = ref<DocumentContent>()
const error = ref('')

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
      <h1>{{ content.title }}</h1>
      <section v-for="(item, index) in content.locations" :key="index">
        <p class="where">{{ item.page ? `第 ${item.page} 页` : (item.section || '章节') }}</p>
        <pre>{{ item.text }}</pre>
      </section>
    </article>
  </div>
</template>

<style scoped>
.return { color: var(--action); gap: 7px; width: fit-content; margin-bottom: 18px; }
article { background: white; border: 1px solid var(--line); border-radius: 16px; padding: 24px; }
h1 { overflow-wrap: anywhere; margin-bottom: 18px; }
.where { color: var(--subtle); font-size: 13px; margin: 16px 0 6px; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; line-height: 1.7; }
</style>
