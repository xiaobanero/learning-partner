<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useLibraries } from '../stores/libraries'
import {
  batchQuestions, createQuestion, deleteQuestion, downloadQuestions, importPreview,
  importQuestions, listQuestions, originLabel, parseQuestionImport, readQuestion,
  updateQuestion, type BankList, type BankQuestion, type BankQuestionDetail,
  type FilterParams, type ImportPreviewRow, type ImportResult,
} from '../api/bank'
import {
  TYPE_LABELS, TYPE_ORDER, sourceHref, type QuestionOption, type QuestionType, type SourceRef,
} from '../api/quiz'

interface FormState {
  kb_ids: string[]
  type: QuestionType
  stem: string
  options: { key: string; text: string }[]
  answerSingle: string
  answerMultiple: string[]
  answerJudge: string
  answerText: string
  explanation: string
  rubricText: string
  difficulty: number
  tagsText: string
}

const libraries = useLibraries()
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const filters = ref({
  kbId: '', type: '', difficulty: '', origin: '', q: '', page: 1, pageSize: 20,
})
const data = ref<BankList>({ items: [], total: 0, page: 1, page_size: 20, pages: 1 })
const selected = ref<string[]>([])
const batchDifficulty = ref(3)
const detail = ref<BankQuestionDetail | null>(null)
const detailOpen = ref(false)

const formOpen = ref(false)
const editingId = ref('')
const formError = ref('')
const form = ref<FormState>(emptyForm())
const fileInput = ref<HTMLInputElement>()
const importFile = ref('')
const importQuestionsList = ref<unknown[]>([])
const importPreviewData = ref<{ total: number; rows: ImportPreviewRow[] } | null>(null)
const importReport = ref<ImportResult | null>(null)
const exportPreview = ref<{
  blob: Blob
  filename: string
  count: number
  rows: { stem: string; type: string }[]
} | null>(null)

const allSelected = computed(() =>
  data.value.items.length > 0
  && data.value.items.every(item => selected.value.includes(item.id)),
)

function emptyOptions(): { key: string; text: string }[] {
  return ['A', 'B', 'C', 'D'].map(key => ({ key, text: '' }))
}

function emptyForm(): FormState {
  return {
    kb_ids: [],
    type: 'single',
    stem: '',
    options: emptyOptions(),
    answerSingle: 'A',
    answerMultiple: [],
    answerJudge: '正确',
    answerText: '',
    explanation: '',
    rubricText: '',
    difficulty: 2,
    tagsText: '',
  }
}

function filtersForRequest(): FilterParams {
  return {
    kb_id: filters.value.kbId || undefined,
    type: filters.value.type || undefined,
    difficulty: filters.value.difficulty || undefined,
    origin: filters.value.origin || undefined,
    q: filters.value.q.trim() || undefined,
    page: filters.value.page,
    page_size: filters.value.pageSize,
  }
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = await listQuestions(filtersForRequest())
    const ids = new Set(data.value.items.map(item => item.id))
    selected.value = selected.value.filter(id => ids.has(id))
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    loading.value = false
  }
}

function reload(page = 1) {
  filters.value.page = page
  void load()
}

function search() {
  reload(1)
}

function toggleAll() {
  if (allSelected.value) {
    selected.value = []
    return
  }
  selected.value = data.value.items.map(item => item.id)
}

function splitTags(text: string) {
  return Array.from(new Set(
    text.split(/[,，\s]+/).map(item => item.trim()).filter(Boolean),
  ))
}

