<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api } from '../api/client'
import { requestLibraries, type Library } from '../api/libraries'
import { localTime } from '../api/settings'
import { listOwnership, verifyOwnership, type OwnershipRow } from '../api/backup'
import { useAuth } from '../stores/auth'

interface Invite {
  id: string
  status: string
  expires_at: string
  libraries: { id: string; name: string }[]
}
interface Member {
  id: string
  username: string
  enabled: boolean
  libraries: { id: string; name: string }[]
}

const labels: Record<string, string> = {
  pending: '待使用', used: '已使用', expired: '已过期', cancelled: '已取消',
}
const ownershipLabels: Record<string, string> = {
  pending: '待核对', verified: '已核对', quarantined: '已隔离',
}
const ownership = ref<OwnershipRow[]>([])
const ownershipBusy = ref('')
const ownershipError = ref('')
const ownershipNote = ref('')
const auth = useAuth()
const libraries = ref<Library[]>([])
const invites = ref<Invite[]>([])
const members = ref<Member[]>([])
const links = ref<Record<string, string>>({})
const picked = ref<string[]>([])
const editing = ref<Member>()
const grants = ref<string[]>([])
const removed = ref<{ id: string; name: string }[]>([])
const dialog = ref<HTMLDialogElement>()
const error = ref('')
const busy = ref(false)
const dropping = computed(() => removed.value.map(item => item.name).join('、'))

async function loadOwnership() {
  try {
    ownership.value = await listOwnership()
  } catch {
    ownership.value = []
  }
}

async function refresh() {
  const [inviteRows, memberRows, libraryRows] = await Promise.all([
    api<Invite[]>('/api/v1/members/invites'),
    api<Member[]>('/api/v1/members'),
    requestLibraries(),
    loadOwnership(),
  ])
  invites.value = inviteRows
  members.value = memberRows
  libraries.value = libraryRows
}

async function verifyOwnershipRow(row: OwnershipRow, verified: boolean) {
  if (ownershipBusy.value) return
  ownershipBusy.value = row.id
  ownershipError.value = ownershipNote.value = ''
  try {
    await verifyOwnership(row.id, verified)
    ownershipNote.value = verified ? `已核对 ${row.source_username} 的归属` : `已隔离 ${row.source_username}`
    await refresh()
  } catch (failure) {
    ownershipError.value = (failure as Error).message
  } finally {
    ownershipBusy.value = ''
  }
}

onMounted(async () => {
  if (!auth.ready) {
    try { await auth.load() } catch { error.value = '无法读取身份' }
  }
  if (!auth.isAdmin) return
  try { await refresh() } catch (failure) { error.value = (failure as Error).message }
})

