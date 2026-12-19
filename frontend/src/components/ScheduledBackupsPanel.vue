<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { AlertTriangle, ArchiveRestore, CheckCircle2, Download, HardDriveDownload } from 'lucide-vue-next'
import {
  deleteBackup,
  downloadBackupUrl,
  listBackups,
  readBackupJob,
  readBackupSchedule,
  restoreBackup,
  saveBackupSchedule,
  startManualBackup,
  type BackupJobView,
  type BackupSchedule,
  type RestoreJob,
} from '../api/backup'

const emit = defineEmits<{ restored: [RestoreJob] }>()

const schedule = ref<BackupSchedule | null>(null)
const backups = ref<BackupJobView[]>([])
const loading = ref(true)
const loadError = ref('')
const actionError = ref('')
const notice = ref('')
const saving = ref(false)
const backupBusy = ref(false)
const busyId = ref('')
const timers = new Set<number>()
const form = reactive({
  enabled: true,
  time: '03:00',
  timezone: '',
  path: 'backups',
  retention: 7,
})

const restoreDialog = ref<HTMLDialogElement>()
const restoreInput = ref<HTMLInputElement>()
const restoreOpen = ref(false)
const restoreTarget = ref<BackupJobView | null>(null)
const restoreConfirm = ref('')
const restoreBusy = ref(false)
const restoreError = ref('')
const restoreResult = ref<RestoreJob | null>(null)

const statusLabels: Record<string, string> = {
  queued: '排队中',
  running: '备份中',
  done: '成功',
  failed: '失败',
  preflight: '预检完成',
  staged: '已暂存',
  switched: '已切换',
  verified: '已验证',
  aborted: '已中止',
}
const kindLabels: Record<string, string> = {
  scheduled: '自动',
  manual: '手动',
  'pre-restore': '恢复前',
}
const lastBackupText = computed(() => {
  const last = schedule.value?.last_backup
  if (!last) return '尚未备份'
  return `${formatTime(last.created_at)} ${statusLabels[last.status] || last.status}`
})
const canConfirmRestore = computed(
  () => restoreConfirm.value === 'RESTORE' && !restoreBusy.value && !restoreResult.value,
)

function statusLabel(value: string) {
  return statusLabels[value] || value
}

function kindLabel(value: string) {
  return kindLabels[value] || value
}

function formatBytes(bytes: number | null | undefined) {
  if (bytes === null || bytes === undefined) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  return `${(bytes / 1024 / 1024 / 1024).toFixed(1)} GB`
}

function formatDuration(ms: number | null | undefined) {
  if (ms === null || ms === undefined) return '—'
  if (ms < 1000) return `${ms} 毫秒`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} 秒`
  return `${(ms / 60_000).toFixed(1)} 分钟`
}

function formatTime(value: string | null | undefined) {
  if (!value) return '—'
  const moment = new Date(value)
  if (Number.isNaN(moment.getTime())) return value
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${pad(moment.getMonth() + 1)}-${pad(moment.getDate())} ${pad(moment.getHours())}:${pad(moment.getMinutes())}`
}

function hydrateForm(value: BackupSchedule) {
  form.enabled = value.enabled
  form.time = value.time
  form.timezone = value.timezone
  form.path = value.path
  form.retention = value.retention
}

function schedulePoll(jobId: string) {
  const timer = window.setTimeout(async () => {
    timers.delete(timer)
    try {
      const updated = await readBackupJob(jobId)
      const index = backups.value.findIndex(item => item.id === jobId)
      if (index >= 0) backups.value.splice(index, 1, updated)
      if (updated.status === 'queued' || updated.status === 'running') {
        schedulePoll(jobId)
      } else {
        try { schedule.value = await readBackupSchedule() } catch { /* 保留当前统计 */ }
      }
    } catch (failure) {
      const index = backups.value.findIndex(item => item.id === jobId)
      if (index >= 0) {
        backups.value.splice(index, 1, {
          ...backups.value[index],
          status: 'failed',
          error: (failure as Error).message,
        })
      }
    }
  }, 300)
  timers.add(timer)
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [config, rows] = await Promise.all([readBackupSchedule(), listBackups()])
    schedule.value = config
    backups.value = rows
    hydrateForm(config)
    for (const item of rows) {
      if (item.status === 'queued' || item.status === 'running') schedulePoll(item.id)
    }
  } catch (failure) {
    loadError.value = (failure as Error).message
  } finally {
    loading.value = false
  }
}

