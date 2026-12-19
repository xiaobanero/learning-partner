<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { AlertTriangle, CheckCircle2, ShieldAlert } from 'lucide-vue-next'
import type { BackupPreview, RestoreJob } from '../api/backup'

type Mode = 'new' | 'overwrite' | 'skip'

const props = defineProps<{
  open: boolean
  preview: BackupPreview | null
  result: RestoreJob | null
  busy: boolean
  error?: string
  notice?: string
}>()
const emit = defineEmits<{
  confirm: [{ mode: Mode; confirm: boolean }]
  close: []
  rebuild: [string]
}>()

const modal = ref<HTMLDialogElement>()
const mode = ref<Mode>('new')
const confirmed = ref(false)
const statusLabels: Record<string, string> = {
  pending: '待核对', verified: '已核对', quarantined: '已隔离',
  preflight: '预检完成', staged: '已暂存', switched: '已切换', failed: '失败', aborted: '已中止',
}
const actionLabels: Record<string, string> = {
  new: '新建副本', overwrite: '覆盖同名库', skip: '跳过',
}
const scopeLabel = computed(() => props.preview?.manifest.scope === 'kb' ? '单库备份' : '全量备份')
const excludedText = computed(() => {
  const excluded = props.result?.report?.excluded || props.preview?.manifest.excluded || {}
  const names: [string, string][] = [
    ['cross_scope_exams', '试卷'], ['attempts', '作答'], ['wrong_book', '错题'], ['paths', '路径'],
  ]
  const parts = names
    .filter(([key]) => (excluded[key] || 0) > 0)
    .map(([key, label]) => `${label} ${excluded[key]} ${label === '作答' || label === '路径' ? '次' : label === '试卷' ? '份' : '条'}`)
  return parts.join('、')
})
const conflictCount = computed(() => props.preview?.conflicts.length || 0)
const needsConfirm = computed(() => mode.value === 'overwrite' && conflictCount.value > 0)
const confirmDisabled = computed(() => props.busy || (needsConfirm.value && !confirmed.value))
const totalBytes = computed(() => {
  const counts = props.preview?.manifest.counts || {}
  const bytes = counts.bytes || 0
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
})

watch(() => props.preview, () => {
  mode.value = 'new'
  confirmed.value = false
})

watch([() => props.open, () => props.preview, () => props.result], async () => {
  await nextTick()
  const dialog = modal.value
  if (!dialog) return
  if (props.open && !dialog.open) {
    if (typeof dialog.showModal === 'function') dialog.showModal()
    else dialog.setAttribute('open', '')
  } else if (!props.open && dialog.open) {
    dialog.close()
  }
}, { immediate: true })
</script>

