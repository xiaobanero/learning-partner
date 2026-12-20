<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  loadOverview,
  type DashboardBlock, type DashboardDocument, type DashboardOverview, type DashboardTask,
} from '../api/dashboard'
import { STATUS_LABEL } from '../api/documents'
import { checkinPath, type PathTask } from '../api/paths'
import { useAuth } from '../stores/auth'
import { useLibraries } from '../stores/libraries'
import TodayTasks from '../components/TodayTasks.vue'

type TaskAction = 'done' | 'skip' | 'postpone'

const auth = useAuth()
const libraries = useLibraries()
const data = ref<DashboardOverview | null>(null)
const loading = ref(true)
const error = ref('')
const actionError = ref('')
const notice = ref('')
const busy = ref(false)
let ticket = 0
let lastKey = ''

const scopeKey = computed(() => `${auth.user?.id || ''}:${libraries.current?.id || ''}`)
const selectedName = computed(() => {
  const selected = data.value?.scope.libraries.find(item => item.id === data.value?.scope.kb_id)
  return selected?.name || libraries.current?.name || ''
})
const scopeLabel = computed(() => {
  const scope = data.value?.scope
  if (!scope) return ''
  if (scope.kb_id) return selectedName.value || '当前知识库'
  if (scope.libraries.length) return `全部授权库（${scope.libraries.length} 个）`
  return '未选择知识库'
})
const tasks = computed<DashboardTask[]>(() => data.value?.today_tasks || [])
const recentDocs = computed<DashboardDocument[]>(() => data.value?.recent_documents || [])
const wrongItems = computed(() => data.value?.wrongbook.items || [])
const features = computed(() => data.value?.features || null)
const taskEmptyText = computed(() => data.value?.plans.has_plan
  ? '今天没有待办任务' : '还没有学习计划，先制定一个学习计划')
const emptyTarget = computed(() => {
  const kbId = data.value?.scope.kb_id
  return kbId ? `/libraries/${kbId}` : '/libraries'
})

function messageOf(failure: unknown) {
  return failure instanceof Error ? failure.message : '操作失败，请稍后重试'
}

function blockError(name: DashboardBlock) {
  return data.value?.errors?.[name] || ''
}

function statusLabel(doc: DashboardDocument) {
  return STATUS_LABEL[doc.status] || doc.status
}

function featureTime(value?: string | null) {
  if (!value) return ''
  const moment = new Date(value)
  if (Number.isNaN(moment.getTime())) return value
  return moment.toLocaleString('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
  })
}

async function fetchOverview(options: { clear?: boolean } = {}) {
  const currentTicket = ++ticket
  const key = scopeKey.value
  const kbId = libraries.current?.id || ''
  if (options.clear) {
    data.value = null
    loading.value = true
  }
  error.value = ''
  try {
    const result = await loadOverview(kbId || undefined)
    if (currentTicket !== ticket || key !== scopeKey.value) return
    data.value = result
  } catch (failure) {
    if (currentTicket !== ticket || key !== scopeKey.value) return
    error.value = messageOf(failure)
    if (options.clear) data.value = null
  } finally {
    if (currentTicket === ticket) loading.value = false
  }
}

function reload() {
  return fetchOverview()
}

function retry() {
  return fetchOverview({ clear: !data.value })
}

async function act(task: PathTask, action: TaskAction) {
  const item = task as DashboardTask
  if (busy.value || !item.path_id) return
  busy.value = true
  actionError.value = ''
  notice.value = ''
  try {
    await checkinPath(item.path_id, {
      task_id: item.id,
      action,
      revision: item.path_revision,
    })
    notice.value = action === 'done' ? '已完成任务' : action === 'skip' ? '已跳过任务' : '已延期任务'
    await reload()
  } catch (failure) {
    actionError.value = messageOf(failure)
  } finally {
    busy.value = false
  }
}

