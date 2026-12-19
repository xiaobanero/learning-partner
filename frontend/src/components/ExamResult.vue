<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  TYPE_LABELS, formatClock, formatScore, sourceHref,
  type AttemptResult, type ResultQuestion,
} from '../api/quiz'

const props = defineProps<{
  result?: AttemptResult | null
  unsubmitted?: boolean
  error?: string
}>()

const emit = defineEmits<{
  'retry-grading': [questionId?: string]
  'skip-grading': [questionId: string]
  'export-markdown': []
  'export-pdf': [columns: number]
  print: [columns: number]
  'retry-wrong': []
  refresh: []
}>()

const printColumns = ref<1 | 2>(1)

const submitted = computed(() =>
  !props.unsubmitted && !props.error
  && Boolean(props.result) && props.result?.status === 'submitted')

function questionId(item: ResultQuestion) {
  return item.question_id || item.id || ''
}

function isUnanswered(value?: string) {
  return !String(value || '').trim()
}

function printExam() {
  emit('print', printColumns.value)
  if (typeof window !== 'undefined' && typeof window.print === 'function') window.print()
}

function statusLabel(item: ResultQuestion) {
  if (item.grading_status === 'pending') return '待评'
  if (item.grading_status === 'skipped') return '已跳过判分'
  return item.is_correct ? '正确' : '错误'
}
</script>

<template>
  <section class="exam-result" aria-label="试卷结果">
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="submitted && result">
      <div class="summary">
        <h2 class="exam-title">{{ result.title }}</h2>
        <h2>得分 {{ formatScore(result.score) }}/{{ formatScore(result.max_score) }}</h2>
        <p v-if="result.duration_s != null">用时 {{ formatClock(result.duration_s) }}</p>
        <p v-if="result.wrong_count" class="wrong-note">⚠ {{ result.wrong_count }} 题已加入错题本</p>
        <p v-if="result.pending_count" class="pending-note">待评 {{ result.pending_count }} 题（不计入错题）</p>
        <p v-if="result.skill_id">
          技能 {{ result.skill_id }} {{ result.skill_version }}
          <span v-if="result.skill_source === 'imported'" class="badge">导入覆盖</span>
        </p>
      </div>
      <div class="result-actions screen-only">
        <button type="button" @click="emit('export-markdown')">导出 Markdown</button>
        <label>打印版式
          <select v-model.number="printColumns" aria-label="打印版式">
            <option :value="1">单栏</option>
            <option :value="2">双栏</option>
          </select>
        </label>
        <button type="button" @click="printExam">打印 / 导出 PDF</button>
        <button type="button" @click="emit('export-pdf', printColumns)">下载 PDF</button>
        <button v-if="result.wrong_count" type="button" @click="emit('retry-wrong')">重做错题</button>
        <button v-if="result.pending_count" type="button" @click="emit('refresh')">刷新批改结果</button>
      </div>
      <div class="exam-content" :class="printColumns === 2 ? 'two-column' : 'single-column'">
        <article
          v-for="item in result.questions"
          :key="questionId(item)"
          class="question"
          :class="{
            pending: item.grading_status === 'pending',
            skipped: item.grading_status === 'skipped',
            correct: item.is_correct === true,
            wrong: item.is_correct === false,
          }"
        >
          <header>
            <h3>{{ item.seq }}. {{ item.stem }}</h3>
            <span class="tag">{{ TYPE_LABELS[item.type] || item.type }}</span>
            <span class="status" :class="item.grading_status === 'graded' ? (item.is_correct ? 'ok' : 'bad') : 'pending'">
              {{ statusLabel(item) }}
            </span>
            <span
              v-if="item.grading_status === 'graded' && item.is_correct === false"
              class="wrongbook-badge"
            >已收录错题本</span>
          </header>
          <ul v-if="item.options?.length" class="options">
            <li v-for="option in item.options" :key="option.key">{{ option.key }}. {{ option.text }}</li>
          </ul>
          <p>你的答案：{{ isUnanswered(item.user_answer) ? '未作答' : item.user_answer }}</p>
          <template v-if="item.grading_status === 'pending'">
            <p class="pending-text">
              {{ item.grading_error || '待评，不计入错题' }}
            </p>
            <div class="row-actions screen-only">
              <button type="button" @click="emit('retry-grading', questionId(item))">重试批改</button>
              <button type="button" @click="emit('skip-grading', questionId(item))">跳过判分</button>
            </div>
          </template>
          <template v-else>
            <p>正确答案：{{ item.correct_answer }}</p>
            <p v-if="item.is_correct !== null && item.is_correct !== undefined">
              得分 {{ formatScore(item.score) }}/{{ formatScore(item.max_score) }}
            </p>
          </template>
          <ul v-if="item.rubric_items?.length" class="rubric" aria-label="评分要点">
            <li v-for="(point, index) in item.rubric_items" :key="index">
              <span>{{ point.met ? '✓' : '✗' }}</span>
              <strong>{{ point.point }}</strong>
              <span v-if="point.reason">：{{ point.reason }}</span>
            </li>
          </ul>
          <p v-if="item.feedback" class="feedback">点评：{{ item.feedback }}</p>
          <p v-if="item.ai_graded" class="ai-note">AI 批改，仅供参考</p>
          <p v-if="item.explanation" class="explanation">解析：{{ item.explanation }}</p>
          <div v-if="item.sources?.length" class="sources">
            <strong>来源：</strong>
            <p v-for="(source, index) in item.sources" :key="index">
              <RouterLink v-if="source.document_id" :to="sourceHref(source)">
                {{ source.title || '打开原文' }}
              </RouterLink>
              <span v-else>{{ source.title }}</span>
              <span v-if="source.section"> · {{ source.section }}</span>
              <span v-if="source.snippet"> · {{ source.snippet }}</span>
            </p>
          </div>
        </article>
      </div>
    </template>
    <div v-else class="unsubmitted">
      <p role="status">尚未交卷</p>
      <p>交卷后可查看答案与错题收录。</p>
    </div>
  </section>
