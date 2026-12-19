<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ArchiveRestore, Download, HardDriveDownload, ShieldCheck } from 'lucide-vue-next'
import BackupImportDialog from '../components/BackupImportDialog.vue'
import ScheduledBackupsPanel from '../components/ScheduledBackupsPanel.vue'
import { requestLibraries, type Library } from '../api/libraries'
import { reindexLibrary } from '../api/documents'
import {
  commitImport, downloadExportUrl, listExportJobs, preflightImport, readExportJob, startExport,
  type BackupPreview, type ExportJob, type RestoreJob,
} from '../api/backup'
import { useAuth } from '../stores/auth'

const auth = useAuth()
const route = useRoute()
const libraries = ref<Library[]>([])
const scope = ref<'full' | 'kb'>('full')
const selectedKb = ref('')
const jobs = ref<ExportJob[]>([])
const loading = ref(true)
const exporting = ref(false)
const busy = ref(false)
const error = ref('')
const importError = ref('')
const dialogOpen = ref(false)
const preview = ref<BackupPreview | null>(null)
const result = ref<RestoreJob | null>(null)
const notice = ref('')
const rebuilding = ref('')
const timers = new Set<number>()
const statusLabels: Record<string, string> = {
  queued: '排队中', running: '导出中', done: '已完成', failed: '失败',
  preflight: '预检完成', staged: '已暂存', switched: '已切换', verified: '已验证',
  aborted: '已中止',
}

function statusLabel(value: string) {
  return statusLabels[value] || value
}

function schedulePoll(jobId: string) {
  const timer = window.setTimeout(async () => {
    timers.delete(timer)
    try {
      const updated = await readExportJob(jobId)
      const index = jobs.value.findIndex(item => item.id === jobId)
      if (index >= 0) jobs.value.splice(index, 1, updated)
      if (updated.status === 'queued' || updated.status === 'running') schedulePoll(jobId)
    } catch (failure) {
      const index = jobs.value.findIndex(item => item.id === jobId)
      if (index >= 0) {
        jobs.value.splice(index, 1, {
          ...jobs.value[index], status: 'failed', error: (failure as Error).message,
        })
      }
    }
  }, 300)
  timers.add(timer)
}

async function load() {
  if (!auth.ready) {
    try { await auth.load() } catch { /* 读取身份失败时由页面提示 */ }
  }
  if (!auth.isAdmin) {
    loading.value = false
    return
  }
  error.value = ''
  try {
    const [rows, jobRows] = await Promise.all([requestLibraries(), listExportJobs()])
    libraries.value = rows
    jobs.value = jobRows
    const requested = typeof route.query.kb === 'string' ? route.query.kb : ''
    if (requested && rows.some(item => item.id === requested)) {
      selectedKb.value = requested
      scope.value = 'kb'
    }
    for (const job of jobRows) {
      if (job.status === 'queued' || job.status === 'running') schedulePoll(job.id)
    }
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    loading.value = false
  }
}

async function createExport() {
  if (exporting.value) return
  error.value = ''
  if (scope.value === 'kb' && !selectedKb.value) {
    error.value = '请选择要导出的知识库'
    return
  }
  exporting.value = true
  try {
    const job = await startExport(scope.value, scope.value === 'kb' ? selectedKb.value : undefined)
    jobs.value.unshift(job)
    schedulePoll(job.id)
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    exporting.value = false
  }
}