async function saveSchedule() {
  if (saving.value) return
  notice.value = ''
  actionError.value = ''
  if (!/^\d{2}:\d{2}$/.test(form.time)) {
    actionError.value = '备份时间格式应为 HH:MM'
    return
  }
  const retention = Number(form.retention)
  if (!Number.isInteger(retention) || retention < 1 || retention > 30) {
    actionError.value = '保留份数需为 1–30 的整数'
    return
  }
  if (!form.path.trim()) {
    actionError.value = '请填写有效的备份目录'
    return
  }
  saving.value = true
  try {
    const updated = await saveBackupSchedule({
      enabled: form.enabled,
      time: form.time,
      timezone: form.timezone.trim(),
      path: form.path.trim(),
      retention,
    })
    schedule.value = updated
    hydrateForm(updated)
    notice.value = '已保存备份计划'
  } catch (failure) {
    actionError.value = (failure as Error).message
  } finally {
    saving.value = false
  }
}

async function manualBackup() {
  if (backupBusy.value) return
  backupBusy.value = true
  notice.value = ''
  actionError.value = ''
  try {
    const job = await startManualBackup()
    backups.value.unshift(job)
    schedulePoll(job.id)
  } catch (failure) {
    actionError.value = (failure as Error).message
  } finally {
    backupBusy.value = false
  }
}

async function removeBackup(job: BackupJobView) {
  if (busyId.value) return
  busyId.value = job.id
  notice.value = ''
  actionError.value = ''
  try {
    await deleteBackup(job.id)
    backups.value = backups.value.filter(item => item.id !== job.id)
    notice.value = '已删除备份'
    try { schedule.value = await readBackupSchedule() } catch { /* 保留当前统计 */ }
  } catch (failure) {
    actionError.value = (failure as Error).message
  } finally {
    busyId.value = ''
  }
}

function openRestore(job: BackupJobView) {
  restoreTarget.value = job
  restoreConfirm.value = ''
  restoreError.value = ''
  restoreResult.value = null
  restoreOpen.value = true
}

function closeRestore() {
  if (restoreBusy.value) return
  restoreOpen.value = false
  restoreTarget.value = null
  restoreConfirm.value = ''
  restoreError.value = ''
  restoreResult.value = null
}

async function submitRestore() {
  if (!restoreTarget.value || !canConfirmRestore.value) return
  restoreBusy.value = true
  restoreError.value = ''
  try {
    const result = await restoreBackup(restoreTarget.value.id, restoreConfirm.value)
    restoreResult.value = result
    emit('restored', result)
    try {
      const [rows, config] = await Promise.all([listBackups(), readBackupSchedule()])
      backups.value = rows
      schedule.value = config
    } catch { /* 保留当前列表，可刷新重试 */ }
  } catch (failure) {
    restoreError.value = (failure as Error).message
  } finally {
    restoreBusy.value = false
  }
}

watch([restoreOpen, restoreTarget, restoreResult], async () => {
  await nextTick()
  const dialog = restoreDialog.value
  if (!dialog) return
  if (restoreOpen.value && !dialog.open) {
    if (typeof dialog.showModal === 'function') dialog.showModal()
    else dialog.setAttribute('open', '')
    if (!restoreResult.value) restoreInput.value?.focus()
  } else if (!restoreOpen.value && dialog.open) {
    dialog.close()
  }
}, { immediate: true })

onMounted(load)
onUnmounted(() => {
  for (const timer of timers) window.clearTimeout(timer)
  timers.clear()
})
</script>

