<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api } from '../api/client'
import { requestLibraries, type Library } from '../api/libraries'
import { localTime } from '../api/settings'
import { useAuth } from '../stores/auth'
import {
  addWechatAllow, deleteWechatAllow, getWechatSettings, getWechatStatus, listWechatAccounts,
  listWechatAllow, listWechatMessages, logoutWechat, saveWechatSettings, startWechatLogin,
  updateWechatAllow,
  type WechatAccount, type WechatAllow, type WechatLog, type WechatSettings, type WechatStatus,
} from '../api/wechat'

const auth = useAuth()
const loading = ref(true)
const error = ref('')
const status = ref<WechatStatus | null>(null)
const allows = ref<WechatAllow[]>([])
const libraries = ref<Library[]>([])
const accounts = ref<WechatAccount[]>([])
const logs = ref<WechatLog[]>([])
const settings = ref<WechatSettings>({ default_kb_id: null, max_chunks: 8, chunk_length: 120 })
const newUserId = ref('')
const newAppUserId = ref('')
const newAlias = ref('')
const busy = ref('')
const savingSettings = ref(false)
const statusNotice = ref('')
const settingsNotice = ref('')
const allowNotice = ref('')
const allowError = ref('')
const qrStamp = ref(Date.now())
let pollTimer: number | undefined

const labels: Record<string, string> = {
  IDLE: '未连接', WAITING: '等待扫码', SCANED: '已扫码，等待确认',
  CONNECTED: '已连接', EXPIRED: '已过期，请重新连接', ERROR: '连接异常',
}
const statusKey = computed(() => status.value?.state || status.value?.phase || 'IDLE')
const statusLabel = computed(() => labels[statusKey.value] || statusKey.value)
const badgeClass = computed(() => {
  if (statusKey.value === 'CONNECTED') return 'success'
  if (statusKey.value === 'WAITING' || statusKey.value === 'SCANED') return 'running'
  if (statusKey.value === 'EXPIRED' || statusKey.value === 'ERROR') return 'failed'
  return 'unconfigured'
})
const needsQr = computed(() => (
  (statusKey.value === 'WAITING' || statusKey.value === 'SCANED')
  && Boolean(status.value?.has_qr)
))
const expired = computed(() => statusKey.value === 'EXPIRED')
const connected = computed(() => statusKey.value === 'CONNECTED')
const failed = computed(() => statusKey.value === 'ERROR' || statusKey.value === 'EXPIRED')
const qrUrl = computed(() => `/api/v1/wechat/qr.png?ts=${qrStamp.value}`)

function formatTime(value?: string | null) {
  if (!value) return '—'
  try {
    return localTime(value)
  } catch {
    return value
  }
}

function stopPolling() {
  if (pollTimer !== undefined) {
    window.clearTimeout(pollTimer)
    pollTimer = undefined
  }
}

function schedulePoll() {
  stopPolling()
  if (statusKey.value !== 'WAITING' && statusKey.value !== 'SCANED') return
  pollTimer = window.setTimeout(async () => {
    pollTimer = undefined
    try {
      const next = await getWechatStatus()
      if (next.state !== status.value?.state || next.has_qr !== status.value?.has_qr) {
        qrStamp.value = Date.now()
      }
      status.value = next
      if (next.state === 'CONNECTED' || next.state === 'EXPIRED' || next.state === 'ERROR') {
        await refreshLogs()
      }
    } catch {
      // Keep polling while the page stays open; the banner shows last status.
    }
    schedulePoll()
  }, 1500)
}

async function refreshLogs() {
  try {
    logs.value = await listWechatMessages()
  } catch {
    logs.value = []
  }
}

async function refreshAllows() {
  allows.value = await listWechatAllow()
}

