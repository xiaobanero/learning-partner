<script setup lang="ts">
import { computed } from 'vue'
import { explainHref } from '../api/explain'
import type { SearchHit } from '../api/search'

const props = defineProps<{ hit: SearchHit }>()

const parts = computed(() => {
  const text = props.hit.snippet || ''
  const ranges = (props.hit.highlights || [])
    .map(([start, end]) => [
      Math.max(0, Math.trunc(start)),
      Math.min(text.length, Math.trunc(end)),
    ] as [number, number])
    .filter(([start, end]) => start < end)
    .sort((left, right) => left[0] - right[0])
  const pieces: { text: string; mark: boolean }[] = []
  let cursor = 0
  for (const [start, end] of ranges) {
    if (start < cursor) continue
    if (start > cursor) pieces.push({ text: text.slice(cursor, start), mark: false })
    pieces.push({ text: text.slice(start, end), mark: true })
    cursor = end
  }
  if (cursor < text.length) pieces.push({ text: text.slice(cursor), mark: false })
  return pieces
})
</script>

<template>
  <article class="hit">
    <header>
      <h2>{{ hit.title }}</h2>
      <p>
        <span v-if="hit.page_no">P{{ hit.page_no }}</span>
        <span>相似度 {{ Number(hit.score).toFixed(2) }}</span>
      </p>
    </header>
    <p class="snippet">
      <template v-for="(part, index) in parts" :key="index">
        <mark v-if="part.mark">{{ part.text }}</mark>
        <span v-else>{{ part.text }}</span>
      </template>
    </p>
    <div class="actions">
      <RouterLink :to="'/reader/' + hit.document_id + '?chunk=' + hit.chunk_id">定位原文</RouterLink>
      <RouterLink :to="explainHref(hit.document_id, hit.chunk_id)">讲解这段</RouterLink>
      <RouterLink :to="{ path: '/qa', query: { kb_id: hit.kb_id, document_id: hit.document_id, from_search: '1' } }">围绕此资料提问</RouterLink>
    </div>
  </article>
</template>

<style scoped>
.hit {
  background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 16px 18px;
  margin-top: 12px; min-width: 0; max-width: 100%;
}
header { display: flex; gap: 12px; justify-content: space-between; align-items: baseline; flex-wrap: wrap; }
h2 { font-size: 16px; overflow-wrap: anywhere; min-width: 0; }
header p { color: var(--subtle); font-size: 13px; display: flex; gap: 10px; white-space: nowrap; }
.snippet { margin: 10px 0; line-height: 1.7; overflow-wrap: anywhere; }
mark { background: var(--mark-bg); color: inherit; overflow-wrap: anywhere; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; }
.actions a { color: var(--action); }
</style>
