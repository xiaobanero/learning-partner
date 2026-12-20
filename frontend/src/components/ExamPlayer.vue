<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { TYPE_LABELS, formatClock, type AnswerMode, type AttemptInProgress, type ExamQuestion } from '../api/quiz'

const props = defineProps<{
  attempt: AttemptInProgress
  answers: Record<string, string>
  busy?: boolean
}>()

const emit = defineEmits<{
  'update:answers': [value: Record<string, string>]
  submit: []
}>()

const mode = ref<AnswerMode>(props.attempt.mode === 'single' ? 'single' : 'list')
const currentIndex = ref(0)
const elapsed = ref(0)
const showConfirm = ref(false)
let timer: ReturnType<typeof setInterval> | undefined

onMounted(() => {
  timer = setInterval(() => { elapsed.value += 1 }, 1000)
})
onUnmounted(() => {
  if (timer) clearInterval(timer)
})

const questions = computed(() => props.attempt.questions || [])
const total = computed(() => questions.value.length)

function qid(question: ExamQuestion) {
  return question.question_id || question.id || ''
}

function valueOf(question: ExamQuestion) {
  return props.answers[qid(question)] || ''
}

function isAnswered(question: ExamQuestion) {
  const value = valueOf(question).trim()
  if (!value) return false
  if (question.type === 'multiple') return multiValues(question).length > 0
  return true
}

function multiValues(question: ExamQuestion) {
  return valueOf(question)
    .split(/[,，、\s]+/)
    .map(item => item.trim().toUpperCase())
    .filter(Boolean)
}

const answeredCount = computed(() => questions.value.filter(isAnswered).length)
const unansweredCount = computed(() => questions.value.length - answeredCount.value)
const activeId = computed(() => {
  const question = mode.value === 'single' ? questions.value[currentIndex.value] : questions.value[0]
  return question ? qid(question) : ''
})
const visibleQuestions = computed(() => {
  if (mode.value === 'single') {
    return questions.value[currentIndex.value] ? [questions.value[currentIndex.value]] : []
  }
  return questions.value
})
const timerText = computed(() => {
  if (props.attempt.duration_limit_s) {
    return '剩余 ' + formatClock(Math.max(0, props.attempt.duration_limit_s - elapsed.value))
  }
  return '用时 ' + formatClock(elapsed.value)
})

function setAnswer(question: ExamQuestion, value: string) {
  emit('update:answers', { ...props.answers, [qid(question)]: value })
}

function toggleMulti(question: ExamQuestion, key: string, checked: boolean) {
  const current = new Set(multiValues(question))
  if (checked) current.add(key)
  else current.delete(key)
  emit('update:answers', { ...props.answers, [qid(question)]: [...current].sort().join(',') })
}

function jumpTo(question: ExamQuestion) {
  const index = questions.value.findIndex(item => qid(item) === qid(question))
  if (index >= 0) currentIndex.value = index
  if (mode.value === 'list' && typeof document !== 'undefined') {
    document.getElementById('exam-q-' + qid(question))?.scrollIntoView({ block: 'start' })
  }
}

function nextQuestion(delta: number) {
  if (!questions.value.length) return
  currentIndex.value = (currentIndex.value + delta + questions.value.length) % questions.value.length
}

function confirmSubmit() {
  showConfirm.value = false
  emit('submit')
}
</script>

<template>
  <section class="exam-player" aria-label="作答">
    <header class="player-head">
      <div>
        <strong>答题进度 {{ answeredCount }}/{{ total }}</strong>
        <span v-if="mode === 'single' && total" class="hint">
          第 {{ currentIndex + 1 }} / {{ total }} 题
        </span>
      </div>
      <span class="timer">{{ timerText }}</span>
      <label>作答模式
        <select v-model="mode" aria-label="作答模式">
          <option value="list">列表</option>
          <option value="single">单题</option>
        </select>
      </label>
    </header>
    <div class="player-layout">
      <div class="questions">
        <article
          v-for="question in visibleQuestions"
          :id="'exam-q-' + qid(question)"
          :key="qid(question)"
          class="question"
          :class="{ active: mode === 'single' }"
        >
          <h2>{{ question.seq }}. {{ question.stem }}</h2>
          <p class="hint">{{ TYPE_LABELS[question.type] || question.type }}</p>
          <div v-if="question.type === 'single' || question.type === 'judge'" class="choices">
            <label v-for="option in question.options || []" :key="option.key">
              <input
                type="radio"
                :name="'q-' + qid(question)"
                :value="question.type === 'judge' ? option.text : option.key"
                :checked="valueOf(question) === (question.type === 'judge' ? option.text : option.key)"
                :aria-label="option.key + '. ' + option.text"
                @change="setAnswer(question, question.type === 'judge' ? option.text : option.key)"
              />
              {{ option.key }}. {{ option.text }}
            </label>
          </div>
          <div v-else-if="question.type === 'multiple'" class="choices">
            <label v-for="option in question.options || []" :key="option.key">
              <input
                type="checkbox"
                :value="option.key"
                :checked="multiValues(question).includes(option.key)"
                :aria-label="option.key + '. ' + option.text"
                @change="toggleMulti(question, option.key, ($event.target as HTMLInputElement).checked)"
              />
              {{ option.key }}. {{ option.text }}
            </label>
          </div>
          <label v-else-if="question.type === 'blank'" class="text-answer">
            填空答案
            <input
              type="text"
              :value="valueOf(question)"
              :aria-label="'第 ' + question.seq + ' 题 填空'"
              @input="setAnswer(question, ($event.target as HTMLInputElement).value)"
            />
          </label>
          <label v-else class="text-answer">
            简答
            <textarea
              rows="4"
              :value="valueOf(question)"
              :aria-label="'第 ' + question.seq + ' 题 简答'"
              @input="setAnswer(question, ($event.target as HTMLTextAreaElement).value)"
            />
          </label>
          <div v-if="mode === 'single'" class="nav">
            <button type="button" @click="nextQuestion(-1)">上一题</button>
            <button type="button" @click="nextQuestion(1)">下一题</button>
          </div>
        </article>
      </div>
      <aside class="answer-card" aria-label="答题卡">
        <h2>答题卡</h2>
        <div class="grid">
          <button
            v-for="question in questions"
            :key="qid(question)"
            type="button"
            :aria-label="'第 ' + question.seq + ' 题'"
            :aria-current="qid(question) === activeId ? 'true' : undefined"
            :class="{
              answered: isAnswered(question),
              unanswered: !isAnswered(question),
              current: mode === 'single' && qid(question) === activeId,
            }"
            @click="jumpTo(question)"
          >{{ question.seq }}</button>
        </div>
        <p v-if="unansweredCount" class="warn">未答 {{ unansweredCount }} 题</p>
        <p v-else class="hint">全部已作答</p>
        <button type="button" class="submit" :disabled="busy" @click="showConfirm = true">交卷</button>
        <div v-if="showConfirm" class="confirm" role="dialog" aria-label="交卷确认">
          <p v-if="unansweredCount" role="alert">还有 {{ unansweredCount }} 题未作答，确认交卷？</p>
          <p v-else>确认交卷？</p>
          <div class="row">
            <button type="button" @click="showConfirm = false">继续作答</button>
            <button type="button" class="submit" :disabled="busy" @click="confirmSubmit">确认交卷</button>
          </div>
        </div>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.exam-player { display: grid; gap: 14px; min-width: 0; }