watch(
  [() => libraries.loading, scopeKey],
  ([isLoading, key]) => {
    if (isLoading) return
    if (key === lastKey && data.value) return
    lastKey = key
    actionError.value = ''
    notice.value = ''
    void fetchOverview({ clear: true })
  },
  { immediate: true },
)
</script>

<template>
  <div class="dashboard-page">
    <header class="dash-head">
      <div>
        <h1>工作台</h1>
        <p v-if="data" class="scope">{{ scopeLabel }} · {{ data.today }}</p>
      </div>
      <div class="actions">
        <RouterLink class="head-link" to="/paths">查看学习路径</RouterLink>
        <button v-if="auth.isAdmin" type="button" class="primary" @click="$router.push('/onboarding')">首启向导</button>
      </div>
    </header>

    <p v-if="loading && !data" role="status" class="hint">正在加载工作台…</p>

    <section v-else-if="!data && error" class="state-panel" role="alert">
      <h2>工作台服务暂时不可用</h2>
      <p>{{ error }}</p>
      <div class="actions">
        <button type="button" class="primary" @click="retry">重试</button>
        <RouterLink to="/libraries">返回知识库</RouterLink>
      </div>
    </section>

    <template v-else-if="data">
      <p v-if="error" role="alert" class="banner">
        {{ error }}<button type="button" @click="retry">重试</button>
      </p>
      <p v-if="notice" role="status" class="notice">{{ notice }}</p>
      <p v-if="actionError" role="alert" class="banner">{{ actionError }}</p>

      <section v-if="data.state === 'no_library'" class="state-panel" role="status">
        <h2>{{ auth.isAdmin ? '还没有知识库' : '暂无可访问的知识库' }}</h2>
        <p v-if="auth.isAdmin">创建知识库并导入资料后，工作台会显示今日任务、统计和最近入库。</p>
        <p v-else>请联系管理员授予知识库。</p>
        <div class="actions">
          <RouterLink class="primary-link" to="/libraries">
            {{ auth.isAdmin ? '新建知识库' : '查看知识库' }}
          </RouterLink>
          <button v-if="!auth.isAdmin" type="button" @click="retry">刷新</button>
        </div>
      </section>

      <template v-else>
        <section v-if="data.state === 'empty'" class="state-panel empty-guide" role="status">
          <h2>当前知识库还没有资料</h2>
          <p>导入或上传第一份资料后，工作台会显示文档统计、今日任务与最近入库。</p>
          <div class="actions">
            <RouterLink class="primary-link" :to="emptyTarget">导入资料</RouterLink>
            <RouterLink to="/paths">制定学习计划</RouterLink>
          </div>
        </section>

        <div class="dash-grid">
          <div class="dash-main">
            <div v-if="blockError('today_tasks')" class="block-error" role="alert">
              {{ blockError('today_tasks') }}
              <button type="button" @click="reload">重试</button>
            </div>
            <TodayTasks
              v-else
              :tasks="tasks"
              :busy="busy"
              :empty-text="taskEmptyText"
              plan-href="/paths"
              @complete="act($event, 'done')"
              @skip="act($event, 'skip')"
              @postpone="act($event, 'postpone')"
            />

            <div v-if="blockError('stats')" class="block-error" role="alert">
              {{ blockError('stats') }}
              <button type="button" @click="reload">重试</button>
            </div>
            <section v-else class="stat-grid" aria-label="学习统计">
              <article class="stat-card">
                <span>文档</span><strong>{{ data.stats.documents }}</strong>
              </article>
              <article class="stat-card">
                <span>块</span><strong>{{ data.stats.chunks }}</strong>
              </article>
              <article class="stat-card">
                <span>实体</span><strong>{{ data.stats.entities }}</strong>
              </article>
              <article class="stat-card">
                <span>问答</span><strong>{{ data.stats.qa }}</strong>
              </article>
            </section>

            <div class="columns">
              <section class="panel" aria-label="最近入库">
                <header class="panel-head">
                  <h2>最近入库</h2>
                  <RouterLink v-if="data.scope.kb_id" :to="'/libraries/' + data.scope.kb_id">
                    全部资料
                  </RouterLink>
                </header>
                <div v-if="blockError('recent_documents')" class="block-error" role="alert">
                  {{ blockError('recent_documents') }}
                  <button type="button" @click="reload">重试</button>
                </div>
                <p v-else-if="!recentDocs.length" class="hint">暂无最近入库资料</p>
                <ul v-else class="doc-list">
                  <li v-for="doc in recentDocs" :key="doc.id" class="doc-item">
                    <div class="doc-main">
                      <RouterLink :to="doc.href" class="doc-title">{{ doc.title }}</RouterLink>
                      <span class="status" :class="doc.status">{{ statusLabel(doc) }}</span>
                      <p v-if="doc.status === 'failed'" class="doc-error">
                        {{ doc.error || '入库失败' }}
                      </p>
                      <p class="meta">{{ doc.kb_name }} · {{ doc.local_date }}</p>
                    </div>
                    <RouterLink v-if="doc.retry_href" :to="doc.retry_href" class="retry-link">
                      去重试
                    </RouterLink>
                  </li>
                </ul>
              </section>

              <section class="panel" aria-label="待复习">
                <header class="panel-head">
                  <h2>待复习</h2>
                  <span class="count">{{ data.wrongbook.pending_review }} 项</span>
                  <RouterLink to="/wrongbook">错题本</RouterLink>
                </header>
                <div v-if="blockError('wrongbook')" class="block-error" role="alert">
                  {{ blockError('wrongbook') }}
                  <button type="button" @click="reload">重试</button>
                </div>
                <p v-else-if="!wrongItems.length" class="hint">暂无待复习错题</p>
                <ul v-else class="wrong-list">
                  <li v-for="item in wrongItems" :key="item.id" class="wrong-item">
                    <RouterLink :to="item.href">{{ item.stem }}</RouterLink>
                    <span class="meta">错 {{ item.wrong_count }} 次</span>
                  </li>
                </ul>
              </section>
            </div>
          </div>

          <div class="side-status" role="complementary" aria-label="系统状态">
            <section v-if="data.service" class="panel status-card" aria-label="服务状态">
              <h2>服务状态</h2>
              <p class="model-title">{{ data.service.models.title }}</p>
              <dl>
                <div><dt>数据库</dt><dd>{{ data.service.health.database }}</dd></div>
                <div><dt>向量库</dt><dd>{{ data.service.health.storage.vdb || '—' }}</dd></div>
                <div><dt>图谱</dt><dd>{{ data.service.health.storage.graph || '—' }}</dd></div>
              </dl>
              <div v-if="blockError('service')" role="alert" class="block-error">
                {{ blockError('service') }}
                <button type="button" @click="reload">重试</button>
              </div>
              <template v-else>
                <p class="queue">失败入库 {{ data.service.failed_ingestions.count }} 条</p>
                <ul v-if="data.service.failed_ingestions.items.length" class="failed-list">
                  <li v-for="item in data.service.failed_ingestions.items" :key="item.id">
                    <RouterLink :to="item.href">{{ item.title }}</RouterLink>
                    <span class="meta">{{ item.error || '入库失败' }}</span>
                  </li>
                </ul>
              </template>
            </section>

            <section v-if="features" class="panel status-card" aria-label="功能状态">
              <h2>功能状态</h2>
              <div class="feature-row">
                <span>备份</span>
                <span class="feature-state" :class="features.backup.state">{{ features.backup.label }}</span>
              </div>
              <div v-if="features.backup.state === 'failed'" class="backup-failure">
                <p v-if="features.backup.last_error" class="backup-error">{{ features.backup.last_error }}</p>
                <p v-if="features.backup.last_backup_at" class="meta">
                  最近备份 {{ featureTime(features.backup.last_backup_at) }}
                </p>
                <RouterLink :to="features.backup.href || '/settings/data'" class="failure-link">
                  查看失败原因
                </RouterLink>
              </div>
              <div v-else class="feature-row backup-ok">
                <span class="meta">
                  {{ features.backup.last_backup_at
                    ? `最近备份 ${featureTime(features.backup.last_backup_at)}` : '暂无备份记录' }}
                </span>
                <RouterLink :to="features.backup.href || '/settings/data'">备份设置</RouterLink>
              </div>
              <p class="feature-row">
                <span>微信</span>
                <span class="feature-state" :class="features.wechat.state">{{ features.wechat.label }}</span>
              </p>
              <div v-if="features.wechat.state === 'failed'" class="backup-failure">
                <p v-if="features.wechat.last_error" class="backup-error">{{ features.wechat.last_error }}</p>
                <RouterLink :to="features.wechat.href || '/wechat'" class="failure-link">查看微信连接</RouterLink>
              </div>
              <div v-else-if="features.wechat.href" class="feature-row backup-ok">
                <span class="meta">{{ features.wechat.connected ? '连接正常' : '' }}</span>
                <RouterLink :to="features.wechat.href">{{ auth.isAdmin ? '微信设置' : '查看微信记录' }}</RouterLink>
              </div>
            </section>
          </div>
        </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
