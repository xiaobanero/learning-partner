<script setup lang="ts">
import type { QaSource } from '../api/qa'

defineProps<{ mode: string; sources: QaSource[] }>()

const labels: Record<string, string> = { kb: '知识库', web: '联网', common: '常识' }

function readerLink(source: QaSource) {
  const path = '/reader/' + source.document_id
  return source.chunk_id ? `${path}?chunk=${source.chunk_id}` : path
}
</script>

<template>
  <div class="sources">
    <p>来源：知识库、联网、常识</p>
    <p v-if="mode">当前来源：{{ labels[mode] || mode }}</p>
    <p v-for="(source, index) in sources" :key="index" class="cite">
      <RouterLink v-if="source.document_id" :to="readerLink(source)">
        {{ source.title }}<span v-if="source.page_no"> P{{ source.page_no }}</span>
        <span v-if="source.score != null"> {{ Number(source.score).toFixed(2) }}</span>
      </RouterLink>
      <span v-else>{{ source.title }} {{ source.url }}</span>
    </p>
  </div>
</template>

<style scoped>
.sources, .cite { min-width: 0; overflow-wrap: anywhere; }
.sources { color: var(--subtle); font-size: 13px; display: grid; gap: 6px; margin-top: 8px; }
a { color: var(--action); }
</style>
