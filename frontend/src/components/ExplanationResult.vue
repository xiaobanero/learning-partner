<script setup lang="ts">
import { LEVELS, followupHref, type ExplainLevel, type ExplainSection, type ExplainSource } from '../api/explain'

defineProps<{
  level: ExplainLevel
  generating: boolean
  error: string
  sections: ExplainSection[]
  followups: string[]
  sources: ExplainSource[]
  skillLabel: string
  kbId?: string
  documentId?: string
}>()

const emit = defineEmits<{
  level: [level: ExplainLevel]
  retry: []
  copy: []
  save: []
  follow: [question: string]
}>()
</script>

<template>
  <section class="explanation" aria-label="深度讲解结果">
    <div class="toolbar">
      <div role="radiogroup" aria-label="讲解水平">
        <label v-for="item in LEVELS" :key="item">
          <input
            type="radio"
            name="explain-level"
            :value="item"
            :checked="level === item"
            @change="emit('level', item)"
          />
          {{ item }}
        </label>
      </div>
      <p v-if="skillLabel">技能 {{ skillLabel }}</p>
    </div>
    <p v-if="generating" role="status">生成中</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <article v-for="section in sections" :key="section.heading">
      <h2>{{ section.heading }}</h2>
      <p class="body">{{ section.text }}</p>
    </article>
    <div v-if="followups.length" class="followups">
      <h2>延伸追问</h2>
      <RouterLink
        v-for="question in followups"
        :key="question"
        :to="kbId && documentId ? followupHref(kbId, documentId, question) : ''"
        @click="emit('follow', question)"
      >{{ question }}</RouterLink>
    </div>
    <div v-if="sources.length" class="sources">
      <h2>来源</h2>
      <p v-for="source in sources" :key="(source.chunk_id || '') + (source.title || '')">
        <RouterLink
          v-if="source.document_id"
          :to="'/reader/' + source.document_id + (source.chunk_id ? '?chunk=' + source.chunk_id : '')"
        >{{ source.title || '打开原文' }}</RouterLink>
        <span v-if="source.excerpt">{{ source.excerpt }}</span>
      </p>
    </div>
    <div class="actions">
      <button type="button" @click="emit('retry')">重试</button>
      <button type="button" @click="emit('copy')">复制</button>
      <button type="button" @click="emit('save')">存为笔记</button>
    </div>
  </section>
</template>

<style scoped>
.explanation { display: grid; gap: 12px; min-width: 0; }
.toolbar, .actions, .followups { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.toolbar p, .sources span { color: var(--subtle); font-size: 13px; }
h2 { font-size: 16px; margin: 0; }
.body { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; margin: 6px 0 0; }
button, a { border: 1px solid var(--line); background: var(--surface); border-radius: 8px; padding: 6px 10px; color: inherit; }
.sources p { display: grid; gap: 4px; overflow-wrap: anywhere; }
</style>