async function createInvite() {
  error.value = ''
  busy.value = true
  try {
    const data = await api<Invite & { link: string }>('/api/v1/members/invites', 'POST', {
      library_ids: picked.value,
    })
    links.value = { ...links.value, [data.id]: data.link }
    picked.value = []
    await refresh()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function copy(id: string) {
  const link = links.value[id]
  if (!link) return
  await navigator.clipboard.writeText(link).catch(() => undefined)
}

async function cancel(id: string) {
  error.value = ''
  await api(`/api/v1/members/invites/${id}`, 'DELETE', {})
  await refresh()
}

function edit(member: Member) {
  editing.value = member
  grants.value = member.libraries.map(item => item.id)
}

function saveGrants() {
  if (!editing.value) return
  const current = new Set(editing.value.libraries.map(item => item.id))
  removed.value = editing.value.libraries.filter(item => !grants.value.includes(item.id) && current.has(item.id))
  if (removed.value.length) {
    dialog.value?.showModal()
    return
  }
  void commit()
}

async function commit() {
  if (!editing.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await api(`/api/v1/members/${editing.value.id}/libraries`, 'PUT', { library_ids: grants.value })
    dialog.value?.close()
    editing.value = undefined
    await refresh()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function toggle(member: Member) {
  error.value = ''
  await api(`/api/v1/members/${member.id}`, 'PATCH', { enabled: !member.enabled })
  await refresh()
}

async function resetPassword(member: Member) {
  error.value = ''
  const data = await api<{ link: string }>(`/api/v1/members/${member.id}/password-reset`, 'POST', {})
  links.value = { ...links.value, [member.id]: data.link }
}
</script>

<template>
  <div class="page members">
    <h1>成员管理</h1>
    <p v-if="!auth.isAdmin" role="alert">没有操作权限。成员不能查看或修改账号授权。</p>
    <template v-else>
      <p v-if="error" role="alert">{{ error }}</p>
      <section class="panel">
        <h2>生成邀请</h2>
        <fieldset>
          <legend>选择可访问知识库</legend>
          <label v-for="item in libraries" :key="item.id">
            <input v-model="picked" type="checkbox" :value="item.id" />{{ item.name }}
          </label>
        </fieldset>
        <button class="primary" type="button" :disabled="busy || !picked.length" @click="createInvite">生成邀请</button>
      </section>
      <section class="panel">
        <h2>邀请</h2>
        <article v-for="invite in invites" :key="invite.id">
          <p>邀请状态：{{ labels[invite.status] || invite.status }} · 到期时间 {{ localTime(invite.expires_at) }}</p>
          <p>{{ invite.libraries.map(item => item.name).join('、') || '未关联知识库' }}</p>
          <label v-if="links[invite.id]">邀请链接
            <input readonly :value="links[invite.id]" aria-label="邀请链接" />
          </label>
          <div class="row">
            <button v-if="links[invite.id]" type="button" @click="copy(invite.id)">复制链接</button>
            <button v-if="invite.status === 'pending'" type="button" @click="cancel(invite.id)">取消邀请</button>
          </div>
        </article>
        <p v-if="!invites.length">还没有邀请。</p>
      </section>
      <section class="panel">
        <h2>成员</h2>
        <article v-for="member in members" :key="member.id">
          <h3>{{ member.username }}</h3>
          <p>账号状态：{{ member.enabled ? '已启用' : '已停用' }}</p>
          <p>已授权库：{{ member.libraries.map(item => item.name).join('、') || '暂无' }}</p>
          <div class="row">
            <button type="button" @click="edit(member)">编辑授权</button>
            <button type="button" @click="resetPassword(member)">重置密码</button>
            <button type="button" @click="toggle(member)">{{ member.enabled ? '停用' : '启用' }}</button>
          </div>
          <form v-if="editing?.id === member.id" class="grants" @submit.prevent="saveGrants">
            <fieldset>
              <legend>编辑 {{ member.username }} 的授权</legend>
              <label v-for="item in libraries" :key="item.id">
                <input v-model="grants" type="checkbox" :value="item.id" />{{ item.name }}
              </label>
            </fieldset>
            <button class="primary" :disabled="busy">保存授权</button>
          </form>
          <label v-if="links[member.id]">重置链接
            <input readonly :value="links[member.id]" aria-label="重置链接" />
          </label>
        </article>
        <p v-if="!members.length">还没有成员。</p>
      </section>
      <section v-if="ownership.length" class="panel ownership">
        <h2>导入账号归属</h2>
        <p class="ownership-hint">导入后的成员账号需管理员核对归属；未核对账号禁止登录。</p>
        <p v-if="ownershipError" role="alert">{{ ownershipError }}</p>
        <p v-if="ownershipNote" role="status">{{ ownershipNote }}</p>
        <article v-for="row in ownership" :key="row.id">
          <h3>{{ row.source_username }}
            <span class="state" :class="row.status">{{ ownershipLabels[row.status] || row.status }}</span>
          </h3>
          <p>来源账号：{{ row.source_username }}（{{ row.source_role }}） · 目标账号：{{ row.target_username || '未映射' }}</p>
          <p v-if="row.status === 'pending'">归属待管理员核对，未核对账号暂不可登录。</p>
          <div v-if="row.status === 'pending'" class="row">
            <button type="button" :disabled="ownershipBusy === row.id"
              @click="verifyOwnershipRow(row, true)">确认归属</button>
            <button type="button" :disabled="ownershipBusy === row.id"
              @click="verifyOwnershipRow(row, false)">隔离账号</button>
          </div>
        </article>
      </section>
      <dialog ref="dialog" class="kb-dialog" aria-label="确认撤权">
        <h2>确认撤权</h2>
        <p>将取消「{{ dropping }}」的访问。</p>
        <p>记录会保留，重新授权后可再次查看</p>
        <footer>
          <button type="button" @click="dialog?.close()">取消</button>
          <button class="primary" type="button" :disabled="busy" @click="commit">确认撤权</button>
        </footer>
      </dialog>
    </template>
  </div>
</template>

<style>
.members { max-width: 880px; }
.members h1 { margin-bottom: 18px; }
.members .panel {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 22px 24px; margin-bottom: 16px;
}
.members h2 { font-size: 18px; margin-bottom: 12px; }
.members fieldset { border: 0; margin: 0 0 12px; padding: 0; display: grid; gap: 8px; }
.members label { display: flex; align-items: center; gap: 8px; font-size: 14px; }
.members input[type=checkbox] { width: 16px; height: 16px; accent-color: var(--action); }
.members input:not([type=checkbox]) {
  display: block; width: 100%; height: 40px; margin-top: 6px; padding: 0 12px;
  border: 1px solid var(--line-strong); border-radius: 8px; font: inherit;
}
.members article + article { border-top: 1px solid var(--line); margin-top: 14px; padding-top: 14px; }
.members .row, .members .grants { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.members .primary {
  background: var(--action); color: var(--on-action); border-radius: 8px; padding: 10px 16px; justify-content: center;
}
.members .primary:not(:disabled):hover { background: var(--action-hover); color: var(--on-action); }
.members .ownership-hint { font-size: 13px; color: var(--subtle); margin-bottom: 8px; line-height: 1.7; }
.members .ownership h3 { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.members .ownership .state {
  font-size: 12px; padding: 3px 9px; border-radius: 15px; background: var(--surface-muted); color: var(--subtle);
}
.members .ownership .state.pending { background: var(--warning-bg); color: var(--warning); }
.members .ownership .state.verified { background: var(--success-bg); color: var(--success); }
.members .ownership .state.quarantined { background: var(--danger-bg); color: var(--danger); }
.members .ownership [role=status] { color: var(--success); font-size: 14px; margin: 8px 0; }
.members .ownership [role=alert] { color: var(--danger); background: var(--danger-bg); padding: 8px 10px; border-radius: 8px; }
@media (max-width: 735px) {
  .members .panel { padding: 16px; }
  .members .primary { width: 100%; }
}
</style>
