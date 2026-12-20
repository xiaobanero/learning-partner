<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useLibraries } from '../stores/libraries'
import { listDocuments, loadContent } from '../api/documents'
import { listFolders } from '../api/organization'
import {
  TYPE_LABELS, TYPE_ORDER, createExam, deleteExam, downloadExamExport, emptyCounts,
  formatScore, listExams, readAttempt, retryGrading, skipGrading, startAttempt,
  submitAttempt, sumCounts,
  type AnswerMode, type AttemptInProgress, type AttemptResult, type ExamDetail,
  type ExamScope, type ExamSummary, type QuestionType,
} from '../api/quiz'
import { retryWrongQuestions } from '../api/bank'
import ExamPlayer from '../components/ExamPlayer.vue'
import ExamResult from '../components/ExamResult.vue'

interface DocumentOption {
  id: string
  title: string
  kb_id: string
  status?: string
  doc_type?: string
}

interface Citation {
  kb_id?: string
  document_id?: string
  chunk_id?: string
  title?: string
  question?: string
  unavailable?: boolean
  applied?: boolean
}

const route = useRoute()
const libraries = useLibraries()
const phase = ref<'config' | 'answer' | 'result'>('config')
const busy = ref(false)
const error = ref('')
const notice = ref('')
const selectedKbIds = ref<string[]>([])
const scope = ref<ExamScope>('library')
const documents = ref<DocumentOption[]>([])
const folderOptions = ref<{ id: string; name: string }[]>([])
const folderId = ref('')
const tagsInput = ref('')
const selectedDocIds = ref<string[]>([])
const chapterDocId = ref('')
const chapterSections = ref<string[]>([])
const selectedSections = ref<string[]>([])
const counts = ref<Record<QuestionType, number>>(emptyCounts())
const difficultyMin = ref(1)
const difficultyMax = ref(5)
const includeExplanation = ref(true)
const timerEnabled = ref(false)
const timerMinutes = ref(15)
const answerMode = ref<AnswerMode>('list')
const title = ref('')
const qaCitation = ref<Citation | null>(null)
const exams = ref<ExamSummary[]>([])
const currentExam = ref<ExamDetail | null>(null)
const attempt = ref<AttemptInProgress | null>(null)
const answers = ref<Record<string, string>>({})
const result = ref<AttemptResult | null>(null)
let pollTimer: ReturnType<typeof setTimeout> | undefined

const totalCount = computed(() => sumCounts(counts.value))

function queryValue(name: string) {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}

function parseCitation() {
  const docId = queryValue('document_id')
  const chunkId = queryValue('chunk_id')
  const question = queryValue('q')
  const titleValue = queryValue('title')
  if (!docId && !chunkId && !question && !titleValue) return
  qaCitation.value = {
    kb_id: queryValue('kb_id') || undefined,
    document_id: docId || undefined,
    chunk_id: chunkId || undefined,
    title: titleValue || undefined,
    question: question || undefined,
  }
}

async function loadDocuments() {
  const rows: DocumentOption[] = []
  for (const kbId of selectedKbIds.value) {
    try {
      const items = await listDocuments(kbId, {})
      rows.push(...items.map(item => ({
        id: item.id, title: item.title, kb_id: item.kb_id, status: item.status, doc_type: item.doc_type,
      })))
    } catch {
      /* 单个库读取失败不影响其他库。 */
    }
  }
  documents.value = rows
  selectedDocIds.value = selectedDocIds.value.filter(id => rows.some(doc => doc.id === id))
  const folders: { id: string; name: string }[] = []
  for (const kbId of selectedKbIds.value) {
    try {
      const payload = await listFolders(kbId)
      const walk = (nodes: { id: string; name: string; children?: unknown[] }[]) => {
        for (const node of nodes) {
          folders.push({ id: node.id, name: node.name })
          if (node.children?.length) walk(node.children as { id: string; name: string; children?: unknown[] }[])
        }
      }
      walk((payload.folders || []) as { id: string; name: string; children?: unknown[] }[])
    } catch {
      /* 目录读取失败时保持整库范围。 */
    }
  }
  folderOptions.value = folders
  if (folderId.value && !folders.some(item => item.id === folderId.value)) folderId.value = ''
  if (qaCitation.value?.document_id && !qaCitation.value.applied) {
    const found = rows.find(doc => doc.id === qaCitation.value?.document_id)
    if (found) {
      qaCitation.value = {
        ...qaCitation.value,
        unavailable: false,
        applied: true,
        title: qaCitation.value.title || found.title,
      }
      scope.value = 'documents'
      selectedDocIds.value = [found.id]
    } else {
      qaCitation.value = { ...qaCitation.value, unavailable: true, applied: true }
    }
  }
}