async function openDetail(item: BankQuestion) {
  error.value = ''
  try {
    detail.value = await readQuestion(item.id)
    detailOpen.value = true
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

function closeDetail() {
  detailOpen.value = false
  detail.value = null
}

function fillFormFromDetail(item: BankQuestionDetail) {
  const options = item.options.length
    ? item.options.map(option => ({ key: option.key, text: option.text }))
    : emptyOptions()
  const next: FormState = {
    kb_ids: item.kb_ids.length ? [...item.kb_ids] : [item.kb_id],
    type: item.type,
    stem: item.stem,
    options: item.type === 'single' || item.type === 'multiple' ? options : emptyOptions(),
    answerSingle: 'A',
    answerMultiple: [],
    answerJudge: '正确',
    answerText: '',
    explanation: item.explanation || '',
    rubricText: (item.rubric || []).join('\n'),
    difficulty: item.difficulty || 2,
    tagsText: item.tags.join('，'),
  }
  if (item.type === 'single') next.answerSingle = item.answer
  if (item.type === 'multiple') next.answerMultiple = item.answer.split(/[,，\s]+/).filter(Boolean)
  if (item.type === 'judge') next.answerJudge = item.answer
  if (item.type === 'blank' || item.type === 'short') next.answerText = item.answer
  form.value = next
}

function openCreate() {
  error.value = ''
  formError.value = ''
  editingId.value = ''
  const preferred = filters.value.kbId || libraries.items[0]?.id
  form.value = { ...emptyForm(), kb_ids: preferred ? [preferred] : [] }
  formOpen.value = true
}

function openEdit(item: BankQuestion) {
  error.value = ''
  formError.value = ''
  busy.value = true
  readQuestion(item.id)
    .then(detailData => {
      editingId.value = item.id
      fillFormFromDetail(detailData)
      formOpen.value = true
    })
    .catch((failure: Error) => { error.value = failure.message })
    .finally(() => { busy.value = false })
}

function closeForm() {
  formOpen.value = false
  editingId.value = ''
  formError.value = ''
}

function buildPayload(): Record<string, unknown> {
  const current = form.value
  if (!current.kb_ids.length) throw new Error('请选择知识库')
  const stem = current.stem.trim()
  if (!stem) throw new Error('请填写题干')
  const difficulty = Number(current.difficulty)
  if (!Number.isInteger(difficulty) || difficulty < 1 || difficulty > 5) {
    throw new Error('难度应为 1–5 的整数')
  }
  const payload: Record<string, unknown> = {
    kb_ids: current.kb_ids,
    kb_id: current.kb_ids[0],
    type: current.type,
    stem,
    difficulty,
    explanation: current.explanation.trim(),
    tags: splitTags(current.tagsText),
  }
  if (current.type === 'single' || current.type === 'multiple') {
    const options = current.options.map((option, index) => ({
      key: option.key || String.fromCharCode(65 + index),
      text: option.text.trim(),
    }))
    if (options.some(option => !option.text)) throw new Error('请填写完整选项')
    payload.options = options
    if (current.type === 'single') {
      if (!current.answerSingle) throw new Error('请选择正确答案')
      payload.answer = current.answerSingle
    } else {
      if (!current.answerMultiple.length) throw new Error('请选择正确答案')
      payload.answer = [...current.answerMultiple].sort().join(',')
    }
  } else if (current.type === 'judge') {
    payload.options = [{ key: 'A', text: '正确' }, { key: 'B', text: '错误' }]
    payload.answer = current.answerJudge || '正确'
  } else if (current.type === 'blank') {
    if (!current.answerText.trim()) throw new Error('请填写答案')
    payload.answer = current.answerText.trim()
  } else {
    if (!current.answerText.trim()) throw new Error('请填写参考答案')
    const rubric = current.rubricText
      .split(/\n+/)
      .map(item => item.trim())
      .filter(Boolean)
    if (!rubric.length) throw new Error('请填写至少一条评分要点')
    payload.answer = current.answerText.trim()
    payload.rubric = rubric
  }
  return payload
}

async function saveQuestion() {
  if (busy.value) return
  formError.value = ''
  let payload: Record<string, unknown>
  try {
    payload = buildPayload()
  } catch (failure) {
    formError.value = (failure as Error).message
    return
  }
  busy.value = true
  try {
    if (editingId.value) {
      await updateQuestion(editingId.value, payload)
      notice.value = '已保存题目'
    } else {
      await createQuestion(payload)
      notice.value = '已新增题目'
    }
    closeForm()
    await load()
  } catch (failure) {
    formError.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function removeQuestion(item: BankQuestion) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await deleteQuestion(item.id)
    detailOpen.value = false
    detail.value = null
    notice.value = '已删除题目，历史作答仍保留快照'
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function applyBatchDifficulty() {
  if (busy.value || !selected.value.length) return
  busy.value = true
  error.value = ''
  try {
    const result = await batchQuestions({
      action: 'difficulty', ids: selected.value, difficulty: Number(batchDifficulty.value),
    })
    notice.value = `已更新 ${result.updated} 题难度`
    selected.value = []
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function batchDelete() {
  if (busy.value || !selected.value.length) return
  busy.value = true
  error.value = ''
  try {
    const result = await batchQuestions({ action: 'delete', ids: selected.value })
    notice.value = `已删除 ${result.updated} 题`
    selected.value = []
    if (detail.value && !data.value.items.some(item => item.id === detail.value?.id)) {
      closeDetail()
    }
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function chooseImportFile() {
  error.value = ''
  notice.value = ''
  importReport.value = null
  fileInput.value?.click()
}

async function pickImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  error.value = ''
  notice.value = ''
  importReport.value = null
  try {
    const parsed = parseQuestionImport(await file.text())
    importFile.value = file.name
    importQuestionsList.value = parsed.questions
    importPreviewData.value = importPreview(parsed.questions)
  } catch (failure) {
    importPreviewData.value = null
    error.value = (failure as Error).message
  }
}

function cancelImport() {
  importPreviewData.value = null
  importQuestionsList.value = []
  importFile.value = ''
}

async function confirmImport() {
  if (busy.value || !importQuestionsList.value.length) return
  busy.value = true
  error.value = ''
  try {
    const body: Record<string, unknown> = { questions: importQuestionsList.value }
    if (filters.value.kbId) body.kb_id = filters.value.kbId
    importReport.value = await importQuestions(body)
    cancelImport()
    notice.value = `导入完成：新增 ${importReport.value.imported}，重复 ${importReport.value.duplicates}，失败 ${importReport.value.failed}`
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function prepareExport() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const result = await downloadQuestions({
      kb_id: filters.value.kbId || undefined,
      type: filters.value.type || undefined,
      difficulty: filters.value.difficulty || undefined,
      origin: filters.value.origin || undefined,
      q: filters.value.q.trim() || undefined,
    })
    const text = await result.blob.text()
    const parsed = JSON.parse(text) as { questions?: { stem?: string; type?: string }[] }
    const rows = (parsed.questions || []).map(item => ({
      stem: String(item.stem || ''), type: String(item.type || ''),
    }))
    exportPreview.value = {
      blob: result.blob, filename: result.filename, count: rows.length, rows,
    }
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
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

function confirmExport() {
  if (!exportPreview.value) return
  downloadBlob(exportPreview.value.blob, exportPreview.value.filename)
  notice.value = `已导出 ${exportPreview.value.count} 题`
  exportPreview.value = null
}

function cancelExport() {
  exportPreview.value = null
}

function sourceLink(source: SourceRef) {
  return sourceHref(source)
}

function statusText(row: ImportResult['results'][number]) {
  if (row.status === 'created') return '已新增'
  if (row.status === 'duplicate') return '重复跳过'
  return '校验失败'
}

function errorText(errors: { field: string; message: string }[]) {
  return errors.map(item => `${item.field}：${item.message}`).join('；')
}

onMounted(async () => {
  try {
    await libraries.refresh()
  } catch {
    /* 库列表错误由 store 展示。 */
  }
  await load()
})

watch(() => form.value.type, type => {
  if ((type === 'single' || type === 'multiple') && form.value.options.length !== 4) {
    form.value.options = emptyOptions()
  }
  if (type === 'judge') form.value.options = []
  if (type === 'single' && !['A', 'B', 'C', 'D'].includes(form.value.answerSingle)) {
    form.value.answerSingle = 'A'
  }
})
</script>

<template>
  <section class="bank-page" aria-label="个人题库">
    <header class="page-heading">
      <h1>个人题库</h1>
      <p>按知识库、题型、难度和来源管理个人题目，支持导入导出与来源核对。</p>
    </header>

    <div class="toolbar filters" aria-label="筛选">
      <label>知识库
        <select v-model="filters.kbId" aria-label="知识库筛选" @change="reload(1)">
          <option value="">全部知识库</option>
          <option v-for="lib in libraries.items" :key="lib.id" :value="lib.id">{{ lib.name }}</option>
        </select>
      </label>
      <label>题型
        <select v-model="filters.type" aria-label="题型筛选" @change="reload(1)">
          <option value="">全部题型</option>
          <option v-for="type in TYPE_ORDER" :key="type" :value="type">{{ TYPE_LABELS[type] }}</option>
        </select>
      </label>
      <label>难度
        <select v-model="filters.difficulty" aria-label="难度筛选" @change="reload(1)">
          <option value="">全部难度</option>
          <option v-for="level in [1, 2, 3, 4, 5]" :key="level" :value="String(level)">{{ level }}</option>
        </select>
      </label>
      <label>来源
        <select v-model="filters.origin" aria-label="来源筛选" @change="reload(1)">
          <option value="">全部来源</option>
          <option value="generated">生成</option>
          <option value="manual">手动</option>
          <option value="imported">导入</option>
        </select>
      </label>
      <label>搜索题干
        <input v-model="filters.q" aria-label="搜索题干" placeholder="搜索题干" @keyup.enter="search" />
      </label>
      <button type="button" class="primary" @click="search">搜索</button>
    </div>

    <div class="toolbar actions" aria-label="题库操作">
      <button type="button" class="primary" :disabled="busy" @click="openCreate">新增题目</button>
      <button type="button" :disabled="busy" @click="chooseImportFile">导入 JSON</button>
      <input
        ref="fileInput"
        class="visually-hidden"
        type="file"
        accept="application/json,.json"
        aria-label="选择题库 JSON 文件"
        @change="pickImportFile"
      />
      <button type="button" :disabled="busy" @click="prepareExport">导出 JSON</button>
      <span class="batch">
        <label>批量难度
          <select v-model.number="batchDifficulty" aria-label="批量难度">
            <option v-for="level in [1, 2, 3, 4, 5]" :key="level" :value="level">{{ level }}</option>
          </select>
        </label>
        <button type="button" :disabled="busy || !selected.length" @click="applyBatchDifficulty">
          批量改难度
        </button>
        <button type="button" :disabled="busy || !selected.length" @click="batchDelete">批量删除</button>
      </span>
    </div>

    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>

    <section v-if="detailOpen && detail" class="panel" role="dialog" aria-label="题目详情">
      <header class="panel-head">
        <h2>题目详情</h2>
        <button type="button" @click="closeDetail">关闭</button>
      </header>
      <p><strong>题型：</strong>{{ TYPE_LABELS[detail.type] || detail.type }} · 难度 {{ detail.difficulty }}</p>
      <p><strong>题干：</strong>{{ detail.stem }}</p>
      <ul v-if="detail.options.length" class="options">
        <li v-for="option in detail.options" :key="option.key">{{ option.key }}. {{ option.text }}</li>
      </ul>
      <p><strong>答案：</strong>{{ detail.answer }}</p>
      <p v-if="detail.explanation"><strong>解析：</strong>{{ detail.explanation }}</p>
      <div v-if="detail.rubric.length">
        <strong>评分要点：</strong>
        <ul>
          <li v-for="(point, index) in detail.rubric" :key="index">{{ point }}</li>
        </ul>
      </div>
      <p v-if="detail.tags.length"><strong>标签：</strong>{{ detail.tags.join('、') }}</p>
      <p><strong>来源：</strong>{{ originLabel(detail.origin) }} · 创建于 {{ detail.created_at }}</p>
      <div class="sources">
        <strong>来源片段：</strong>
        <p v-if="!detail.source_refs.length" class="hint">无来源片段</p>
        <p v-for="(source, index) in detail.source_refs" :key="index">
          <RouterLink v-if="source.document_id" :to="sourceLink(source)">
            {{ source.title || source.document_id }}
          </RouterLink>
          <span v-else>{{ source.title || '来源' }}</span>
          <span v-if="source.section"> · {{ source.section }}</span>
          <span v-if="source.snippet"> · {{ source.snippet }}</span>
        </p>
      </div>
    </section>

    <section
      v-if="formOpen"
      class="panel form-panel"
      role="dialog"
      :aria-label="editingId ? '编辑题目' : '新增题目'"
    >
      <header class="panel-head">
        <h2>{{ editingId ? '编辑题目' : '新增题目' }}</h2>
        <button type="button" @click="closeForm">关闭</button>
      </header>
      <p v-if="formError" role="alert">{{ formError }}</p>
      <fieldset>
        <legend>知识库</legend>
        <label v-for="lib in libraries.items" :key="lib.id" class="check">
          <input v-model="form.kb_ids" type="checkbox" :value="lib.id" /> {{ lib.name }}
        </label>
        <p v-if="!libraries.items.length" class="hint">暂无可用知识库</p>
      </fieldset>
      <div class="form-grid">
        <label>题型
          <select v-model="form.type" aria-label="题型">
            <option v-for="type in TYPE_ORDER" :key="type" :value="type">{{ TYPE_LABELS[type] }}</option>
          </select>
        </label>
        <label>难度
          <input v-model.number="form.difficulty" type="number" min="1" max="5" aria-label="难度" />
        </label>
        <label class="wide">题干
          <textarea v-model="form.stem" rows="2" aria-label="题干" />
        </label>
        <template v-if="form.type === 'single' || form.type === 'multiple'">
          <label v-for="option in form.options" :key="option.key" class="option-field">
            选项 {{ option.key }}
            <input v-model="option.text" :aria-label="'选项 ' + option.key" />
          </label>
          <label v-if="form.type === 'single'">正确答案
            <select v-model="form.answerSingle" aria-label="正确答案">
              <option v-for="option in form.options" :key="option.key" :value="option.key">{{ option.key }}</option>
            </select>
          </label>
          <fieldset v-else class="wide">
            <legend>正确答案（多选）</legend>
            <label v-for="option in form.options" :key="option.key" class="check">
              <input
                v-model="form.answerMultiple"
                type="checkbox"
                :value="option.key"
                :aria-label="'正确答案 ' + option.key"
              /> {{ option.key }}
            </label>
          </fieldset>
        </template>
        <label v-else-if="form.type === 'judge'">正确答案
          <select v-model="form.answerJudge" aria-label="正确答案">
            <option value="正确">正确</option>
            <option value="错误">错误</option>
          </select>
        </label>
        <label v-else-if="form.type === 'blank'" class="wide">答案
          <input v-model="form.answerText" aria-label="正确答案" placeholder="同义答案用 | 分隔" />
        </label>
        <template v-else>
          <label class="wide">参考答案
            <textarea v-model="form.answerText" rows="2" aria-label="参考答案" />
          </label>
          <label class="wide">评分要点
            <textarea v-model="form.rubricText" rows="3" aria-label="评分要点" placeholder="每行一条" />
          </label>
        </template>
        <label class="wide">解析
          <textarea v-model="form.explanation" rows="2" aria-label="解析" />
        </label>
        <label class="wide">标签
          <input v-model="form.tagsText" aria-label="标签" placeholder="多个标签用逗号分隔" />
        </label>
      </div>
      <div class="panel-actions">
        <button type="button" class="primary" :disabled="busy" @click="saveQuestion">保存题目</button>
        <button type="button" @click="closeForm">取消</button>
      </div>
    </section>

    <section
      v-if="importPreviewData"
      class="panel"
      role="dialog"
      aria-label="导入预览"
    >
      <header class="panel-head">
        <h2>导入预览</h2>
        <button type="button" @click="cancelImport">关闭</button>
      </header>
      <p>{{ importFile }} · 共 {{ importPreviewData.total }} 题</p>
      <ul class="preview-list">
        <li v-for="row in importPreviewData.rows.slice(0, 10)" :key="row.row">
          第 {{ row.row }} 行 · {{ row.type }} · {{ row.stem }}
          <span v-if="!row.valid" class="bad">格式无效</span>
        </li>
      </ul>
      <div class="panel-actions">
        <button type="button" class="primary" :disabled="busy" @click="confirmImport">确认导入</button>
        <button type="button" @click="cancelImport">取消</button>
      </div>
    </section>

    <section v-if="importReport" class="panel" aria-label="导入结果">
      <header class="panel-head">
        <h2>导入结果</h2>
        <button type="button" @click="importReport = null">关闭</button>
      </header>
      <p role="status">
        共 {{ importReport.total }} 行：新增 {{ importReport.imported }}，重复 {{ importReport.duplicates }}，失败 {{ importReport.failed }}
      </p>
      <ul class="report-list">
        <li v-for="item in importReport.results" :key="item.row">
          第 {{ item.row }} 行 · {{ statusText(item) }}
          <template v-if="item.key"> · 题键 {{ item.key.slice(0, 8) }}</template>
          <span v-if="item.errors.length" class="bad"> · {{ errorText(item.errors) }}</span>
        </li>
      </ul>
    </section>

    <section v-if="exportPreview" class="panel" role="dialog" aria-label="导出预览">
      <header class="panel-head">
        <h2>导出预览</h2>
        <button type="button" @click="cancelExport">关闭</button>
      </header>
      <p>将导出 {{ exportPreview.count }} 题（{{ exportPreview.filename }}）</p>
      <ul class="preview-list">
        <li v-for="(row, index) in exportPreview.rows.slice(0, 5)" :key="index">
          {{ row.type }} · {{ row.stem }}
        </li>
      </ul>
      <p v-if="!exportPreview.count" class="hint">当前筛选没有可导出的题目</p>
      <div class="panel-actions">
        <button type="button" class="primary" :disabled="!exportPreview.count" @click="confirmExport">
          确认下载
        </button>
        <button type="button" @click="cancelExport">取消</button>
      </div>
    </section>

    <p v-if="loading" role="status">正在读取题目…</p>
    <div v-else-if="!data.items.length" class="empty">
      <p>暂无题目</p>
      <p class="hint">调整筛选条件，或点击「新增题目」「导入 JSON」开始整理题库。</p>
    </div>
    <div v-else class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>
              <input
                type="checkbox"
                aria-label="全选题目"
                :checked="allSelected"
                @change="toggleAll"
              />
            </th>
            <th>题型</th>
            <th>题干</th>
            <th>难度</th>
            <th>来源</th>
            <th>标签</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in data.items" :key="item.id">
            <td>
              <input v-model="selected" type="checkbox" :value="item.id" :aria-label="'选择 ' + item.stem" />
            </td>
            <td class="nowrap"><span class="type-pill">{{ TYPE_LABELS[item.type] || item.type }}</span></td>
            <td class="stem-cell">{{ item.stem }}</td>
            <td class="nowrap center">{{ item.difficulty ?? '—' }}</td>
            <td class="nowrap">{{ originLabel(item.origin) }}</td>
            <td class="tag-cell">{{ item.tags.join('、') || '—' }}</td>
            <td>
              <div class="row-actions">
                <button type="button" @click="openDetail(item)">详情</button>
                <button type="button" :disabled="busy" @click="openEdit(item)">编辑</button>
                <button type="button" :disabled="busy" class="danger-text" @click="removeQuestion(item)">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <nav class="pager" aria-label="分页">
      <span>共 {{ data.total }} 题</span>
      <span>第 {{ data.page }}/{{ data.pages }} 页</span>
      <button type="button" :disabled="loading || data.page <= 1" @click="reload(data.page - 1)">上一页</button>
      <button type="button" :disabled="loading || data.page >= data.pages" @click="reload(data.page + 1)">下一页</button>
    </nav>
  </section>
</template>

<style scoped>
.bank-page { max-width: 1400px; margin: 0 auto; padding: 0; min-width: 0; display: grid; gap: 14px; }
.page-heading { margin-bottom: 2px; }
.toolbar { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; margin: 0; }
.filters {
  display: grid; grid-template-columns: repeat(5, minmax(120px, 1fr)) auto; gap: 12px;
  align-items: end; background: var(--surface); border: 1px solid var(--line);
  border-radius: 14px; padding: 14px 16px;
}
.filters button {
  height: 38px; padding: 0 20px; border-radius: 8px; border: 1px solid var(--action);
  background: var(--action); color: var(--on-action); font-weight: 600; font-size: 13px;
}
.filters button:not(:disabled):hover { background: var(--action-hover); color: var(--on-action); }
.toolbar label { display: grid; gap: 5px; font-size: 12px; font-weight: 500; color: var(--subtle); min-width: 0; }
.toolbar select, .toolbar input, .panel input, .panel select, .panel textarea {
  height: 38px; padding: 0 10px; border: 1px solid var(--line-strong); border-radius: 8px; font: inherit;
  font-weight: 400; font-size: 14px; color: var(--text); background: var(--surface); max-width: 100%; min-width: 0;
}
.panel textarea { height: auto; padding: 8px 10px; }
.toolbar button, .row-actions button, .panel button, .pager button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px; padding: 7px 11px;
  cursor: pointer; color: var(--text); font-size: 13px;
}
.toolbar button:not(:disabled):not(.primary):hover, .panel button:not(:disabled):not(.primary):hover,
.pager button:not(:disabled):hover, .row-actions button:not(:disabled):hover {
  background: var(--action-soft); border-color: var(--chip-line); color: var(--action);
}
.toolbar button:disabled, .panel button:disabled, .pager button:disabled, .row-actions button:disabled {
  opacity: .5; cursor: default;
}
.primary { background: var(--action) !important; border-color: var(--action) !important; color: var(--on-action) !important; font-weight: 600; }
.primary:not(:disabled):hover { background: var(--action-hover) !important; color: var(--on-action) !important; }
.filters .primary { height: 38px; padding: 0 20px; border-radius: 8px; font-size: 13px; }
.actions {
  align-items: center; background: var(--surface); border: 1px solid var(--line);
  border-radius: 14px; padding: 10px 14px; gap: 8px;
}
.batch { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; margin-left: auto; }
.batch label { display: flex; align-items: center; gap: 6px; }
.batch select { width: 68px; height: 34px; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); }
.panel {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px;
  margin: 0; display: grid; gap: 12px; min-width: 0; overflow-wrap: anywhere;
}
.panel-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.panel-head h2 { font-size: 17px; }
.panel fieldset { border: 1px solid var(--line); border-radius: 10px; padding: 9px 12px; min-width: 0; }
.panel legend { font-size: 13px; color: var(--subtle); padding: 0 4px; }
.panel .check { display: inline-flex; align-items: center; gap: 6px; margin-right: 12px; font-size: 13px; }
.panel .check input { width: 16px; height: 16px; }
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.form-grid label { display: grid; gap: 5px; font-size: 13px; color: var(--subtle); min-width: 0; }
.form-grid .wide { grid-column: 1 / -1; }
.panel-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.options { margin: 0; padding-left: 18px; display: grid; gap: 3px; }
.sources p { margin: 4px 0; font-size: 13px; overflow-wrap: anywhere; }
.sources a { color: var(--action); display: inline; }
.bad { color: var(--danger); }
.preview-list, .report-list { margin: 0; padding-left: 18px; display: grid; gap: 3px; font-size: 13px; }
.empty { padding: 28px 22px; border: 1px dashed var(--line-strong); border-radius: 14px; background: var(--surface); text-align: center; }
.empty p { margin: 3px 0; }
.hint { color: var(--subtle); font-size: 13px; margin: 0; }
.table-wrap {
  width: 100%; overflow-x: auto; background: var(--surface); border: 1px solid var(--line);
  border-radius: 14px; box-shadow: 0 1px 2px var(--shadow);
}
table { width: 100%; border-collapse: collapse; min-width: 920px; font-size: 13.5px; }
th, td { text-align: left; padding: 11px 12px; border-bottom: 1px solid var(--line-soft); vertical-align: middle; }
th {
  color: var(--text-muted); font-weight: 600; font-size: 12px; background: var(--surface-muted);
  border-bottom-color: var(--line); white-space: nowrap;
}
tbody tr:last-child td { border-bottom: 0; }
tbody tr:hover { background: var(--surface-muted); }
th:first-child, td:first-child { width: 44px; padding-right: 4px; }
.nowrap { white-space: nowrap; }
.center { text-align: center; }
.type-pill {
  display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px;
  background: var(--action-soft); color: var(--action); font-size: 12px; font-weight: 500;
}
.stem-cell { overflow-wrap: anywhere; min-width: 280px; line-height: 1.65; }
.tag-cell { color: var(--text-muted); max-width: 180px; overflow-wrap: anywhere; }
.row-actions { display: flex; gap: 6px; flex-wrap: nowrap; }
.row-actions button { padding: 5px 9px; font-size: 12.5px; white-space: nowrap; }
.danger-text:not(:disabled):hover { color: var(--danger) !important; background: var(--danger-bg) !important; border-color: var(--danger-line) !important; }
.pager {
  display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-size: 13px;
  color: var(--subtle); padding: 2px 4px;
}
.pager span:first-child { font-weight: 600; color: var(--text); }
.pager button { margin-left: 0; }
@media (max-width: 1100px) {
  .filters { grid-template-columns: repeat(3, minmax(120px, 1fr)); }
  .filters button { grid-column: 1 / -1; }
}
@media (max-width: 768px) {
  .form-grid { grid-template-columns: minmax(0, 1fr); }
  .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); padding: 12px; }
  .batch { margin-left: 0; width: 100%; }
  .actions { align-items: stretch; }
  .actions > button { flex: 1 1 auto; justify-content: center; }
}
</style>