<template>
  <section id="backup-history" class="panel scheduled-backups" aria-labelledby="backup-heading">
    <div class="panel-title">
      <span class="icon"><HardDriveDownload /></span>
      <div>
        <h2 id="backup-heading">自动备份</h2>
        <p class="hint">
          按计划时区每日定时生成全量备份并保留最近 N 份；备份前检查剩余空间与单份上限，失败会保留旧副本并在工作台提示。
        </p>
      </div>
    </div>

    <p v-if="loading" role="status">正在读取备份计划…</p>
    <template v-else>
      <p v-if="loadError" role="alert">{{ loadError }}</p>
      <template v-else-if="schedule">
        <p class="summary-line">
          <span>最近一次：{{ lastBackupText }}</span>
          <span>磁盘剩余 {{ formatBytes(schedule.disk.free_bytes) }}</span>
          <span>备份占用 {{ formatBytes(schedule.disk.backup_bytes) }}</span>
        </p>
        <form class="schedule-form" @submit.prevent="saveSchedule">
          <label class="check">
            <input v-model="form.enabled" type="checkbox" aria-label="启用自动备份" />启用自动备份
          </label>
          <label class="field time-field">备份时间
            <input v-model="form.time" type="time" aria-label="备份时间" />
          </label>
          <label class="field tz-field">计划时区
            <input v-model="form.timezone" type="text" aria-label="计划时区"
              placeholder="留空跟随系统设置" autocomplete="off" />
          </label>
          <label class="field path-field">备份目录
            <input v-model="form.path" type="text" aria-label="备份目录" autocomplete="off" />
          </label>
          <label class="field retention-field">保留份数
            <input v-model.number="form.retention" type="number" min="1" max="30" step="1"
              aria-label="保留份数" />
          </label>
          <button class="primary" type="submit" :disabled="saving">
            {{ saving ? '正在保存…' : '保存计划' }}
          </button>
        </form>
        <p class="hint path-hint">
          当前生效：{{ schedule.effective_timezone }} · 目录 {{ schedule.directory }}/ · 单份上限
          {{ formatBytes(schedule.max_size_bytes) }}
        </p>
        <p v-if="notice" role="status" class="notice">{{ notice }}</p>
        <p v-if="actionError" role="alert">{{ actionError }}</p>

        <div class="list-head">
          <div>
            <h3>备份记录</h3>
            <p class="hint">仅自动备份随保留策略轮转；手动备份与恢复前副本始终保留。</p>
          </div>
          <button class="primary" type="button" :disabled="backupBusy" @click="manualBackup">
            {{ backupBusy ? '正在创建…' : '立即备份' }}
          </button>
        </div>
        <ul v-if="backups.length" class="backup-list" aria-label="备份记录">
          <li v-for="item in backups" :key="item.id" class="backup-row">
            <div class="row-main">
              <div class="row-title">
                <strong>{{ item.filename || `${kindLabel(item.kind)}备份` }}</strong>
                <span class="state" :class="item.status">{{ statusLabel(item.status) }}</span>
              </div>
              <p class="meta">
                <span>{{ kindLabel(item.kind) }}</span>
                <span>{{ formatTime(item.created_at) }}</span>
                <span>{{ formatBytes(item.size_bytes) }}</span>
                <span>{{ formatDuration(item.duration_ms) }}</span>
              </p>
              <p v-if="item.error" class="backup-error" role="alert">{{ item.error }}</p>
            </div>
            <div v-if="item.status === 'done' && item.filename" class="row-actions">
              <a :href="downloadBackupUrl(item.id)" download><Download />下载</a>
              <button type="button" :disabled="Boolean(busyId)" @click="openRestore(item)">恢复</button>
              <button type="button" :disabled="Boolean(busyId)" @click="removeBackup(item)">删除</button>
            </div>
          </li>
        </ul>
        <p v-else class="hint">还没有备份记录，可点击「立即备份」或等待下次计划时间。</p>
      </template>
    </template>

    <dialog ref="restoreDialog" class="restore-dialog" aria-label="确认恢复备份"
      @cancel.prevent="closeRestore">
      <template v-if="restoreTarget && !restoreResult">
        <header class="dialog-head">
          <span class="icon"><ArchiveRestore /></span>
          <div>
            <h2>恢复备份</h2>
            <p>{{ restoreTarget.filename }}</p>
          </div>
        </header>
        <p class="warning">
          <AlertTriangle />恢复前会强制生成一份新的恢复前安全副本（pre-restore 备份），默认覆盖同名知识库。
          恢复完成后需重新配置模型、联网和微信凭证。
        </p>
        <label class="confirm-field">输入 RESTORE 确认恢复
          <input ref="restoreInput" v-model="restoreConfirm" type="text"
            aria-label="输入 RESTORE 确认恢复" autocomplete="off" :disabled="restoreBusy" />
        </label>
        <p v-if="restoreError" role="alert">{{ restoreError }}</p>
        <footer>
          <button type="button" :disabled="restoreBusy" @click="closeRestore">取消</button>
          <button class="primary danger" type="button" :disabled="!canConfirmRestore"
            @click="submitRestore">{{ restoreBusy ? '正在恢复…' : '确认恢复' }}</button>
        </footer>
      </template>
      <template v-else-if="restoreResult">
        <header class="dialog-head">
          <span class="icon success"><CheckCircle2 /></span>
          <div>
            <h2>恢复完成</h2>
            <p role="status">状态：{{ statusLabel(restoreResult.status) }}</p>
          </div>
        </header>
        <section v-if="restoreResult.report" aria-label="恢复报告">
          <p v-if="restoreResult.report.pre_import_backup" class="pre-copy">
            恢复前副本：<strong>{{ restoreResult.report.pre_import_backup }}</strong>
          </p>
          <p class="warning">
            <AlertTriangle />凭证需重新配置：{{ restoreResult.report.credentials_note
              || '模型、联网和微信凭证不会随备份迁移，请在系统设置中重新配置。' }}
            <RouterLink to="/settings">前往系统设置</RouterLink>
          </p>
          <ul v-if="restoreResult.report.imported_libraries.length" class="restore-list">
            <li v-for="lib in restoreResult.report.imported_libraries" :key="lib.source_kb_id">
              {{ lib.name }} · {{ lib.index_state === 'reusable' ? '索引可复用' : '索引待重建' }}
            </li>
          </ul>
        </section>
        <p v-else class="hint">恢复任务已完成，请核对知识库与凭证配置。</p>
        <footer>
          <button class="primary" type="button" @click="closeRestore">关闭</button>
        </footer>
      </template>
    </dialog>
  </section>