async function loadExams() {
  try {
    exams.value = await listExams()
  } catch {
    exams.value = []
  }
}

async function loadChapterSections(id: string) {
  selectedSections.value = []
  chapterSections.value = []
  if (!id) return
  try {
    const content = await loadContent(id)
    const names: string[] = []
    for (const location of content.locations || []) {
      const section = (location.section || '').trim()
      if (section && !names.includes(section)) names.push(section)
    }
    chapterSections.value = names
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

function buildPayload() {
  if (!selectedKbIds.value.length) throw new Error('请选择知识库')
  const normalized: Record<QuestionType, number> = { single: 0, multiple: 0, judge: 0, blank: 0, short: 0 }
  for (const type of TYPE_ORDER) {
    const value = Number(counts.value[type] || 0)
    if (!Number.isInteger(value) || value < 0 || value > 50) throw new Error('题型数量应为 0–50 的整数')
    normalized[type] = value
  }
  const total = sumCounts(normalized)
  if (total < 1 || total > 50) throw new Error('总题量应在 1–50 题之间')
  const min = Number(difficultyMin.value)
  const max = Number(difficultyMax.value)
  if (!Number.isInteger(min) || !Number.isInteger(max) || min < 1 || max > 5 || min > max) {
    throw new Error('难度范围应在 1–5 之间')
  }
  if (scope.value === 'documents' && !selectedDocIds.value.length) throw new Error('请选择指定文档')
  const chapters = selectedSections.value.map(section => ({
    document_id: chapterDocId.value, section,
  }))
  if (scope.value === 'chapters' && !chapters.length) throw new Error('请选择指定章节')
  const payload: Record<string, unknown> = {
    kb_ids: selectedKbIds.value,
    scope: scope.value,
    counts: normalized,
    difficulty: { min, max },
    include_explanation: includeExplanation.value,
    mode: answerMode.value,
  }
  if (timerEnabled.value) {
    payload.duration_s = Math.max(1, Number(timerMinutes.value) || 1) * 60
  }
  if (title.value.trim()) payload.title = title.value.trim()
  if (scope.value === 'library') {
    if (folderId.value) payload.folder_ids = [folderId.value]
    const tags = tagsInput.value.split(/[,，\s]+/).filter(Boolean)
    if (tags.length) payload.tags = tags
  }
  if (scope.value === 'documents') payload.document_ids = selectedDocIds.value
  if (scope.value === 'chapters') payload.chapters = chapters
  return payload
}

async function generate() {
  error.value = ''
  notice.value = ''
  busy.value = true
  try {
    const payload = buildPayload()
    const exam = await createExam(payload)
    currentExam.value = exam
    const started = await startAttempt(exam.id)
    attempt.value = started
    answers.value = { ...(started.answers || {}) }
    phase.value = 'answer'
    notice.value = '已生成试卷：' + exam.title
    await loadExams()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function openExam(item: ExamSummary) {
  error.value = ''
  notice.value = ''
  busy.value = true
  try {
    if (item.latest_attempt?.status === 'submitted') {
      const data = await readAttempt(item.latest_attempt.id)
      if (data.status === 'submitted') {
        result.value = data
        attempt.value = null
        phase.value = 'result'
        schedulePoll()
        return
      }
    }
    const started = await startAttempt(item.id)
    attempt.value = started
    answers.value = { ...(started.answers || {}) }
    result.value = null
    phase.value = 'answer'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function removeExam(item: ExamSummary) {
  error.value = ''
  try {
    await deleteExam(item.id)
    await loadExams()
    notice.value = '已删除试卷'
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

async function submitExam() {
  if (!attempt.value || busy.value) return
  error.value = ''
  notice.value = ''
  busy.value = true
  try {
    const data = await submitAttempt(attempt.value.id, answers.value)
    result.value = data
    attempt.value = null
    phase.value = 'result'
    notice.value = '已交卷'
    await loadExams()
    schedulePoll()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function schedulePoll() {
  if (pollTimer) clearTimeout(pollTimer)
  if (!result.value || result.value.pending_count <= 0 || !result.value.llm_configured) return
  pollTimer = setTimeout(async () => {
    if (!result.value) return
    try {
      const data = await readAttempt(result.value.id)
      if (data.status === 'submitted') result.value = data
      schedulePoll()
    } catch {
      /* 轮询失败时保留当前结果，用户可手动刷新。 */
    }
  }, 2000)
}

async function refreshResult() {
  if (!result.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const data = await readAttempt(result.value.id)
    if (data.status === 'submitted') {
      result.value = data
      schedulePoll()
    }
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function retryQuestion(questionId?: string) {
  if (!result.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    result.value = await retryGrading(result.value.id, questionId)
    schedulePoll()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function skipQuestion(questionId: string) {
  if (!result.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    result.value = await skipGrading(result.value.id, questionId)
    schedulePoll()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function safeFilename(name: string) {
  const cleaned = (name || 'exam').replace(/[\\/:*?"<>|]+/g, '_').trim()
  return (cleaned || 'exam').slice(0, 80)
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

async function exportMarkdown() {
  if (!result.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { blob } = await downloadExamExport(result.value.exam_id, 'markdown')
    downloadBlob(blob, safeFilename(result.value.title) + '.md')
    notice.value = '已导出 Markdown'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function exportPdf(columns: number) {
  if (!result.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { blob } = await downloadExamExport(
      result.value.exam_id, 'pdf', columns === 2 ? 2 : 1,
    )
    downloadBlob(blob, safeFilename(result.value.title) + '.pdf')
    notice.value = '已导出 PDF'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function retryWrong() {
  if (!result.value || busy.value) return
  const questionIds = result.value.questions
    .filter(item => item.grading_status === 'graded' && item.is_correct === false)
    .map(item => item.question_id || item.id || '')
    .filter(Boolean)
  if (!questionIds.length) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const started = await retryWrongQuestions(questionIds)
    attempt.value = started
    answers.value = { ...(started.answers || {}) }
    result.value = null
    currentExam.value = null
    phase.value = 'answer'
    notice.value = '已开始错题重练'
    await loadExams()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function printExam() {
  if (typeof window !== 'undefined' && typeof window.print === 'function') window.print()
}

function resetPhase() {
  phase.value = 'config'
  currentExam.value = null
  attempt.value = null
  result.value = null
  answers.value = {}
  error.value = ''
  notice.value = ''
}

onMounted(async () => {
  parseCitation()
  try {
    await libraries.refresh()
  } catch {
    /* 库列表错误由 store 展示。 */
  }
  const requested = qaCitation.value?.kb_id || queryValue('kb_id')
  const initial = requested && libraries.items.some(item => item.id === requested)
    ? requested
    : libraries.current?.id || libraries.items[0]?.id || ''
  selectedKbIds.value = initial ? [initial] : []
  await Promise.all([loadDocuments(), loadExams()])
})

onUnmounted(() => {
  if (pollTimer) clearTimeout(pollTimer)
})

watch(selectedKbIds, () => {
  selectedDocIds.value = []
  chapterDocId.value = ''
  folderId.value = ''
  tagsInput.value = ''
  void loadDocuments()
})

watch(chapterDocId, id => {
  void loadChapterSections(id)
})
</script>

<template>
  <div class="quiz-page">
    <header class="page-heading">
      <h1>自测出题</h1>
      <p>按资料范围、题型和难度生成试卷，作答后查看判分与解析。</p>
    </header>
    <p v-if="error && phase !== 'result'" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <section v-if="qaCitation" class="citation" aria-label="问答引用">
      <p>来自问答引用<span v-if="qaCitation.question">：{{ qaCitation.question }}</span></p>
      <p v-if="qaCitation.unavailable" role="alert">来源不可用，请重新选择资料</p>
      <p v-else-if="qaCitation.title">来源：{{ qaCitation.title }}</p>
    </section>

    <section v-if="phase === 'config'" class="exam-config" aria-label="生成试卷">
      <fieldset>
        <legend>知识库（可多选）</legend>
        <label v-for="lib in libraries.items" :key="lib.id" class="check">
          <input v-model="selectedKbIds" type="checkbox" :value="lib.id" /> {{ lib.name }}
        </label>
      </fieldset>
      <div class="row">
        <label>范围
          <select v-model="scope" aria-label="出题范围">
            <option value="library">整库</option>
            <option value="documents">指定文档</option>
            <option value="chapters">指定章节</option>
            <option value="wrong_book">错题相关</option>
          </select>
        </label>
        <label v-if="scope === 'wrong_book'" class="hint">按本人当前错题组卷</label>
      </div>
      <div v-if="scope === 'library'" class="row">
        <label>目录（可选）
          <select v-model="folderId" aria-label="目录筛选">
            <option value="">整个知识库</option>
            <option v-for="folder in folderOptions" :key="folder.id" :value="folder.id">{{ folder.name }}</option>
          </select>
        </label>
        <label>标签（可选）
          <input v-model="tagsInput" aria-label="标签筛选" placeholder="多个标签用逗号分隔" />
        </label>
      </div>
      <fieldset v-if="scope === 'documents'" aria-label="选择文档">
        <legend>指定文档</legend>
        <p v-if="!documents.length" class="hint">请选择知识库后选择文档</p>
        <label v-for="doc in documents" :key="doc.id" class="check">
          <input v-model="selectedDocIds" type="checkbox" :value="doc.id" /> {{ doc.title }}
        </label>
      </fieldset>
      <fieldset v-if="scope === 'chapters'" aria-label="选择章节">
        <legend>指定章节</legend>
        <label>文档
          <select v-model="chapterDocId" aria-label="章节文档">
            <option value="">请选择</option>
            <option v-for="doc in documents" :key="doc.id" :value="doc.id">{{ doc.title }}</option>
          </select>
        </label>
        <p v-if="chapterDocId && !chapterSections.length" class="hint">该资料没有可选择的章节</p>
        <label v-for="section in chapterSections" :key="section" class="check">
          <input v-model="selectedSections" type="checkbox" :value="section" /> {{ section }}
        </label>
      </fieldset>
      <fieldset aria-label="题型分布">
        <legend>题型分布</legend>
        <div class="counts">
          <label v-for="type in TYPE_ORDER" :key="type">
            {{ TYPE_LABELS[type] }}
            <input
              v-model.number="counts[type]"
              type="number"
              min="0"
              max="50"
              :aria-label="TYPE_LABELS[type] + '数量'"
            />
          </label>
        </div>
        <p class="hint">总 {{ totalCount }} 题（1–50）</p>
      </fieldset>
      <div class="row">
        <label>最低难度
          <input v-model.number="difficultyMin" type="number" min="1" max="5" aria-label="最低难度" />
        </label>
        <label>最高难度
          <input v-model.number="difficultyMax" type="number" min="1" max="5" aria-label="最高难度" />
        </label>
        <label class="check"><input v-model="includeExplanation" type="checkbox" /> 附解析</label>
        <label class="check"><input v-model="timerEnabled" type="checkbox" /> 启用计时</label>
        <label v-if="timerEnabled">计时分钟
          <input v-model.number="timerMinutes" type="number" min="1" aria-label="计时分钟" />
        </label>
        <label>作答模式
          <select v-model="answerMode" aria-label="作答模式">
            <option value="list">列表模式</option>
            <option value="single">单题模式</option>
          </select>
        </label>
        <label>试卷标题（可选）
          <input v-model="title" aria-label="试卷标题" placeholder="留空自动命名" />
        </label>
      </div>
      <button type="button" class="primary" :disabled="busy" @click="generate">生成试卷</button>
    </section>

    <section v-if="phase === 'answer' && attempt" class="answer-phase" aria-label="作答阶段">
      <p v-if="currentExam" class="meta">
        当前试卷：{{ currentExam.title }} · {{ currentExam.skill_badge || '内置' }}
        <template v-if="currentExam.skill_id">
          · {{ currentExam.skill_id }} {{ currentExam.skill_version }}
        </template>
      </p>
      <ExamPlayer
        :attempt="attempt"
        :answers="answers"
        :busy="busy"
        @update:answers="answers = $event"
        @submit="submitExam"
      />
    </section>

    <section v-if="phase === 'result' && result" class="result-phase" aria-label="结果阶段">
      <p v-if="result.skill_id" class="meta">
        出题技能：{{ result.skill_id }} {{ result.skill_version }}
        <span v-if="result.skill_source === 'imported'">（导入覆盖）</span>
      </p>
      <ExamResult
        :result="result"
        :error="error"
        @retry-grading="retryQuestion"
        @skip-grading="skipQuestion"
        @refresh="refreshResult"
        @export-markdown="exportMarkdown"
        @export-pdf="exportPdf"
        @retry-wrong="retryWrong"
        @print="printExam"
      />
      <button type="button" @click="resetPhase">返回配置</button>
    </section>

    <section class="saved-exams" aria-label="已保存试卷">
      <h2>已保存试卷</h2>
      <p v-if="!exams.length" class="hint">暂无保存的试卷</p>
      <ul v-else>
        <li v-for="item in exams" :key="item.id">
          <span class="exam-title">{{ item.title }}</span>
          <span class="hint">
            {{ item.total_questions ?? 0 }} 题
            <template v-if="item.skill_id"> · {{ item.skill_id }} {{ item.skill_version }}</template>
            <template v-if="item.skill_source === 'imported'"> · 导入覆盖</template>
          </span>
          <span v-if="item.latest_attempt?.status === 'submitted'" class="hint">
            已交卷 {{ formatScore(item.latest_attempt.score) }}/{{ formatScore(item.latest_attempt.max_score) }}
          </span>
          <span v-else class="hint">未交卷</span>
          <button type="button" :disabled="busy" @click="openExam(item)">
            {{ item.latest_attempt?.status === 'submitted' ? '查看结果' : '开始作答' }}
          </button>
          <button type="button" :disabled="busy" @click="removeExam(item)">删除</button>
        </li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.quiz-page { max-width: 1400px; margin: 0 auto; padding: 0; overflow-x: clip; display: grid; gap: 14px; min-width: 0; }
.page-heading { margin-bottom: 2px; }
.exam-config {
  display: grid; gap: 14px; background: var(--surface); border: 1px solid var(--line);
  border-radius: 14px; padding: 18px 20px; margin: 0; min-width: 0; box-shadow: 0 1px 2px var(--shadow);
}
fieldset { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; min-width: 0; }
legend { font-size: 13px; color: var(--text-muted); padding: 0 4px; font-weight: 500; }
label { font-size: 12px; font-weight: 500; color: var(--subtle); display: grid; gap: 5px; min-width: 0; }
label.check { display: flex; align-items: center; gap: 6px; color: var(--text); font-size: 13px; font-weight: 400; }
.exam-config input, .exam-config select {
  height: 38px; padding: 0 10px; border: 1px solid var(--line-strong); border-radius: 8px; font: inherit;
  font-weight: 400; font-size: 14px; color: var(--text); background: var(--surface); max-width: 100%; min-width: 0;
}
.exam-config input[type="checkbox"] { padding: 0; width: 16px; height: 16px; accent-color: var(--action); }
.row { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; }
.counts { display: flex; flex-wrap: wrap; gap: 10px; }
.counts label { min-width: 88px; }
.counts input { width: 72px; }
.hint { color: var(--subtle); font-size: 13px; margin: 0; }
.primary {
  background: var(--action); color: var(--on-action); border: 1px solid var(--action); border-radius: 9px;
  padding: 10px 18px; cursor: pointer; font-weight: 600; font-size: 14px; justify-self: start;
}
.primary:not(:disabled):hover { background: var(--action-hover); color: var(--on-action); }
.primary:disabled { opacity: .55; cursor: default; }
.citation {
  border: 1px solid var(--chip-line); background: var(--action-soft); border-radius: 12px; padding: 12px 15px;
  margin: 0; display: grid; gap: 4px;
}
.citation p { margin: 0; font-size: 13px; overflow-wrap: anywhere; color: var(--text-muted); }
.meta { color: var(--subtle); font-size: 13px; margin: 0; }
.result-phase { display: grid; gap: 10px; margin: 0; }
.result-phase > button, .saved-exams button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px; padding: 7px 11px; cursor: pointer;
  color: var(--text); font-size: 13px;
}
.result-phase > button:not(:disabled):hover, .saved-exams button:not(:disabled):hover {
  background: var(--action-soft); border-color: var(--chip-line); color: var(--action);
}
.saved-exams {
  margin: 2px 0 0; background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 18px 20px; box-shadow: 0 1px 2px var(--shadow);
}
.saved-exams h2 { font-size: 17px; margin: 0 0 12px; }
.saved-exams ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 8px; }
.saved-exams li {
  display: flex; flex-wrap: wrap; gap: 8px 10px; align-items: center; min-width: 0;
  border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; background: var(--surface-muted);
}
.exam-title { font-weight: 600; overflow-wrap: anywhere; }
@media (max-width: 900px) {
  .exam-config, .saved-exams { padding: 14px; }
  .row { align-items: stretch; }
  .row > label { flex: 1 1 140px; }
  .primary { width: 100%; justify-content: center; }
}
</style>