</template>

<style scoped>
.exam-result { display: grid; gap: 14px; min-width: 0; }
.summary { display: flex; flex-wrap: wrap; gap: 12px; align-items: baseline; }
.summary h2 { margin: 0; font-size: 20px; }
.summary p { margin: 0; color: var(--subtle); }
.wrong-note { color: var(--warning); font-weight: 600; }
.pending-note { color: var(--warning); }
.badge {
  border: 1px solid var(--chip-line); background: var(--action-soft); color: var(--chip-text);
  border-radius: 999px; padding: 1px 8px; font-size: 12px;
}
.result-actions, .row-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.result-actions button, .row-actions button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 7px; padding: 6px 10px; cursor: pointer;
}
.result-actions select {
  padding: 6px 8px; border: 1px solid var(--line-strong); border-radius: 6px; margin-left: 4px;
}
.exam-content { display: grid; gap: 12px; min-width: 0; }
.question {
  border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; background: var(--surface);
  display: grid; gap: 6px; min-width: 0; break-inside: avoid;
}
.question header { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.question h3 { margin: 0; font-size: 15px; overflow-wrap: anywhere; }
.tag { font-size: 12px; color: var(--subtle); border: 1px solid var(--line); border-radius: 999px; padding: 1px 8px; }
.status { font-size: 12px; border-radius: 999px; padding: 1px 8px; }
.status.ok { background: var(--success-bg); color: var(--success); }
.status.bad { background: var(--danger-bg); color: var(--danger); }
.status.pending { background: var(--warning-bg); color: var(--warning); }
.wrongbook-badge { font-size: 12px; border-radius: 999px; padding: 1px 8px; background: var(--danger-bg); color: var(--danger); }
.question p { margin: 0; font-size: 13px; line-height: 1.65; overflow-wrap: anywhere; }
.options { margin: 0; padding-left: 18px; font-size: 13px; display: grid; gap: 2px; }
.rubric { list-style: none; margin: 0; padding: 0; display: grid; gap: 3px; font-size: 13px; }
.ai-note { color: var(--warning); }
.explanation { color: var(--text); }
.sources { font-size: 13px; display: grid; gap: 3px; overflow-wrap: anywhere; }
.sources p { margin: 0; }
.sources a { color: var(--action); }
.unsubmitted { padding: 18px; border: 1px dashed var(--line); border-radius: 10px; color: var(--subtle); }
.unsubmitted p { margin: 4px 0; }

@media print {
  @page { size: A4; margin: 15mm; }
  .screen-only { display: none !important; }
  .exam-result { color: var(--text); }
  .exam-content { display: block; font-size: 10pt; }
  .exam-content.two-column { column-count: 2; column-gap: 12mm; }
  .question { border: none; padding: 0; margin: 0 0 10px; break-inside: avoid; }
}
</style>