</template>

<style scoped>
.scheduled-backups { display: grid; gap: 12px; }
.scheduled-backups .panel-title { display: flex; align-items: flex-start; gap: 13px; }
.scheduled-backups .icon {
  display: grid; place-items: center; flex: none; width: 43px; height: 43px;
  background: var(--action-soft); color: var(--action); border-radius: 11px;
}
.scheduled-backups .icon.success { background: var(--success-bg); color: var(--success); }
.scheduled-backups .icon svg { width: 22px; height: 22px; }
.scheduled-backups h2 { font-size: 18px; line-height: 1.5; margin: 0; }
.scheduled-backups h3 { font-size: 15px; margin: 0; }
.scheduled-backups .hint { font-size: 13px; color: var(--text-muted); line-height: 1.7; margin: 0; }
.scheduled-backups .summary-line {
  display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 0;
  background: var(--surface-muted); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px 14px; font-size: 13px; color: var(--text);
}
.scheduled-backups .schedule-form {
  display: flex; flex-wrap: wrap; align-items: flex-end; gap: 14px 18px;
  background: var(--surface-muted); border-radius: 10px; padding: 16px;
}
.scheduled-backups .field { display: grid; gap: 6px; font-size: 13px; font-weight: 500; min-width: 0; }
.scheduled-backups .field input {
  height: 38px; padding: 0 10px; border: 1px solid var(--line-strong); border-radius: 8px;
  background: var(--surface); color: var(--text); font: inherit; min-width: 0; box-sizing: border-box;
}
.scheduled-backups .time-field { width: 130px; }
.scheduled-backups .tz-field { width: 190px; }
.scheduled-backups .path-field { flex: 1 1 210px; max-width: 320px; }
.scheduled-backups .retention-field { width: 105px; }
.scheduled-backups .check { display: flex; align-items: center; gap: 7px; font-size: 14px; padding-bottom: 9px; }
.scheduled-backups .check input { width: 16px; height: 16px; accent-color: var(--action); }
.scheduled-backups .primary {
  height: 38px; padding: 0 16px; border-radius: 8px; border: 1px solid var(--action);
  background: var(--action); color: var(--on-action); font-weight: 500; cursor: pointer;
}
.scheduled-backups .primary:not(:disabled):hover { background: var(--action-hover); }
.scheduled-backups .primary.danger { background: var(--danger); border-color: var(--danger); color: var(--on-action); }
.scheduled-backups .primary:disabled, .scheduled-backups button:disabled { opacity: .55; cursor: not-allowed; }
.scheduled-backups button:not(.primary) {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 7px;
  padding: 5px 11px; color: var(--text); font: inherit; font-size: 13px; cursor: pointer;
}
.scheduled-backups .path-hint { overflow-wrap: anywhere; }
.scheduled-backups .notice {
  background: var(--success-bg); color: var(--success); border-radius: 8px;
  padding: 9px 12px; font-size: 14px; margin: 0;
}
.scheduled-backups [role=alert] {
  color: var(--danger); background: var(--danger-bg); border: 1px solid var(--danger-line);
  padding: 9px 12px; border-radius: 8px; margin: 0; font-size: 13px; overflow-wrap: anywhere;
}
.scheduled-backups .list-head {
  display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
  margin-top: 4px;
}
.scheduled-backups .backup-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.scheduled-backups .backup-row {
  border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; background: var(--surface);
  display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap;
  min-width: 0;
}
.scheduled-backups .row-main { display: grid; gap: 6px; min-width: 0; flex: 1 1 260px; }
.scheduled-backups .row-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
.scheduled-backups .row-title strong { overflow-wrap: anywhere; }
.scheduled-backups .state {
  font-size: 12px; padding: 3px 9px; border-radius: 15px;
  background: var(--surface-muted); color: var(--text-muted);
}
.scheduled-backups .state.done { background: var(--success-bg); color: var(--success); }
.scheduled-backups .state.failed { background: var(--danger-bg); color: var(--danger); }
.scheduled-backups .state.running, .scheduled-backups .state.queued {
  background: var(--warning-bg); color: var(--warning);
}
.scheduled-backups .meta {
  display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 0; font-size: 12px; color: var(--text-muted);
}
.scheduled-backups .backup-error { margin: 0; }
.scheduled-backups .row-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.scheduled-backups .row-actions a {
  display: inline-flex; align-items: center; gap: 5px; color: var(--action);
  font-weight: 600; font-size: 13px;
}
.scheduled-backups .row-actions svg { width: 15px; height: 15px; }
.restore-dialog {
  width: min(560px, calc(100vw - 28px)); max-width: calc(100vw - 28px); border: 1px solid var(--line);
  border-radius: 14px; background: var(--surface); color: var(--text); padding: 22px;
  box-shadow: 0 12px 32px var(--shadow); box-sizing: border-box;
}
.restore-dialog::backdrop { background: var(--overlay); }
.restore-dialog .dialog-head { display: flex; align-items: flex-start; gap: 12px; margin-bottom: 14px; }
.restore-dialog .dialog-head h2 { margin: 0; font-size: 18px; }
.restore-dialog .dialog-head p { margin: 4px 0 0; font-size: 13px; color: var(--text-muted); overflow-wrap: anywhere; }
.restore-dialog .warning {
  display: flex; align-items: flex-start; gap: 8px; flex-wrap: wrap;
  background: var(--warning-bg); border: 1px solid var(--warning-line); color: var(--warning);
  border-radius: 9px; padding: 10px 12px; font-size: 13px; line-height: 1.6; margin: 0 0 12px;
}
.restore-dialog .warning svg { width: 16px; height: 16px; flex: none; margin-top: 2px; }
.restore-dialog .warning a { color: var(--action); font-weight: 600; }
.restore-dialog .confirm-field { display: grid; gap: 6px; font-size: 14px; font-weight: 500; margin-bottom: 12px; }
.restore-dialog .confirm-field input {
  height: 38px; padding: 0 10px; border: 1px solid var(--line-strong); border-radius: 8px;
  background: var(--surface); color: var(--text); font: inherit; box-sizing: border-box; width: 100%;
}
.restore-dialog .confirm-field input:focus-visible { outline: 2px solid var(--focus); outline-offset: 1px; }
.restore-dialog [role=alert] {
  color: var(--danger); background: var(--danger-bg); border: 1px solid var(--danger-line);
  padding: 9px 12px; border-radius: 8px; margin: 0 0 10px; font-size: 13px; overflow-wrap: anywhere;
}
.restore-dialog .pre-copy { font-size: 14px; overflow-wrap: anywhere; margin: 0 0 10px; }
.restore-dialog .restore-list { margin: 0 0 12px; padding-left: 18px; font-size: 13px; }
.restore-dialog footer { display: flex; justify-content: flex-end; gap: 10px; flex-wrap: wrap; margin-top: 8px; }
.restore-dialog button {
  height: 36px; padding: 0 14px; border-radius: 8px; border: 1px solid var(--line-strong);
  background: var(--surface); color: var(--text); font: inherit; cursor: pointer;
}
.restore-dialog button.primary { background: var(--action); border-color: var(--action); color: var(--on-action); }
.restore-dialog button.primary.danger { background: var(--danger); border-color: var(--danger); color: var(--on-action); }
.restore-dialog button:disabled { opacity: .55; cursor: not-allowed; }
@media (max-width: 730px) {
  .scheduled-backups .schedule-form { flex-direction: column; align-items: stretch; }
  .scheduled-backups .time-field,
  .scheduled-backups .tz-field,
  .scheduled-backups .path-field,
  .scheduled-backups .retention-field { width: 100%; max-width: none; }
  .scheduled-backups .check { padding-bottom: 0; }
  .scheduled-backups .schedule-form .primary { width: 100%; }
  .scheduled-backups .backup-row { flex-direction: column; }
  .scheduled-backups .row-actions { width: 100%; }
}
</style>
