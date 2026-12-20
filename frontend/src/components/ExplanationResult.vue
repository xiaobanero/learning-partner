<script setup lang="ts">
import { LEVELS, followupHref, type ExplainLevel, type ExplainSection, type ExplainSource } from '../api/explain'

import { computed } from 'vue'
import { ArrowUpRight, BookOpen, CircleAlert, Lightbulb, ListOrdered, MessagesSquare, Quote } from 'lucide-vue-next'
import { explanationPoints } from './explanationPoints'

const props = defineProps<{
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

const blocks = computed(() => props.sections
  .filter(section => section.heading !== '延伸追问' || !props.followups.length)
  .map(section => ({
    heading: section.heading,
    points: explanationPoints(section.text, section.heading === '逐段拆解'),
  })))

const icons: Record<string, typeof Quote> = {
  一句话概括: Quote, 逐段拆解: ListOrdered, 类比与例子: Lightbulb,
  易错点与常见误解: CircleAlert, 延伸追问: MessagesSquare,
}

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
    <article v-for="block in blocks" :key="block.heading" class="section-card" :data-topic="block.heading">
      <h2><component :is="icons[block.heading] || BookOpen" aria-hidden="true" />{{ block.heading }}</h2>
      <ol class="point-list">
        <li v-for="(point, index) in block.points" :key="index" class="point">
          <span v-if="block.heading !== '一句话概括'" aria-hidden="true" class="number">{{ index + 1 }}</span>
          <div>
            <h3 v-if="point.title">{{ point.title.replaceAll('**', '') }}</h3>
            <p class="body"><template v-for="(part, i) in point.body.split(/(\*\*[^*\n]+\*\*)/g)" :key="i"><strong v-if="i % 2">{{ part.slice(2, -2) }}</strong><template v-else>{{ part }}</template></template></p>
          </div>
        </li>
      </ol>
    </article>
    <article v-if="followups.length" class="section-card followups">
      <h2><MessagesSquare aria-hidden="true" />延伸追问</h2>
      <RouterLink
        v-for="question in followups"
        :key="question"
        :to="kbId && documentId ? followupHref(kbId, documentId, question) : ''"
        @click="emit('follow', question)"
      ><span>{{ question }}</span><ArrowUpRight aria-hidden="true" /></RouterLink>
    </article>
    <div v-if="sources.length" class="sources">
      <h2><BookOpen aria-hidden="true" />来源</h2>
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
      <button type="button" class="save" @click="emit('save')">存为笔记</button>
    </div>
  </section>
</template>

<style scoped>
.explanation { display: grid; gap: 16px; min-width: 0; grid-template-columns: minmax(0, 1fr); container-type: inline-size; }
.toolbar, .actions, .toolbar [role=radiogroup] { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.toolbar { justify-content: space-between; }
.toolbar label { cursor: pointer; display: inline-flex; align-items: center; gap: 4px; }
.toolbar input { accent-color: var(--action); margin: 0; }
.toolbar p, .sources span { color: var(--subtle); font-size: 13px; margin: 0; overflow-wrap: anywhere; }
h2 { display: flex; align-items: center; gap: 9px; font-size: 17px; line-height: 1.5; margin: 0; }
svg { width: 19px; height: 19px; color: var(--accent, var(--action)); flex-shrink: 0; }
.section-card, .sources {
  --accent: var(--action); --tint: var(--action-soft);
  min-width: 0; padding: 18px; border-radius: 14px; border: 1px solid var(--line);
  background: var(--surface); display: grid; gap: 13px; overflow-wrap: anywhere;
}
.section-card[data-topic="一句话概括"] { background: var(--intro-bg); border-color: var(--intro-line); border-left: 4px solid var(--action); gap: 7px; }
[data-topic="一句话概括"] h2 { color: var(--action); font-size: 15px; }
[data-topic="一句话概括"] .point { padding: 0; border: 0; background: transparent; font-size: 17px; font-weight: 550; }
[data-topic="类比与例子"] { --accent: var(--teal); --tint: var(--teal-bg); }
[data-topic="易错点与常见误解"] { --accent: var(--warning); --tint: var(--warning-bg); }
[data-topic="易错点与常见误解"] .point { border-color: var(--warning-line); background: var(--warning-bg); }
[data-topic="易错点与常见误解"] .number { background: var(--surface); }
.point-list { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; min-width: 0; }
.point { display: flex; align-items: flex-start; gap: 12px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-muted); padding: 14px; }
.point > div { min-width: 0; }
.number {
  flex: 0 0 25px; height: 25px; display: grid; place-items: center; border-radius: 7px;
  background: var(--tint); color: var(--accent); font-size: 13px; font-weight: 700;
}
h3 { font-size: 16px; margin: 0 0 5px; line-height: 1.6; }
.body { white-space: pre-wrap; line-height: 1.8; margin: 0; }
h3 + .body { color: var(--text-muted); }
.body strong { color: var(--text); }
.followups { --accent: var(--purple); gap: 9px; }
.followups a { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 11px 13px; text-decoration: none; }
.followups a:hover, .followups a:focus-visible { background: var(--purple-bg); border-color: var(--accent); }
button, a { border: 1px solid var(--line); background: var(--surface); border-radius: 8px; padding: 7px 12px; color: inherit; }
button { font: inherit; cursor: pointer; }
button:hover { background: var(--surface-muted); }
.save { background: var(--action); border-color: var(--action); color: var(--on-action); }
.save:hover { background: var(--action-hover); }
.sources { gap: 8px; }
.sources p { display: grid; gap: 4px; margin: 0; }
.sources a { padding: 0; border: none; color: var(--action); font-size: 14px; }
@container (min-width: 660px) {
  [data-topic="类比与例子"] .point-list { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@container (max-width: 480px) {
  .section-card, .sources { padding: 12px; }
  .point { padding: 10px; gap: 8px; }
}
</style>
