<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useLibraries } from '../stores/libraries'
import {
  checkinPath, downloadPathMarkdown, generatePath, listPaths, readPath, reschedulePath,
  type LearningPathDetail, type LearningPathSummary, type PathCheckinAction, type PathTask,
} from '../api/paths'
import PathStage from '../components/PathStage.vue'
import TodayTasks from '../components/TodayTasks.vue'

const LEVELS = ['入门', '有基础', '进阶']
const RING_RADIUS = 42
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS

function isoOffset(days: number) {
  const now = new Date()
  const value = new Date(now.getFullYear(), now.getMonth(), now.getDate() + days)
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${value.getFullYear()}-${month}-${day}`
}

function messageOf(failure: unknown) {
  return failure instanceof Error ? failure.message : '操作失败，请稍后重试'
}

const libraries = useLibraries()
const goal = ref('')
const formKbIds = ref<string[]>([])
const level = ref(LEVELS[0])
const dailyMinutes = ref(60)
const startDate = ref(isoOffset(0))
const endDate = ref(isoOffset(13))
const reviewEnabled = ref(false)

const paths = ref<LearningPathSummary[]>([])
const selectedId = ref('')
const detail = ref<LearningPathDetail | null>(null)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const dateFilter = ref('')

const ringOffset = computed(() => {
  const percent = detail.value?.progress.percent || 0
  return RING_CIRCUMFERENCE * (1 - Math.min(100, Math.max(0, percent)) / 100)
})

const filteredStages = computed(() => {
  const stages = detail.value?.stages || []
  if (!dateFilter.value) return stages
  return stages
    .map(stage => ({
      ...stage,
      tasks: stage.tasks.filter(task => task.due_date === dateFilter.value),
    }))
    .filter(stage => stage.tasks.length > 0)
})

async function loadDetail() {
  if (!selectedId.value) {
    detail.value = null
    return
  }
  loading.value = true
  error.value = ''
  try {
    detail.value = await readPath(selectedId.value)
    dateFilter.value = ''
  } catch (failure) {
    error.value = messageOf(failure)
    detail.value = null
  } finally {
    loading.value = false
  }
}

async function refreshPaths() {
  paths.value = await listPaths()
  if (selectedId.value && !paths.value.some(item => item.id === selectedId.value)) {
    selectedId.value = ''
  }
}

async function loadPaths() {
  loading.value = true
  error.value = ''
  try {
    await refreshPaths()
    if (!selectedId.value && paths.value.length) {
      selectedId.value = paths.value[0].id
    }
    if (selectedId.value) await loadDetail()
  } catch (failure) {
    error.value = messageOf(failure)
  } finally {
    loading.value = false
  }
}

async function submitGenerate() {
  if (busy.value) return
  error.value = ''
  notice.value = ''
  if (!goal.value.trim()) {
    error.value = '请填写学习目标'
    return
  }
  if (!formKbIds.value.length) {
    error.value = '请选择知识库'
    return
  }
  if (!startDate.value || !endDate.value) {
    error.value = '请选择开始日期和结束日期'
    return
  }
  busy.value = true
  try {
    const created = await generatePath({
      goal: goal.value.trim(),
      kb_ids: formKbIds.value,
      level: level.value,
      daily_minutes: Number(dailyMinutes.value),
      start_date: startDate.value,
      end_date: endDate.value,
      review_enabled: reviewEnabled.value,
    })
    detail.value = created
    selectedId.value = created.id
    dateFilter.value = ''
    notice.value = '已生成学习路径'
    try {
      await refreshPaths()
    } catch {
      /* 列表刷新失败不影响当前详情。 */
    }
  } catch (failure) {
    error.value = messageOf(failure)
  } finally {
    busy.value = false
  }
}

async function actOnTask(task: PathTask, action: PathCheckinAction) {
  if (!detail.value || busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    detail.value = await checkinPath(detail.value.id, {
      task_id: task.id,
      action,
      revision: detail.value.revision,
    })
    notice.value = action === 'done' ? '已完成任务' : action === 'skip' ? '已跳过任务' : '已延期任务'
    try {
      await refreshPaths()
    } catch {
      /* 忽略列表刷新失败。 */
    }
  } catch (failure) {
    error.value = messageOf(failure)
    try {
      await refreshPaths()
      if (selectedId.value) await loadDetail()
    } catch {
      /* 保持当前详情。 */
    }
  } finally {
    busy.value = false
  }
}

async function reschedule() {
  if (!detail.value || busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    detail.value = await reschedulePath(detail.value.id, detail.value.revision)
    notice.value = '已重新排程'
    try {
      await refreshPaths()
    } catch {
      /* 忽略列表刷新失败。 */
    }
  } catch (failure) {
    error.value = messageOf(failure)
  } finally {
    busy.value = false
  }
}

async function exportMarkdown() {
  if (!detail.value || busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const { blob, filename } = await downloadPathMarkdown(detail.value.id)
    if (typeof document !== 'undefined' && typeof URL !== 'undefined') {
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = filename
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(url)
    }
    notice.value = '已导出 Markdown'
  } catch (failure) {
    error.value = messageOf(failure)
  } finally {
    busy.value = false
  }
}

function selectPath() {
  void loadDetail()
}

onMounted(async () => {
  try {
    await libraries.refresh()
  } catch {
    /* 库列表错误由 store 展示。 */
  }
  await loadPaths()
})
</script>

<template>
  <section class="paths-page" aria-label="学习路径">
    <header class="page-heading">
      <h1>学习路径</h1>
      <p>按目标、水平和每日时间生成阅读、练习与错题复习安排，打卡后自动重排剩余任务。</p>
    </header>

    <form class="path-form" aria-label="生成学习路径" @submit.prevent="submitGenerate">
      <h2>生成学习路径</h2>
      <label class="field goal-field">
        学习目标
        <input
          v-model="goal" type="text" maxlength="200" placeholder="例如：两周内掌握 CSS 布局"
          aria-label="学习目标"
        >
      </label>
      <fieldset class="kb-field">
        <legend>关联知识库</legend>
        <div class="kb-options">
          <label v-for="lib in libraries.items" :key="lib.id" class="kb-option">
            <input v-model="formKbIds" type="checkbox" :value="lib.id">
            <span>{{ lib.name }}</span>
          </label>
          <span v-if="!libraries.items.length" class="hint">暂无可选知识库</span>
        </div>
      </fieldset>
      <div class="form-row">
        <label class="field">
          当前水平
          <select v-model="level" aria-label="当前水平">
            <option v-for="item in LEVELS" :key="item" :value="item">{{ item }}</option>
          </select>
        </label>
        <label class="field">
          每日分钟数
          <input
            v-model.number="dailyMinutes" type="number" min="10" max="720" step="5"
            aria-label="每日分钟数"
          >
        </label>
        <label class="field">
          开始日期
          <input v-model="startDate" type="date" aria-label="开始日期">
        </label>
        <label class="field">
          结束日期
          <input v-model="endDate" type="date" aria-label="结束日期">
        </label>
      </div>
      <label class="check-field">
        <input v-model="reviewEnabled" type="checkbox" aria-label="联动错题本">
        <span>联动错题本（每天预留 20% 时间复习活跃错题）</span>
      </label>
      <div class="form-actions">
        <button type="submit" class="primary" :disabled="busy">生成学习路径</button>
      </div>
    </form>

    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>

    <section v-if="paths.length > 1" class="path-switcher" aria-label="已保存计划">
      <label>
        选择计划
        <select v-model="selectedId" aria-label="选择计划" @change="selectPath">
          <option v-for="item in paths" :key="item.id" :value="item.id">
            {{ item.goal }}（{{ item.start_date }} ~ {{ item.target_date }}）
          </option>
        </select>
      </label>
    </section>

    <p v-if="loading" role="status">正在读取学习路径…</p>
    <div v-else-if="!detail" class="empty">
      <p>暂无学习路径</p>
      <p class="hint">填写目标、知识库和时间安排，生成一条个人学习路径。</p>
    </div>

    <div v-else class="path-content">
      <section class="path-card" aria-label="当前学习路径">
        <header class="path-head">
          <div class="path-title">
            <h2>{{ detail.goal }}</h2>
            <p class="path-meta">
              {{ detail.level }} · {{ detail.start_date }} ~ {{ detail.target_date }}
              · 每日 {{ detail.daily_minutes }} 分钟
            </p>
          </div>
          <div class="path-actions">
            <button type="button" class="primary" :disabled="busy" @click="reschedule">
              重新排程
            </button>
            <button type="button" :disabled="busy" @click="exportMarkdown">导出 Markdown</button>
          </div>
        </header>

        <section class="path-summary" aria-label="学习进度">
          <div
            class="progress-ring" role="img"
            :aria-label="`学习进度 ${detail.progress.percent}%`"
          >
            <svg viewBox="0 0 100 100" aria-hidden="true">
              <circle class="ring-track" cx="50" cy="50" :r="RING_RADIUS" />
              <circle
                class="ring-value" cx="50" cy="50" :r="RING_RADIUS"
                :stroke-dasharray="RING_CIRCUMFERENCE" :stroke-dashoffset="ringOffset"
              />
            </svg>
            <span class="ring-label" aria-hidden="true">{{ detail.progress.percent }}%</span>
          </div>
          <div class="summary-text">
            <p class="progress-text">
              学习进度 {{ detail.progress.percent }}%，已完成 {{ detail.progress.done }}/{{ detail.progress.total }} 项任务
            </p>
            <p class="streak">连续打卡 {{ detail.streak.days }} 天</p>
            <p class="minutes">
              今日 {{ detail.today_minutes.done }}/{{ detail.today_minutes.budget }} 分钟（计划 {{ detail.today_minutes.planned }} 分钟）
            </p>
            <p v-if="detail.review.empty" class="review-empty" role="status">
              {{ detail.review.message }}
            </p>
          </div>
        </section>
      </section>

      <TodayTasks
        :tasks="detail.today_tasks"
        :busy="busy"
        @complete="actOnTask($event, 'done')"
        @skip="actOnTask($event, 'skip')"
        @postpone="actOnTask($event, 'postpone')"
      />

      <section class="stage-filter" aria-label="日期筛选">
        <label>
          按日期筛选
          <input v-model="dateFilter" type="date" aria-label="按日期筛选">
        </label>
        <button v-if="dateFilter" type="button" @click="dateFilter = ''">清除日期</button>
      </section>

      <p v-if="dateFilter && !filteredStages.length" class="hint date-empty">该日期没有任务</p>
      <div class="stage-list">
        <PathStage
          v-for="stage in filteredStages" :key="stage.id" :stage="stage" :busy="busy"
          @complete="actOnTask($event, 'done')"
          @skip="actOnTask($event, 'skip')"
          @postpone="actOnTask($event, 'postpone')"
        />
      </div>
    </div>
  </section>
</template>

<style scoped>
.paths-page { max-width: 1400px; margin: 0 auto; padding: 0; min-width: 0; display: grid; gap: 14px; }
.page-heading { margin-bottom: 2px; }
.path-form {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 18px 20px; margin: 0; display: grid; gap: 14px; min-width: 0;
  box-shadow: 0 1px 2px var(--shadow);
}
.path-form h2 { margin: 0; font-size: 17px; }
.field { display: grid; gap: 5px; font-size: 12px; font-weight: 500; color: var(--text-muted); min-width: 0; }
.goal-field { width: 100%; }
.field input, .field select, .form-row input, .form-row select, .path-switcher select, .stage-filter input {
  height: 38px; padding: 0 10px; border: 1px solid var(--line-strong); border-radius: 8px;
  font: inherit; font-weight: 400; font-size: 14px; color: var(--text); background: var(--surface); min-width: 0; max-width: 100%;
}
.form-row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.kb-field { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin: 0; min-width: 0; background: var(--surface-muted); }
.kb-field legend { font-size: 13px; color: var(--text-muted); padding: 0 4px; }
.kb-options { display: flex; flex-wrap: wrap; gap: 10px 16px; }
.kb-option, .check-field { display: flex; align-items: center; gap: 6px; font-size: 14px; min-width: 0; overflow-wrap: anywhere; }
.kb-option input, .check-field input { accent-color: var(--action); width: 16px; height: 16px; }
.check-field { color: var(--text); }
.form-actions { display: flex; gap: 8px; flex-wrap: wrap; }
button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px;
  padding: 7px 12px; cursor: pointer; color: var(--text); font: inherit; font-size: 13px;
}
button:not(:disabled):hover { background: var(--action-soft); border-color: var(--chip-line); color: var(--action); }
button:disabled { opacity: .5; cursor: default; }
.primary { background: var(--action) !important; border-color: var(--action) !important; color: var(--on-action) !important; font-weight: 600; }
.primary:not(:disabled):hover { background: var(--action-hover) !important; color: var(--on-action) !important; }
path, circle { fill: none; }
.path-switcher { margin: 0; }
.path-switcher label, .stage-filter label { display: inline-flex; gap: 8px; align-items: center; font-size: 13px; color: var(--text-muted); }
.path-content { display: grid; gap: 14px; margin: 0; min-width: 0; }
.path-card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 18px 20px; display: grid; gap: 14px; min-width: 0; box-shadow: 0 1px 2px var(--shadow);
}
.path-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; }
.path-title { min-width: 0; }
.path-title h2 { margin: 0; font-size: 20px; overflow-wrap: anywhere; line-height: 1.45; }
.path-meta { margin: 6px 0 0; color: var(--text-muted); font-size: 13px; overflow-wrap: anywhere; }
.path-actions { display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; }
.path-summary {
  display: flex; gap: 20px; align-items: center; flex-wrap: wrap;
  background: var(--surface-muted); border: 1px solid var(--line); border-radius: 12px; padding: 14px 16px;
}
.progress-ring { position: relative; width: 96px; height: 96px; flex: 0 0 auto; }
.progress-ring svg { width: 100%; height: 100%; transform: rotate(-90deg); }
.progress-ring circle { stroke-width: 9; }
.ring-track { stroke: var(--line); }
.ring-value { stroke: var(--action); stroke-linecap: round; transition: stroke-dashoffset .2s ease; }
.ring-label {
  position: absolute; inset: 0; display: grid; place-items: center;
  font-weight: 700; font-size: 18px; color: var(--text);
}
.summary-text { display: grid; gap: 5px; min-width: 0; }
.summary-text p { margin: 0; overflow-wrap: anywhere; }
.progress-text { font-weight: 600; }
.streak { color: var(--text-muted); font-size: 14px; }
.minutes { color: var(--text-muted); font-size: 14px; }
.review-empty {
  background: var(--warning-bg); border: 1px solid var(--warning-line); color: var(--warning);
  border-radius: 8px; padding: 6px 10px; font-size: 13px;
}
.stage-filter {
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 10px 14px;
}
.stage-filter input { height: 34px; }
.stage-list { display: grid; gap: 12px; min-width: 0; }
.hint { color: var(--text-muted); font-size: 13px; margin: 0; }
.empty {
  background: var(--surface); border: 1px dashed var(--line-strong); border-radius: 14px;
  padding: 28px 22px; margin: 0; text-align: center;
}
.empty p { margin: 4px 0; }
.date-empty { padding: 4px 2px; }
@media (prefers-reduced-motion: reduce) {
  .ring-value { transition: none; }
}
@media (max-width: 768px) {
  .form-row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .path-head { flex-direction: column; }
  .path-actions { justify-content: flex-start; }
  .path-form, .path-card { padding: 14px; }
  .path-summary { padding: 12px; }
}
</style>