<template>
  <dialog ref="modal" class="backup-dialog" aria-label="导入备份" @cancel.prevent="emit('close')">
    <template v-if="preview && !result">
      <header class="dialog-head">
        <span class="icon"><ShieldAlert /></span>
        <div>
          <h2>导入预检</h2>
          <p>{{ preview.filename }} · {{ scopeLabel }} · 导出于 {{ preview.manifest.exported_at }}</p>
        </div>
      </header>
      <section class="summary" aria-label="预检范围">
        <h3>范围与数量</h3>
        <p>应用版本 {{ preview.manifest.app_version }} · 数据架构版本 {{ preview.manifest.schema_version }}</p>
        <ul>
          <li v-for="kb in preview.manifest.kbs" :key="kb.id">
            {{ kb.name }} · 文档 {{ kb.documents ?? 0 }} · 片段 {{ kb.chunks ?? 0 }}
          </li>
          <li v-if="!preview.manifest.kbs.length">备份包不包含知识库</li>
        </ul>
        <p>文件 {{ preview.manifest.files ?? preview.manifest.counts.files ?? 0 }} 个 · {{ totalBytes }}</p>
        <p v-if="excludedText">跨范围排除：{{ excludedText }}</p>
      </section>
      <section v-if="conflictCount" aria-label="同名库冲突" class="conflicts">
        <h3>同名库冲突</h3>
        <ul>
          <li v-for="item in preview.conflicts" :key="item.source_kb_id">{{ item.name }}（目标环境已存在）</li>
        </ul>
      </section>
      <p v-else class="hint">没有同名知识库冲突，将作为新库导入。</p>
      <section v-if="preview.accounts.length" aria-label="账号映射预览">
        <h3>账号映射</h3>
        <ul>
          <li v-for="account in preview.accounts" :key="account.source_username">
            {{ account.source_username }}（{{ account.source_role }}）·
            {{ account.target_exists ? '目标环境已有同名账号，导入后待管理员核对' : '将新建受限账号，待管理员核对' }}
          </li>
        </ul>
      </section>
      <fieldset class="modes">
        <legend>冲突处理</legend>
        <label><input v-model="mode" type="radio" value="new" />新建副本</label>
        <label><input v-model="mode" type="radio" value="overwrite" />覆盖同名库</label>
        <label><input v-model="mode" type="radio" value="skip" />跳过同名库</label>
      </fieldset>
      <p v-if="mode === 'overwrite'" class="warning">
        <AlertTriangle />覆盖前将自动生成恢复前副本（pre-import 备份）。目标库现行授权保持不变，源包授权仅作参考。
      </p>
      <label v-if="needsConfirm" class="confirm-check">
        <input v-model="confirmed" type="checkbox" />我确认覆盖同名库，并已了解恢复前副本
      </label>
      <p class="hint">
        成员归属需在成员管理页核对，未核对账号不可登录；模型、联网和微信凭证需在目标环境重新配置。
      </p>
      <p v-if="error" role="alert">{{ error }}</p>
      <footer>
        <button type="button" :disabled="busy" @click="emit('close')">取消</button>
        <button class="primary danger" type="button" :disabled="confirmDisabled"
          @click="emit('confirm', { mode, confirm: needsConfirm ? confirmed : false })">
          {{ busy ? '导入中…' : '开始导入' }}
        </button>
      </footer>
    </template>

    <template v-else-if="result && result.report">
      <header class="dialog-head">
        <span class="icon success"><CheckCircle2 /></span>
        <div>
          <h2>恢复报告</h2>
          <p role="status">状态：{{ statusLabels[result.status] || result.status }} · 已验证</p>
        </div>
      </header>
      <p class="warning">
        <AlertTriangle />凭证需重新配置：{{ result.report.credentials_note || '模型、联网和微信凭证不会随备份迁移，请在系统设置中重新配置。' }}
        <RouterLink to="/settings">前往系统设置</RouterLink>
      </p>
      <section>
        <h3>库结果</h3>
        <ul>
          <li v-for="lib in result.report.imported_libraries" :key="lib.source_kb_id">
            {{ lib.name }} · {{ actionLabels[lib.action] || lib.action }} ·
            {{ lib.index_state === 'reusable' ? '索引可复用' : '索引待重建' }}
          </li>
          <li v-for="lib in result.report.skipped_libraries" :key="lib.source_kb_id">
            {{ lib.name }} · 已跳过
          </li>
        </ul>
      </section>
      <section v-if="result.report.index_rebuild.length" aria-label="索引待重建">
        <h3>索引待重建</h3>
        <ul>
          <li v-for="item in result.report.index_rebuild" :key="item.target_kb_id">
            <p>{{ item.name }}：{{ item.reason }}</p>
            <div class="row">
              <RouterLink :to="'/libraries/' + item.target_kb_id">查看知识库</RouterLink>
              <button type="button" :disabled="busy" @click="emit('rebuild', item.target_kb_id)">重建索引</button>
            </div>
          </li>
        </ul>
      </section>
      <p v-else>索引可复用，无需重建。</p>
      <p v-if="result.report.ownership_verification_required" class="warning">
        成员归属待核对，未核对账号不可登录。
        <RouterLink to="/settings/members">前往成员管理核对归属</RouterLink>
      </p>
      <p v-else>成员归属已核对。 <RouterLink to="/settings/members">成员管理</RouterLink></p>
      <section v-if="result.report.accounts.length" aria-label="账号核对结果">
        <h3>账号映射</h3>
        <p>
          <span v-for="account in result.report.accounts" :key="account.source_username + account.action">
            {{ account.source_username }}（{{ statusLabels[account.status] || account.status }}）
          </span>
        </p>
      </section>
      <p v-if="result.report.pre_import_backup">恢复前副本：{{ result.report.pre_import_backup }}</p>
      <p v-if="excludedText">跨范围排除：{{ excludedText }}</p>
      <p v-if="result.report.quarantined?.records || result.report.quarantined?.personal_partitions">
        已隔离：记录 {{ result.report.quarantined.records || 0 }} 条、个人分区
        {{ result.report.quarantined.personal_partitions || 0 }} 个，相关索引待重建。
      </p>
      <p v-if="result.report.source_grants_reference && Object.keys(result.report.source_grants_reference).length">
        源包授权仅作参考，未改变目标库现行授权。
      </p>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="notice" role="status">{{ notice }}</p>
      <footer>
        <button class="primary" type="button" :disabled="busy" @click="emit('close')">关闭</button>
      </footer>
    </template>
  </dialog>
