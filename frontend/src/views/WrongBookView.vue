<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useLibraries } from '../stores/libraries'
import {
  formatAccuracy, listWrongBook, removeWrongItem, retryWrongBook, retryWrongItem,
  shortDate, wrongStats, wrongStatusLabel,
  type WrongItem, type WrongList, type WrongStats,
} from '../api/bank'
import {
  TYPE_LABELS, TYPE_ORDER, formatScore, readAttempt, retryGrading, skipGrading, submitAttempt,
  type AttemptData, type AttemptInProgress, type AttemptResult,
} from '../api/quiz'
import ExamPlayer from '../components/ExamPlayer.vue'
import ExamResult from '../components/ExamResult.vue'

const libraries = useLibraries()
const filters = ref({ kbId: '', status: 'active', type: '' })
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const data = ref<WrongList>({ items: [], total: 0, status: 'active', mastery_threshold: 2 })
const stats = ref<WrongStats | null>(null)
const attempt = ref<AttemptInProgress | null>(null)
const answers = ref<Record<string, string>>({})
const result = ref<AttemptResult | null>(null)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const params: { kb_id?: string; status?: string; type?: string } = {
      status: filters.value.status,
    }
    if (filters.value.kbId) params.kb_id = filters.value.kbId
    if (filters.value.type) params.type = filters.value.type
    const [list, stat] = await Promise.all([
      listWrongBook(params),
      wrongStats(filters.value.kbId || undefined),
    ])
    data.value = list
    stats.value = stat
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    loading.value = false
  }
}

function reload() {
  void load()
}