.player-head {
  display: flex; flex-wrap: wrap; align-items: center; gap: 12px;
  background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 11px 16px;
  box-shadow: 0 1px 2px var(--shadow);
}
.player-head .hint { margin-left: 8px; color: var(--subtle); font-size: 13px; }
.timer { font-variant-numeric: tabular-nums; font-weight: 700; color: var(--action); background: var(--action-soft); border-radius: 999px; padding: 3px 10px; font-size: 13px; }
.player-head label { margin-left: auto; color: var(--subtle); font-size: 12px; display: inline-flex; align-items: center; gap: 6px; }
.player-head select {
  margin-left: 2px; height: 34px; padding: 0 8px; border: 1px solid var(--line-strong); border-radius: 8px;
  color: var(--text); background: var(--surface); font: inherit; font-size: 13px;
}
.player-layout { display: grid; grid-template-columns: minmax(0, 1fr) 240px; gap: 16px; align-items: start; }
.questions { display: grid; gap: 12px; min-width: 0; }
.question {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 16px 18px;
  display: grid; gap: 9px; min-width: 0; box-shadow: 0 1px 2px var(--shadow);
}
.question h2 { margin: 0; font-size: 16px; overflow-wrap: anywhere; }
.hint { margin: 0; color: var(--subtle); font-size: 13px; }
.choices { display: grid; gap: 6px; }
.choices label {
  display: flex; gap: 8px; align-items: flex-start; font-size: 14px; overflow-wrap: anywhere;
  border: 1px solid var(--line); border-radius: 9px; padding: 9px 11px; background: var(--surface-muted);
  line-height: 1.6; cursor: pointer;
}
.choices label:hover { border-color: var(--line-strong); background: var(--surface); }
.choices input { margin-top: 3px; accent-color: var(--action); }
.text-answer { display: grid; gap: 6px; font-size: 13px; color: var(--subtle); }
.text-answer input, .text-answer textarea {
  width: 100%; border: 1px solid var(--line-strong); border-radius: 8px; padding: 8px 10px;
  font: inherit; color: var(--text); background: var(--surface);
}
.text-answer textarea { resize: vertical; }
.nav { display: flex; gap: 8px; }
.answer-card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 14px;
  display: grid; gap: 10px; align-content: start; min-width: 0; position: sticky;
  top: calc(var(--bar, 64px) + 16px); box-shadow: 0 1px 2px var(--shadow);
}
.answer-card h2 { margin: 0; font-size: 15px; }
.grid { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 6px; }
.grid button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px; padding: 6px 0; cursor: pointer;
  color: var(--text); justify-content: center; font-size: 13px;
}
.grid button.answered { background: var(--success-bg); border-color: var(--success); }
.grid button.unanswered { border-color: var(--danger-line); color: var(--danger); }
.grid button.current { outline: 2px solid var(--action); }
.warn { margin: 0; color: var(--danger); font-size: 13px; }
.submit { background: var(--action, var(--focus)); color: var(--on-action); border: none; border-radius: 9px; padding: 9px 12px; cursor: pointer; font-weight: 600; }
.submit:not(:disabled):hover { background: var(--action-hover); color: var(--on-action); }
.submit:disabled { opacity: .6; cursor: default; }
.row { display: flex; flex-wrap: wrap; gap: 8px; }
.row button:not(.submit) { border: 1px solid var(--line-strong); background: var(--surface); border-radius: 7px; padding: 7px 10px; cursor: pointer; }
.confirm { border: 1px solid var(--warning-line); background: var(--warning-bg); border-radius: 8px; padding: 10px; display: grid; gap: 8px; }
.confirm p { margin: 0; font-size: 13px; }
@media (max-width: 900px) {
  .player-layout { grid-template-columns: minmax(0, 1fr); }
  .answer-card { position: static; order: -1; }
  .grid { grid-template-columns: repeat(8, minmax(0, 1fr)); }
}
</style>