</template>

<style>
.backup-dialog {
  width: min(720px, calc(100vw - 32px));
  max-height: 86vh;
  overflow: auto;
  border: 1px solid var(--line);
  border-radius: 16px;
  background: var(--surface);
  color: var(--text);
  padding: 24px 26px;
  box-shadow: 0 24px 80px var(--shadow);
  overflow-wrap: anywhere;
}
.backup-dialog::backdrop { background: var(--overlay); }
.backup-dialog .dialog-head { display: flex; gap: 12px; align-items: flex-start; margin-bottom: 14px; }
.backup-dialog .icon {
  display: grid; place-items: center; flex: none; width: 42px; height: 42px; border-radius: 11px;
  background: var(--warning-bg); color: var(--warning);
}
.backup-dialog .icon.success { background: var(--success-bg); color: var(--success); }
.backup-dialog .icon svg { width: 22px; height: 22px; }
.backup-dialog h2 { font-size: 19px; line-height: 1.4; }
.backup-dialog h3 { font-size: 15px; margin: 16px 0 8px; }
.backup-dialog p, .backup-dialog li { font-size: 14px; line-height: 1.7; }
.backup-dialog ul { margin: 6px 0; padding-left: 20px; }
.backup-dialog .summary, .backup-dialog .conflicts {
  background: var(--surface-muted); border-radius: 10px; padding: 12px 16px; margin: 10px 0;
}
.backup-dialog .modes { border: 0; padding: 0; margin: 14px 0 8px; display: grid; gap: 8px; }
.backup-dialog .modes legend { font-size: 14px; font-weight: 600; margin-bottom: 4px; }
.backup-dialog .modes label, .backup-dialog .confirm-check {
  display: flex; align-items: center; gap: 8px; font-size: 14px; cursor: pointer;
}
.backup-dialog input[type=radio], .backup-dialog input[type=checkbox] {
  width: 16px; height: 16px; accent-color: var(--action); flex: none;
}
.backup-dialog .confirm-check { margin: 10px 0; font-weight: 600; }
.backup-dialog .warning {
  display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-start;
  background: var(--warning-bg); color: var(--warning); border: 1px solid var(--warning-line);
  border-radius: 8px; padding: 10px 12px; margin: 10px 0;
}
.backup-dialog .warning svg { width: 17px; height: 17px; flex: none; margin-top: 3px; }
.backup-dialog .warning a, .backup-dialog section a { color: var(--action); font-weight: 600; }
.backup-dialog .hint { color: var(--subtle); font-size: 13px; margin: 8px 0; }
.backup-dialog .row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 8px; }
.backup-dialog footer {
  display: flex; justify-content: flex-end; gap: 10px; margin-top: 18px; padding-top: 14px;
  border-top: 1px solid var(--line-soft);
}
.backup-dialog footer button, .backup-dialog .row button {
  height: 36px; padding: 0 15px; border-radius: 8px; border: 1px solid var(--line-strong);
  background: var(--surface); color: var(--text); font-weight: 500;
}
.backup-dialog footer .primary { background: var(--action); border-color: var(--action); color: var(--on-action); }
.backup-dialog footer .primary.danger { background: var(--danger); border-color: var(--danger); color: var(--on-action); }
.backup-dialog footer .primary:disabled { opacity: .55; cursor: not-allowed; }
.backup-dialog [role=status] { color: var(--success); font-weight: 600; }
.backup-dialog [role=alert] { color: var(--danger); background: var(--danger-bg); padding: 10px 12px; border-radius: 8px; }
@media (max-width: 730px) {
  .backup-dialog { padding: 18px 16px; max-height: 90vh; }
  .backup-dialog .dialog-head { gap: 9px; }
  .backup-dialog footer { flex-direction: column-reverse; }
  .backup-dialog footer button { width: 100%; }
}
</style>
