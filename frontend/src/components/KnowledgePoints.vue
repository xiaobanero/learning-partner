<script setup lang="ts">
import type { QaSource } from '../api/qa'
import { pointGroups, pointHref, pointTitle, type PointMessage } from './knowledgePoints'

const props = defineProps<{
  messages: PointMessage[]
  libraryId: string
  saved: Record<string, string>
  saving: string
}>()

const emit = defineEmits<{ favorite: [key: string, source: QaSource] }>()

const labels: Record<string, string> = { kb: '知识库', web: '联网', common: '常识' }

function groups() {
  return pointGroups(props.messages)
}

async function copyExcerpt(text: string) {
  if (!text) return
  await navigator.clipboard.writeText(text).catch(() => undefined)
}
</script>

<template>
  <section class="points" aria-label="检索要点">
    <h2>检索要点</h2>
    <p v-if="!messages.length" class="empty">提出问题后，检索到的要点会按问题列在这里。</p>
    <section v-for="group in groups()" :key="group.key" class="group">
      <h3>{{ group.question }}</h3>
      <p v-if="group.mode" class="meta">{{ labels[group.mode] || group.mode }}</p>
      <p v-if="group.empty" class="empty">{{ group.empty }}</p>
      <ol v-else>
        <li v-for="point in group.points" :key="point.key">
          <p class="title">{{ point.order }}. {{ pointTitle(point.source) }}</p>
          <p v-if="point.excerpt" class="excerpt">{{ point.excerpt }}</p>
          <p v-else class="empty">这条没有可显示的摘录。</p>
          <p class="meta">
            <span v-if="point.source.page_no">第 {{ point.source.page_no }} 页</span>
            <span v-if="point.source.score != null">相关度 {{ Number(point.source.score).toFixed(2) }}</span>
          </p>
          <div class="row">
            <RouterLink v-if="point.source.document_id" :to="pointHref(point.source)">打开原文</RouterLink>
            <a v-else-if="point.source.url" :href="point.source.url" target="_blank" rel="noopener noreferrer">打开网页</a>
            <button type="button" :disabled="!point.excerpt" @click="copyExcerpt(point.excerpt)">复制摘录</button>
            <button
              type="button"
              :disabled="saving === point.key || Boolean(saved[point.key])"
              @click="emit('favorite', point.key, point.source)"
            >收藏这条要点</button>
            <RouterLink v-if="saved[point.key]" :to="'/notes/' + saved[point.key]">已存为笔记</RouterLink>
          </div>
        </li>
      </ol>
    </section>
  </section>
</template>

<style scoped>
.points { display: grid; align-content: start; gap: 12px; min-width: 0; height: 100%; overflow: auto; }
h2 { font-size: 16px; }
.group { display: grid; gap: 6px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
h3 { font-size: 14px; overflow-wrap: anywhere; }
ol { margin: 0; padding: 0; list-style: none; display: grid; gap: 10px; }
li { display: grid; gap: 4px; min-width: 0; }
.title { font-weight: 600; overflow-wrap: anywhere; }
.excerpt { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; }
.meta, .empty { color: var(--subtle); font-size: 13px; }
.meta { display: flex; flex-wrap: wrap; gap: 8px; }
.row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
a { color: var(--action); }
</style>