.dashboard-page { max-width: 1440px; margin: 0 auto; padding: 0; display: grid; gap: 16px; min-width: 0; }
.dash-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; flex-wrap: wrap; }
.dash-head h1 { font-size: 26px; margin: 0; }
.scope { margin: 6px 0 0; color: var(--text-muted); font-size: 14px; }
.head-link, .panel a, .state-panel a { color: var(--action); text-decoration: none; font-size: 14px; }
.head-link {
  border: 1px solid var(--line); background: var(--surface); border-radius: 9px; padding: 8px 13px;
  font-size: 13px; font-weight: 500;
}
.head-link:hover { background: var(--action-soft); border-color: var(--chip-line); text-decoration: none; }
.panel a:hover, .state-panel a:hover { text-decoration: underline; }
.dash-head .primary { border-radius: 9px; padding: 8px 15px; font-size: 13px; }
.primary:not(:disabled):hover { background: var(--action-hover) !important; color: var(--on-action) !important; }
.hint { color: var(--text-muted); font-size: 14px; margin: 0; }
.banner, .block-error {
  background: var(--danger-bg); border: 1px solid var(--danger-line); color: var(--danger);
  border-radius: 10px; padding: 10px 12px; margin: 0; display: flex; align-items: center;
  justify-content: space-between; gap: 12px; flex-wrap: wrap; font-size: 14px;
}
.notice {
  background: var(--success-bg); color: var(--success); border-radius: 10px;
  padding: 10px 12px; margin: 0; font-size: 14px;
}
button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px;
  padding: 6px 12px; color: var(--text); font: inherit; font-size: 13px; cursor: pointer;
}
button:not(:disabled):not(.primary):hover { background: var(--action-soft); border-color: var(--chip-line); color: var(--action); }
button:disabled { opacity: .5; cursor: default; }
.primary { background: var(--action) !important; border-color: var(--action) !important; color: var(--on-action) !important; }
.primary-link {
  background: var(--action); border: 1px solid var(--action); color: var(--on-action) !important;
  border-radius: 9px; padding: 8px 14px; font-weight: 600; text-decoration: none !important;
}
.primary-link:hover { background: var(--action-hover); }
.state-panel, .panel {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px;
  min-width: 0; box-shadow: 0 1px 2px var(--shadow);
}
.state-panel { display: grid; gap: 10px; }
.state-panel h2 { margin: 0; font-size: 19px; }
.state-panel p { margin: 0; color: var(--text-muted); font-size: 14px; }
.actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.empty-guide { border-color: var(--warning-line); background: var(--warning-bg); }
.dash-grid { display: grid; grid-template-columns: minmax(0, 1fr) 292px; gap: 16px; align-items: start; min-width: 0; }
.dash-main { display: grid; gap: 16px; min-width: 0; }
.stat-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.stat-card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 15px 16px; display: grid; gap: 4px; min-width: 0; box-shadow: 0 1px 2px var(--shadow);
}
.stat-card span { font-size: 12px; font-weight: 500; color: var(--text-muted); }
.stat-card strong { font-size: 25px; color: var(--text); overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.stat-card:nth-child(1) strong { color: var(--action); }
.stat-card:nth-child(3) strong { color: var(--teal); }
.columns { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; min-width: 0; }
.panel { display: grid; gap: 10px; align-content: start; }
.panel-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.panel-head h2, .status-card h2 { margin: 0; font-size: 17px; }
.panel-head a { margin-left: auto; }
.count, .meta { font-size: 12px; color: var(--text-muted); }
.doc-list, .wrong-list, .failed-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.doc-item, .wrong-item {
  border: 1px solid var(--line); border-radius: 10px; padding: 11px 12px;
  background: var(--surface-muted); display: flex; justify-content: space-between; gap: 10px;
  align-items: flex-start; min-width: 0;
}
.doc-main { display: grid; gap: 4px; min-width: 0; }
.doc-title { font-weight: 600; overflow-wrap: anywhere; line-height: 1.55; }
.status {
  justify-self: start; font-size: 12px; color: var(--text-muted); background: var(--surface);
  border: 1px solid var(--line); border-radius: 999px; padding: 1px 8px;
}
.status.failed { color: var(--danger); border-color: var(--danger-line); background: var(--danger-bg); }
.status.indexed { color: var(--success); border-color: transparent; background: var(--success-bg); }
.doc-error { margin: 0; color: var(--danger); font-size: 12px; overflow-wrap: anywhere; }
.retry-link { color: var(--action); font-size: 13px; white-space: nowrap; }
.wrong-item { align-items: flex-start; }
.wrong-item > a { flex: 1; min-width: 0; line-height: 1.55; }
.wrong-item .meta { white-space: nowrap; flex: none; }
.side-status { display: grid; gap: 16px; min-width: 0; }
.status-card { display: grid; gap: 8px; }
.model-title, .queue { margin: 0; font-size: 13px; color: var(--text-muted); overflow-wrap: anywhere; }
dl { display: grid; gap: 6px; margin: 0; }
dl div { display: flex; justify-content: space-between; gap: 8px; font-size: 13px; }
dt { color: var(--text-muted); }
dd { margin: 0; color: var(--text); }
.failed-list li { display: grid; gap: 2px; font-size: 13px; overflow-wrap: anywhere; }
.feature-row { display: flex; justify-content: space-between; gap: 8px; margin: 0; font-size: 13px; align-items: center; }
.feature-state { color: var(--text-muted); }
.feature-state.success {
  color: var(--success); background: var(--success-bg); border-radius: 999px; padding: 2px 9px;
  font-size: 12px;
}
.feature-state.failed {
  color: var(--danger); background: var(--danger-bg); border: 1px solid var(--danger-line);
  border-radius: 999px; padding: 2px 9px; font-size: 12px;
}
.feature-state.running { color: var(--warning); background: var(--warning-bg); border-radius: 999px; padding: 2px 9px; font-size: 12px; }
.backup-failure {
  display: grid; gap: 6px; border: 1px solid var(--danger-line); background: var(--danger-bg);
  border-radius: 8px; padding: 8px 10px;
}
.backup-error { margin: 0; color: var(--danger); font-size: 12px; overflow-wrap: anywhere; }
.failure-link { color: var(--danger); font-weight: 600; font-size: 13px; }
.backup-ok { align-items: center; }
.backup-ok .meta { overflow-wrap: anywhere; }
@media (max-width: 1100px) {
  .dash-grid { grid-template-columns: minmax(0, 1fr); }
  .side-status { grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }
}
@media (max-width: 768px) {
  .columns { grid-template-columns: minmax(0, 1fr); }
  .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .state-panel, .panel { padding: 14px; }
  .doc-item { flex-direction: column; }
  .dash-head { align-items: flex-start; }
}
</style>