async function startRetry(item?: WrongItem) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  result.value = null
  try {
    const body: Record<string, unknown> = {}
    if (filters.value.kbId) body.kb_id = filters.value.kbId
    const started = item
      ? await retryWrongItem(item.id)
      : await retryWrongBook(body)
    attempt.value = started
    answers.value = { ...(started.answers || {}) }
    notice.value = item ? '已开始单题重练' : '已开始错题重练'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function submitRetry() {
  if (!attempt.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    result.value = await submitAttempt(attempt.value.id, answers.value)
    attempt.value = null
    answers.value = {}
    notice.value = '重练已提交'
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function closeRetry() {
  attempt.value = null
  result.value = null
  answers.value = {}
}

async function refreshRetry() {
  if (!result.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const current: AttemptData = await readAttempt(result.value.id)
    if (current.status === 'submitted') result.value = current
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function retryGradingQuestion(questionId?: string) {
  if (!result.value || busy.value) return
  busy.value = true
  try {
    result.value = await retryGrading(result.value.id, questionId)
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function skipGradingQuestion(questionId: string) {
  if (!result.value || busy.value) return
  busy.value = true
  try {
    result.value = await skipGrading(result.value.id, questionId)
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function removeItem(item: WrongItem) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await removeWrongItem(item.id)
    notice.value = '已剔除该错题，不再参与重练'
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function statusClass(item: WrongItem) {
  return item.status
}

onMounted(async () => {
  try {
    await libraries.refresh()
  } catch {
    /* 库列表错误由 store 展示。 */
  }
  await load()
})

watch([() => filters.value.kbId, () => filters.value.status, () => filters.value.type], reload)
</script>

<template>
  <section class="wrongbook-page" aria-label="错题本">
    <header class="page-heading">
      <h1>错题本</h1>
      <p>按错次与最近答错顺序重练，连续答对达到阈值后自动标记为已掌握。</p>
    </header>

    <div class="toolbar" aria-label="错题筛选">
      <label>知识库
        <select v-model="filters.kbId" aria-label="知识库筛选">
          <option value="">全部知识库</option>
          <option v-for="lib in libraries.items" :key="lib.id" :value="lib.id">{{ lib.name }}</option>
        </select>
      </label>
      <label>状态
        <select v-model="filters.status" aria-label="状态筛选">
          <option value="active">未掌握</option>
          <option value="mastered">已掌握</option>
          <option value="removed">已剔除</option>
          <option value="all">全部</option>
        </select>
      </label>
      <label>题型
        <select v-model="filters.type" aria-label="题型筛选">
          <option value="">全部题型</option>
          <option v-for="type in TYPE_ORDER" :key="type" :value="type">{{ TYPE_LABELS[type] }}</option>
        </select>
      </label>
      <button type="button" class="primary" :disabled="busy" @click="startRetry()">开始重练</button>
    </div>

    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>

    <section v-if="attempt" class="retry-player" aria-label="错题重练">
      <header class="retry-head">
        <h2>错题重练</h2>
        <button type="button" :disabled="busy" @click="closeRetry">关闭重练</button>
      </header>
      <ExamPlayer
        :attempt="attempt"
        :answers="answers"
        :busy="busy"
        @update:answers="answers = $event"
        @submit="submitRetry"
      />
    </section>

    <section v-if="result" class="retry-result" aria-label="重练结果">
      <header class="retry-head">
        <h2>重练结果</h2>
        <button type="button" @click="closeRetry">返回错题本</button>
      </header>
      <ExamResult
        :result="result"
        :error="error"
        @retry-grading="retryGradingQuestion"
        @skip-grading="skipGradingQuestion"
        @refresh="refreshRetry"
      />
    </section>

    <div class="table-wrap">
      <p v-if="loading" role="status">正在读取错题…</p>
      <div v-else-if="!data.items.length" class="empty">
        <p>暂无错题</p>
        <p class="hint">当前状态下没有错题，可切换状态或知识库查看。</p>
      </div>
      <table v-else>
        <thead>
          <tr>
            <th>题干</th>
            <th>题型</th>
            <th>错次</th>
            <th>最近答错</th>
            <th>连续答对</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in data.items" :key="item.id" :class="statusClass(item)">
            <td class="stem-cell">
              {{ item.stem }}
              <span v-if="item.tags.length" class="tags">{{ item.tags.join('、') }}</span>
            </td>
            <td class="nowrap"><span class="type-pill">{{ TYPE_LABELS[item.type] || item.type }}</span></td>
            <td class="nowrap center count-num">{{ item.wrong_count }}</td>
            <td class="nowrap">{{ shortDate(item.last_wrong_at) }}</td>
            <td class="nowrap center">{{ item.consecutive_correct }}/{{ data.mastery_threshold }}</td>
            <td class="nowrap">
              <span class="status-badge" :class="item.status">{{ wrongStatusLabel(item.status) }}</span>
            </td>
            <td>
              <div class="row-actions">
                <button
                  type="button"
                  :disabled="busy || item.status !== 'active'"
                  @click="startRetry(item)"
                >重练</button>
                <button
                  type="button"
                  class="danger-text"
                  :disabled="busy || item.status === 'removed'"
                  @click="removeItem(item)"
                >剔除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <section class="stats" aria-label="错题统计">
      <h2>错题统计</h2>
      <div class="stat-cards">
        <p><strong>正确率</strong> {{ stats ? formatAccuracy(stats.total.accuracy) : '—' }}</p>
        <p v-if="stats">
          <strong>已答</strong> {{ stats.total.correct }}/{{ stats.total.answered }}
        </p>
        <p v-if="stats">
          <strong>掌握阈值</strong> 连对 {{ stats.mastery_threshold }} 次
        </p>
        <p v-if="stats">
          <strong>未掌握</strong> {{ stats.counts.active }} · 已掌握 {{ stats.counts.mastered }}
        </p>
      </div>
      <div class="stat-grid">
        <div>
          <h3>按知识库</h3>
          <p v-if="!stats?.by_kb.length" class="hint">暂无作答记录</p>
          <ul v-else>
            <li v-for="item in stats?.by_kb || []" :key="item.kb_id">
              {{ item.name || item.kb_id }}：{{ formatAccuracy(item.accuracy) }}（{{ item.correct }}/{{ item.answered }}）
            </li>
          </ul>
        </div>
        <div>
          <h3>按题型</h3>
          <p v-if="!stats?.by_type.length" class="hint">暂无作答记录</p>
          <ul v-else>
            <li v-for="item in stats?.by_type || []" :key="item.type">
              {{ (TYPE_LABELS as Record<string, string>)[item.type] || item.type }}：{{ formatAccuracy(item.accuracy) }}（{{ item.correct }}/{{ item.answered }}）
            </li>
          </ul>
        </div>
        <div>
          <h3>薄弱知识点</h3>
          <p v-if="!stats?.weak_tags.length" class="hint">暂无薄弱标签，可在题库为题目添加标签</p>
          <ul v-else class="tags-list">
            <li v-for="item in stats?.weak_tags || []" :key="item.tag">
              {{ item.tag }} <span class="hint">错 {{ item.wrong_count }} 次 · {{ item.question_count }} 题</span>
            </li>
          </ul>
        </div>
      </div>
      <p v-if="!stats" class="hint">正在读取统计…</p>
    </section>
  </section>
</template>

<style scoped>
.wrongbook-page { max-width: 1400px; margin: 0 auto; padding: 0; min-width: 0; display: grid; gap: 14px; }
.page-heading { margin-bottom: 2px; }
.toolbar {
  display: flex; flex-wrap: wrap; gap: 12px; align-items: end; margin: 0;
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 14px 16px;
}
.toolbar label { display: grid; gap: 5px; font-size: 12px; font-weight: 500; color: var(--subtle); min-width: 140px; }
.toolbar select {
  height: 38px; padding: 0 10px; border: 1px solid var(--line-strong); border-radius: 8px; font: inherit;
  font-size: 14px; color: var(--text); background: var(--surface); max-width: 100%;
}
.toolbar button, .row-actions button, .retry-head button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px; padding: 7px 12px;
  cursor: pointer; color: var(--text); font-size: 13px;
}
.toolbar button:not(:disabled):not(.primary):hover, .row-actions button:not(:disabled):hover,
.retry-head button:not(:disabled):hover {
  background: var(--action-soft); border-color: var(--chip-line); color: var(--action);
}
.toolbar button:disabled, .row-actions button:disabled { opacity: .5; cursor: default; }
.toolbar .primary { height: 38px; padding: 0 18px; }
.primary { background: var(--action) !important; border-color: var(--action) !important; color: var(--on-action) !important; font-weight: 600; }
.primary:not(:disabled):hover { background: var(--action-hover) !important; color: var(--on-action) !important; }
.retry-player, .retry-result {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 18px;
  margin: 0; display: grid; gap: 12px; min-width: 0;
}
.retry-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 10px; }
.retry-head h2 { font-size: 17px; }
.table-wrap {
  width: 100%; overflow-x: auto; background: var(--surface); border: 1px solid var(--line);
  border-radius: 14px; box-shadow: 0 1px 2px var(--shadow);
}
table { width: 100%; border-collapse: collapse; min-width: 860px; font-size: 13.5px; }
th, td { text-align: left; padding: 11px 12px; border-bottom: 1px solid var(--line-soft); vertical-align: middle; }
th {
  color: var(--text-muted); font-weight: 600; font-size: 12px; background: var(--surface-muted);
  border-bottom-color: var(--line); white-space: nowrap;
}
tbody tr:last-child td { border-bottom: 0; }
tbody tr:hover { background: var(--surface-muted); }
.nowrap { white-space: nowrap; }
.center { text-align: center; }
.count-num { font-weight: 700; color: var(--danger); font-variant-numeric: tabular-nums; }
.type-pill {
  display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px;
  background: var(--action-soft); color: var(--action); font-size: 12px; font-weight: 500;
}
.stem-cell { overflow-wrap: anywhere; min-width: 280px; line-height: 1.65; }
.tags { display: block; color: var(--subtle); font-size: 12px; margin-top: 4px; }
.status-badge { border-radius: 999px; padding: 3px 9px; font-size: 12px; font-weight: 500; background: var(--danger-bg); color: var(--danger); }
.status-badge.mastered { background: var(--success-bg); color: var(--success); }
.status-badge.removed { background: var(--surface-muted); color: var(--text-muted); }
.row-actions { display: flex; gap: 6px; flex-wrap: nowrap; }
.row-actions button { padding: 5px 9px; font-size: 12.5px; white-space: nowrap; }
.danger-text:not(:disabled):hover { color: var(--danger) !important; background: var(--danger-bg) !important; border-color: var(--danger-line) !important; }
.empty { padding: 30px 22px; background: var(--surface); border: 1px dashed var(--line-strong); border-radius: 14px; text-align: center; }
.empty p { margin: 3px 0; }
.hint { color: var(--subtle); font-size: 13px; margin: 0; }
.stats { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px; }
.stats h2 { font-size: 17px; margin-bottom: 12px; }
.stats h3 { font-size: 14px; margin-bottom: 8px; }
.stat-cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; font-size: 13px; }
.stat-cards p {
  margin: 0; background: var(--surface-muted); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px 12px; line-height: 1.6; color: var(--text-muted); overflow-wrap: anywhere;
}
.stat-cards strong { display: block; color: var(--text); font-size: 13px; margin-bottom: 2px; }
.stat-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
.stat-grid > div { background: var(--surface-muted); border: 1px solid var(--line); border-radius: 10px; padding: 12px; min-width: 0; }
.stat-grid ul { margin: 0; padding-left: 18px; display: grid; gap: 4px; font-size: 13px; line-height: 1.6; }
.tags-list { list-style: none; padding-left: 0 !important; }
@media (max-width: 1100px) {
  .stat-grid { grid-template-columns: minmax(0, 1fr); }
  .stat-cards { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 768px) {
  .toolbar { padding: 12px; }
  .toolbar label { flex: 1 1 140px; min-width: 0; }
  .stat-cards { grid-template-columns: minmax(0, 1fr); }
}
</style>