async function load() {
  if (!auth.ready) {
    try { await auth.load() } catch { /* identity failure is shown below */ }
  }
  loading.value = false
  if (!auth.isAdmin) return
  error.value = ''
  try {
    const [statusData, allowData, settingsData, logData, libraryRows, accountRows] = await Promise.all([
      getWechatStatus(),
      listWechatAllow(),
      getWechatSettings(),
      listWechatMessages(),
      requestLibraries(),
      listWechatAccounts(),
    ])
    status.value = statusData
    allows.value = allowData
    settings.value = {
      default_kb_id: settingsData.default_kb_id ?? null,
      max_chunks: settingsData.max_chunks,
      chunk_length: settingsData.chunk_length,
    }
    logs.value = logData
    libraries.value = libraryRows
    accounts.value = accountRows
    qrStamp.value = Date.now()
    schedulePoll()
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

async function connect() {
  busy.value = 'connect'
  error.value = statusNotice.value = ''
  try {
    status.value = await startWechatLogin()
    qrStamp.value = Date.now()
    statusNotice.value = '已获取登录二维码，请用微信扫码并在手机上确认'
    schedulePoll()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = ''
  }
}

async function disconnect() {
  stopPolling()
  busy.value = 'disconnect'
  error.value = statusNotice.value = ''
  try {
    status.value = await logoutWechat()
    qrStamp.value = Date.now()
    statusNotice.value = '已断开微信连接'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = ''
  }
}

async function addBinding() {
  if (!newUserId.value.trim() || !newAppUserId.value) {
    allowError.value = '请填写微信用户 ID 并选择绑定应用账号'
    return
  }
  busy.value = 'add'
  allowError.value = allowNotice.value = ''
  try {
    await addWechatAllow({
      user_id: newUserId.value.trim(),
      app_user_id: newAppUserId.value,
      alias: newAlias.value.trim() || null,
      enabled: true,
    })
    newUserId.value = ''
    newAppUserId.value = ''
    newAlias.value = ''
    await refreshAllows()
    allowNotice.value = '已添加绑定'
  } catch (failure) {
    allowError.value = (failure as Error).message
  } finally {
    busy.value = ''
  }
}

async function saveRow(row: WechatAllow) {
  busy.value = row.user_id
  allowError.value = allowNotice.value = ''
  try {
    await updateWechatAllow(row.user_id, {
      app_user_id: row.app_user_id,
      alias: row.alias || null,
      default_kb_id: row.default_kb_id || null,
      enabled: row.enabled,
    })
    await refreshAllows()
    allowNotice.value = `已保存 ${row.user_id}`
  } catch (failure) {
    allowError.value = (failure as Error).message
  } finally {
    busy.value = ''
  }
}

async function toggleRow(row: WechatAllow, enabled: boolean) {
  const previous = row.enabled
  row.enabled = enabled
  allowError.value = allowNotice.value = ''
  try {
    await updateWechatAllow(row.user_id, { enabled })
    await refreshAllows()
    allowNotice.value = enabled ? `已启用 ${row.user_id}` : `已停用 ${row.user_id}`
  } catch (failure) {
    row.enabled = previous
    allowError.value = (failure as Error).message
  }
}

async function removeRow(row: WechatAllow) {
  busy.value = row.user_id
  allowError.value = allowNotice.value = ''
  try {
    await deleteWechatAllow(row.user_id)
    await refreshAllows()
    allowNotice.value = `已删除 ${row.user_id}`
  } catch (failure) {
    allowError.value = (failure as Error).message
  } finally {
    busy.value = ''
  }
}

async function saveSettings() {
  const maxChunks = Number(settings.value.max_chunks)
  const chunkLength = Number(settings.value.chunk_length)
  if (!Number.isInteger(maxChunks) || maxChunks < 1 || maxChunks > 8) {
    error.value = '推送上限应为 1–8 条'
    return
  }
  if (!Number.isInteger(chunkLength) || chunkLength < 20 || chunkLength > 1000) {
    error.value = '单条阈值应为 20–1000 字'
    return
  }
  savingSettings.value = true
  error.value = settingsNotice.value = ''
  try {
    const saved = await saveWechatSettings({
      default_kb_id: settings.value.default_kb_id || null,
      max_chunks: maxChunks,
      chunk_length: chunkLength,
    })
    settings.value = saved
    settingsNotice.value = '已保存'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    savingSettings.value = false
  }
}

onMounted(load)
onUnmounted(stopPolling)
</script>

<template>
  <div class="page wechat-page">
    <header class="wechat-head">
      <div>
        <h1>微信助手</h1>
        <p class="hint">通过 iLink 出站长轮询连接微信，凭证仅保存在服务端。</p>
      </div>
      <RouterLink class="records-link" to="/qa?channel=wechat">查看微信记录</RouterLink>
    </header>

    <p v-if="loading" role="status" class="hint">正在读取微信配置…</p>
    <template v-else-if="!auth.isAdmin">
      <p role="alert">仅管理员可管理微信连接。</p>
    </template>
    <template v-else>
      <p v-if="error" role="alert" class="banner">{{ error }}</p>
      <template v-if="status">
        <div class="wechat-grid">
          <section class="panel" aria-label="连接状态">
            <header class="panel-head">
              <h2>微信连接</h2>
              <span class="badge" :class="badgeClass" role="status">{{ statusLabel }}</span>
            </header>
            <p v-if="failed && status.last_error" class="failure" role="alert">{{ status.last_error }}</p>
            <p v-else-if="expired" class="failure" role="alert">二维码已过期，请重新连接。</p>
            <div v-if="needsQr" class="qr-box">
              <img :src="qrUrl" alt="微信登录二维码" width="220" height="220" />
              <p>微信扫码后确认即可连接</p>
            </div>
            <p v-else-if="connected" class="connected">
              已连接<span v-if="status.bot_id"> · Bot: {{ status.bot_id }}</span>
            </p>
            <p v-else class="hint">未连接。点击「重新连接」获取登录二维码。</p>
            <dl v-if="status.last_heartbeat" class="meta-list">
              <div><dt>最近心跳</dt><dd>{{ formatTime(status.last_heartbeat) }}</dd></div>
            </dl>
            <div class="actions">
              <button class="primary" type="button" :disabled="busy === 'connect'" @click="connect">
                重新连接
              </button>
              <button type="button" :disabled="busy === 'disconnect'" @click="disconnect">断开</button>
            </div>
            <p v-if="statusNotice" role="status" class="notice">{{ statusNotice }}</p>
          </section>

          <section class="panel" aria-label="快速模式设置">
            <h2>默认库与快速模式</h2>
            <label>默认知识库
              <select v-model="settings.default_kb_id" aria-label="默认知识库">
                <option :value="null">跟随成员绑定</option>
                <option v-for="item in libraries" :key="item.id" :value="item.id">{{ item.name }}</option>
              </select>
            </label>
            <div class="fields">
              <label>推送上限
                <input v-model.number="settings.max_chunks" type="number" min="1" max="8" aria-label="推送上限" />
              </label>
              <label>单条阈值
                <input v-model.number="settings.chunk_length" type="number" min="20" max="1000" aria-label="单条阈值" />
              </label>
            </div>
            <p class="hint">
              超长回答最多分 {{ settings.max_chunks }} 条；累积到 {{ settings.chunk_length }} 字即切分；关闭思考并跳过改写。
            </p>
            <button class="primary" type="button" :disabled="savingSettings" @click="saveSettings">保存设置</button>
            <p v-if="settingsNotice" role="status" class="notice">{{ settingsNotice }}</p>
            <p class="hint">手机私聊直接发送文件即可入库。管理员上传到共享资料，成员上传到个人资料。有多个库时，先发「#库 名称」选择目标。支持 PDF、DOCX、MD、TXT、HTML、CSV、XLSX、PPTX。</p>
            <p class="hint">指令：#搜 关键词 · #题 5 单选 难度3 · #规划 · #库 名称 · #记录 · #导出 · #帮助</p>
          </section>
        </div>

        <section class="panel" aria-label="白名单管理">
          <h2>白名单管理</h2>
          <p class="hint">每个微信身份须由管理员绑定应用账号；每次消息和分段发送都会重新核对账号与知识库授权。</p>
          <ul v-if="allows.length" class="allow-list">
            <li v-for="row in allows" :key="row.user_id">
              <div class="allow-id">
                <strong>{{ row.user_id }}</strong>
                <span class="meta">{{ row.username || '未绑定账号' }} · 最近活跃 {{ row.last_seen_at ? formatTime(row.last_seen_at) : '—' }}</span>
              </div>
              <label>账号
                <select v-model="row.app_user_id" :aria-label="'账号 ' + row.user_id">
                  <option
                    v-if="row.app_user_id && !accounts.some(item => item.id === row.app_user_id)"
                    :value="row.app_user_id"
                  >{{ row.username || row.app_user_id }}（已停用或不可用）</option>
                  <option v-for="account in accounts" :key="account.id" :value="account.id">
                    {{ account.username }}<template v-if="account.role === 'admin'">（管理员）</template>
                  </option>
                </select>
              </label>
              <label>别名
                <input v-model="row.alias" :aria-label="'别名 ' + row.user_id" placeholder="可留空" />
              </label>
              <label class="check">
                <input type="checkbox" :checked="row.enabled" :aria-label="'启用 ' + row.user_id"
                       @change="toggleRow(row, ($event.target as HTMLInputElement).checked)" />启用
              </label>
              <div class="row-actions">
                <button type="button" :disabled="busy === row.user_id" @click="saveRow(row)">保存</button>
                <button type="button" :disabled="busy === row.user_id" @click="removeRow(row)">删除</button>
              </div>
            </li>
          </ul>
          <p v-else class="hint">还没有绑定白名单。</p>
          <form class="allow-form" @submit.prevent="addBinding">
            <h3>添加绑定</h3>
            <label>微信用户 ID <input v-model="newUserId" required /></label>
            <label>绑定应用账号
              <select v-model="newAppUserId" required>
                <option value="" disabled>请选择应用账号</option>
                <option v-for="account in accounts" :key="account.id" :value="account.id">
                  {{ account.username }}<template v-if="account.role === 'admin'">（管理员）</template>
                </option>
              </select>
            </label>
            <label>备注 <input v-model="newAlias" /></label>
            <button class="primary" type="submit" :disabled="busy === 'add' || !accounts.length">添加绑定</button>
          </form>
          <p v-if="!accounts.length" class="hint">没有可绑定的启用账号，请先在成员管理中邀请成员并启用。</p>
          <p v-if="allowNotice" role="status" class="notice">{{ allowNotice }}</p>
          <p v-if="allowError" role="alert" class="failure">{{ allowError }}</p>
        </section>

        <section class="panel" aria-label="消息日志">
          <header class="panel-head">
            <h2>最近 50 条消息日志</h2>
            <RouterLink to="/qa?channel=wechat">问答记录</RouterLink>
          </header>
          <ul v-if="logs.length" class="log-list">
            <li v-for="item in logs" :key="item.id ?? item.created_at + item.text">
              <span class="log-time">{{ formatTime(item.created_at) }}</span>
              <span class="log-dir" aria-hidden="true">{{ item.direction === 'in' ? '←' : item.direction === 'out' ? '→' : '•' }}</span>
              <span class="log-text">{{ item.text }}</span>
            </li>
          </ul>
          <p v-else class="hint">暂无消息日志</p>
        </section>
      </template>
    </template>
  </div>
</template>

<style scoped>
.wechat-page {
  max-width: 1280px; margin: 0 auto; padding: 0; display: grid; gap: 16px; min-width: 0;
}
.wechat-head {
  display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; flex-wrap: wrap;
}
.wechat-head h1 { font-size: 26px; margin: 0; }
.wechat-head .hint { margin-top: 6px; font-size: 14px; }
.records-link, .panel a { color: var(--action); font-size: 14px; text-decoration: none; }
.records-link {
  border: 1px solid var(--chip-line); background: var(--action-soft); border-radius: 9px;
  padding: 8px 14px; font-size: 13px; font-weight: 500;
}
.records-link:hover { background: var(--action-soft); color: var(--action-hover); }
.panel a:hover { text-decoration: underline; }
.hint { color: var(--text-muted); font-size: 13px; line-height: 1.65; margin: 0; }
.banner, .failure {
  background: var(--danger-bg); border: 1px solid var(--danger-line); color: var(--danger);
  border-radius: 10px; padding: 10px 12px; margin: 0; font-size: 14px; overflow-wrap: anywhere;
}
.notice {
  background: var(--success-bg); color: var(--success); border-radius: 10px;
  padding: 8px 10px; margin: 0; font-size: 13px;
}
.wechat-grid {
  display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 16px; align-items: start;
}
.panel {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 18px 20px; display: grid; gap: 11px; align-content: start; min-width: 0;
  box-shadow: 0 1px 2px var(--shadow);
}
.panel h2 { font-size: 17px; margin: 0; }
.panel h3 { font-size: 14px; margin: 0; }
.panel-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.panel-head a { margin-left: auto; }
.badge {
  display: inline-flex; align-items: center; gap: 6px; font-size: 12px; border-radius: 999px;
  padding: 2px 10px; border: 1px solid var(--line); color: var(--text-muted); background: var(--surface-muted);
}
.badge::before {
  content: ''; width: 7px; height: 7px; border-radius: 50%; background: var(--line-strong);
}
.badge.success { color: var(--success); background: var(--success-bg); border-color: transparent; }
.badge.success::before { background: var(--success); }
.badge.running { color: var(--warning); background: var(--warning-bg); border-color: var(--warning-line); }
.badge.running::before { background: var(--warning); }
.badge.failed { color: var(--danger); background: var(--danger-bg); border-color: var(--danger-line); }
.badge.failed::before { background: var(--danger); }
.qr-box {
  display: grid; gap: 8px; justify-items: center; padding: 12px;
  border: 1px solid var(--line); border-radius: 10px; background: var(--surface-muted);
}
.qr-box img {
  width: 220px; height: 220px; max-width: 100%; object-fit: contain;
  background: var(--surface); border-radius: 8px;
}
.qr-box p, .connected { margin: 0; font-size: 13px; color: var(--text-muted); }
.connected { color: var(--success); font-weight: 600; }
.actions { display: flex; gap: 8px; flex-wrap: wrap; }
button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px;
  padding: 7px 12px; color: var(--text); font: inherit; font-size: 13px; cursor: pointer;
}
button:not(:disabled):not(.primary):hover { background: var(--action-soft); border-color: var(--chip-line); color: var(--action); }
button:disabled { opacity: .5; cursor: default; }
.primary {
  background: var(--action); border-color: var(--action); color: var(--on-action); font-weight: 600;
}
.primary:not(:disabled):hover { background: var(--action-hover); color: var(--on-action); }
label {
  display: grid; gap: 6px; color: var(--text-muted); font-size: 12px; font-weight: 500; min-width: 0;
}
select, input {
  width: 100%; min-width: 0; max-width: 100%; height: 38px; border: 1px solid var(--line-strong);
  border-radius: 8px; padding: 0 10px; font: inherit; font-weight: 400; font-size: 14px;
  color: var(--text); background: var(--surface);
}
.fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
label.check { display: flex; align-items: center; gap: 6px; color: var(--text); font-size: 13px; }
label.check input { width: 16px; height: 16px; padding: 0; margin: 0; accent-color: var(--action); flex: none; }
.meta-list { display: grid; gap: 4px; margin: 0; }
.meta-list div { display: flex; justify-content: space-between; gap: 8px; font-size: 13px; }
.meta-list dt { color: var(--text-muted); }
.meta-list dd { margin: 0; }
.allow-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.allow-list li {
  display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; padding: 10px 12px;
  border: 1px solid var(--line); border-radius: 10px; background: var(--surface-muted); min-width: 0;
}
.allow-id { display: grid; gap: 3px; flex: 1 1 180px; min-width: 0; overflow-wrap: anywhere; }
.allow-list label { flex: 1 1 150px; }
.allow-list .check { flex: 0 0 auto; align-self: center; margin-bottom: 6px; }
.meta { color: var(--text-muted); font-size: 12px; }
.row-actions { display: flex; gap: 6px; align-self: center; }
.allow-form {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)) auto; gap: 10px;
  align-items: end; border: 1px solid var(--line); background: var(--surface-muted);
  border-radius: 12px; padding: 14px; margin-top: 4px;
}
.allow-form h3 { grid-column: 1 / -1; }
.allow-form .primary { height: 38px; }
.log-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; max-height: 420px; overflow: auto; }
.log-list li {
  display: grid; grid-template-columns: 150px 16px minmax(0, 1fr); gap: 8px;
  align-items: start; font-size: 13px; padding: 6px 0; border-bottom: 1px solid var(--line-soft);
  overflow-wrap: anywhere;
}
.log-time { color: var(--text-muted); font-size: 12px; }
.log-dir { color: var(--action); }
.log-text { white-space: pre-wrap; }
@media (max-width: 1023px) {
  .wechat-grid { grid-template-columns: minmax(0, 1fr); }
  .allow-form { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
  .allow-form h3 { grid-column: 1 / -1; }
}
@media (max-width: 768px) {
  .fields, .allow-form { grid-template-columns: minmax(0, 1fr); }
  .panel { padding: 14px; }
  .log-list li { grid-template-columns: minmax(0, 1fr); }
  .log-dir { display: none; }
  .wechat-head { align-items: flex-start; flex-direction: column; }
}
</style>