async function chooseFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  busy.value = true
  importError.value = ''
  notice.value = ''
  preview.value = null
  result.value = null
  dialogOpen.value = false
  try {
    preview.value = await preflightImport(file)
    dialogOpen.value = true
  } catch (failure) {
    importError.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function confirmImport(payload: { mode: 'new' | 'overwrite' | 'skip'; confirm: boolean }) {
  if (!preview.value || busy.value) return
  busy.value = true
  importError.value = ''
  notice.value = ''
  try {
    result.value = await commitImport(preview.value.token, payload.mode, payload.confirm)
    dialogOpen.value = true
    try { libraries.value = await requestLibraries() } catch { /* 保留当前库列表 */ }
  } catch (failure) {
    importError.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function rebuildKb(kbId: string) {
  if (rebuilding.value) return
  rebuilding.value = kbId
  importError.value = ''
  notice.value = ''
  try {
    await reindexLibrary(kbId)
    notice.value = '已开始重建索引'
  } catch (failure) {
    importError.value = (failure as Error).message
  } finally {
    rebuilding.value = ''
  }
}

function closeDialog() {
  dialogOpen.value = false
  preview.value = null
  result.value = null
  importError.value = ''
  notice.value = ''
}

async function handleRestored() {
  try { libraries.value = await requestLibraries() } catch { /* 保留当前库列表 */ }
}

onMounted(load)
onUnmounted(() => {
  for (const timer of timers) window.clearTimeout(timer)
  timers.clear()
})
</script>

<template>
  <div class="page data-settings">
    <div class="page-heading">
      <div>
        <h1>数据管理</h1>
        <p>导出全量或单库备份，或在新环境导入并核对恢复结果。</p>
      </div>
      <RouterLink class="back-link" to="/settings">返回系统设置</RouterLink>
    </div>
    <p v-if="loading" role="status">正在读取数据管理配置…</p>
    <p v-else-if="auth.ready && !auth.isAdmin" role="alert">没有操作权限。仅管理员可以导入或导出数据。</p>
    <template v-else-if="auth.ready">
      <p v-if="error" role="alert">{{ error }}</p>
      <ScheduledBackupsPanel @restored="handleRestored" />
      <section class="panel" aria-labelledby="export-heading">
        <div class="panel-title">
          <span class="icon"><HardDriveDownload /></span>
          <div>
            <h2 id="export-heading">导出备份</h2>
            <p class="hint">
              备份包不包含密码哈希、邀请或重置令牌、登录会话、应用密钥、模型与微信凭证、日志、备份和原始数据库。
              恢复后需重新配置凭证。
            </p>
          </div>
        </div>
        <form class="export-form" @submit.prevent="createExport">
          <fieldset>
            <legend>导出范围</legend>
            <label class="choice"><input v-model="scope" type="radio" value="full" />全量数据</label>
            <label class="choice"><input v-model="scope" type="radio" value="kb" />单个知识库</label>
          </fieldset>
          <label v-if="scope === 'kb'" class="kb-pick">选择知识库
            <select v-model="selectedKb" aria-label="选择知识库">
              <option value="">请选择</option>
              <option v-for="item in libraries" :key="item.id" :value="item.id">{{ item.name }}</option>
            </select>
          </label>
          <button class="primary" type="button" :disabled="exporting || (scope === 'kb' && !selectedKb)"
            @click="createExport">{{ exporting ? '正在创建…' : '开始导出' }}</button>
        </form>
        <ul v-if="jobs.length" class="jobs" aria-label="导出任务">
          <li v-for="job in jobs" :key="job.id">
            <div class="job-head">
              <strong>{{ job.scope === 'full' ? '全量导出' : '单库导出' }}</strong>
              <span class="state" :class="job.status">{{ statusLabel(job.status) }} · {{ job.progress }}%</span>
            </div>
            <p v-if="job.error" role="alert">{{ job.error }}</p>
            <p v-else-if="job.status === 'done' && job.filename" class="download">
              <a :href="downloadExportUrl(job.id)" download><Download />下载 {{ job.filename }}</a>
            </p>
          </li>
        </ul>
        <p v-else class="hint">还没有导出任务。</p>
      </section>

      <section class="panel" aria-labelledby="import-heading">
        <div class="panel-title">
          <span class="icon teal"><ArchiveRestore /></span>
          <div>
            <h2 id="import-heading">导入与恢复</h2>
            <p class="hint">
              上传本应用导出的 ZIP 备份包进行安全预检。覆盖同名库前会生成恢复前副本；
              损坏或不兼容的包不会改动现有数据。
            </p>
          </div>
        </div>
        <label class="file-pick">选择备份包
          <input type="file" accept=".zip,application/zip" aria-label="选择备份包"
            :disabled="busy" @change="chooseFile" />
        </label>
        <p v-if="busy" role="status">正在处理备份包…</p>
        <p v-if="importError && !dialogOpen" role="alert">{{ importError }}</p>
        <p class="hint"><ShieldCheck />管理员核对成员归属后，未核对账号才可登录。</p>
      </section>

      <BackupImportDialog
        :open="dialogOpen"
        :preview="preview"
        :result="result"
        :busy="busy || Boolean(rebuilding)"
        :error="importError"
        :notice="notice"
        @confirm="confirmImport"
        @close="closeDialog"
        @rebuild="rebuildKb"
      />
    </template>
  </div>
</template>

<style>
.data-settings { max-width: 1040px; }
.data-settings .page-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 20px; }
.data-settings .page-heading h1 { margin-bottom: 6px; }
.data-settings .page-heading p { font-size: 14px; color: var(--subtle); line-height: 1.7; }
.data-settings .back-link { color: var(--action); font-size: 14px; font-weight: 600; white-space: nowrap; padding-top: 4px; }
.data-settings .panel {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 22px 26px; margin-bottom: 18px; box-shadow: 0 2px 4px var(--shadow);
}
.data-settings .panel-title { display: flex; align-items: flex-start; gap: 13px; margin-bottom: 16px; }
.data-settings .icon {
  display: grid; place-items: center; flex: none; width: 43px; height: 43px;
  background: var(--action-soft); color: var(--action); border-radius: 11px;
}
.data-settings .icon.teal { background: var(--teal-bg); color: var(--teal); }
.data-settings .icon svg { width: 22px; height: 22px; }
.data-settings h2 { font-size: 18px; line-height: 1.5; }
.data-settings .hint { font-size: 13px; color: var(--subtle); line-height: 1.7; margin-top: 4px; }
.data-settings .hint svg { width: 15px; height: 15px; vertical-align: -2px; margin-right: 5px; }
.data-settings .export-form {
  display: flex; flex-wrap: wrap; align-items: flex-end; gap: 16px 22px;
  background: var(--surface-muted); border-radius: 10px; padding: 16px;
}
.data-settings fieldset { border: 0; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 14px; }
.data-settings fieldset legend { font-size: 13px; color: var(--subtle); margin-bottom: 7px; width: 100%; }
.data-settings .choice { display: flex; align-items: center; gap: 7px; font-size: 14px; cursor: pointer; }
.data-settings input[type=radio] { width: 16px; height: 16px; accent-color: var(--action); }
.data-settings .kb-pick { display: grid; gap: 6px; font-size: 14px; font-weight: 500; min-width: 200px; }
.data-settings select {
  height: 38px; padding: 0 10px; border: 1px solid var(--line-strong); border-radius: 8px;
  background: var(--surface); color: var(--text); font: inherit;
}
.data-settings .primary {
  height: 38px; padding: 0 16px; border-radius: 8px; border: 1px solid var(--action);
  background: var(--action); color: var(--on-action); font-weight: 500;
}
.data-settings .primary:not(:disabled):hover { background: var(--action-hover); }
.data-settings .primary:disabled, .data-settings .file-pick input:disabled { opacity: .55; cursor: not-allowed; }
.data-settings .jobs { list-style: none; margin: 16px 0 0; padding: 0; display: grid; gap: 10px; }
.data-settings .jobs li { border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; background: var(--surface); }
.data-settings .job-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.data-settings .state {
  font-size: 12px; padding: 4px 10px; border-radius: 15px; background: var(--surface-muted); color: var(--subtle);
}
.data-settings .state.done { background: var(--success-bg); color: var(--success); }
.data-settings .state.failed { background: var(--danger-bg); color: var(--danger); }
.data-settings .state.running, .data-settings .state.queued { background: var(--warning-bg); color: var(--warning); }
.data-settings .download a { display: inline-flex; align-items: center; gap: 6px; color: var(--action); font-weight: 600; font-size: 14px; margin-top: 8px; }
.data-settings .download svg { width: 16px; height: 16px; }
.data-settings [role=alert] { color: var(--danger); background: var(--danger-bg); padding: 10px 12px; border-radius: 8px; margin-top: 10px; font-size: 14px; }
.data-settings [role=status] { color: var(--subtle); font-size: 14px; }
.data-settings .file-pick {
  display: inline-grid; gap: 6px; font-size: 14px; font-weight: 500; margin: 6px 0 10px;
}
.data-settings .file-pick input {
  display: block; width: 100%; max-width: 420px; color: var(--text); font: inherit;
  border: 1px solid var(--line-strong); border-radius: 8px; padding: 8px; background: var(--surface);
}
@media (max-width: 730px) {
  .data-settings .panel { padding: 16px; }
  .data-settings .page-heading { flex-direction: column; gap: 4px; }
  .data-settings .export-form { flex-direction: column; align-items: stretch; }
  .data-settings .kb-pick { min-width: 0; }
  .data-settings .primary { width: 100%; }
  .data-settings .panel-title { gap: 9px; }
  .data-settings .icon { width: 34px; height: 34px; }
}
</style>
