<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import {
  emptyRecycle, listRecycle, purgeRecycle, restoreRecycle, type RecycleItem,
} from '../api/recycle'

const items = ref<RecycleItem[]>([])
const kind = ref('')
const error = ref('')
const notice = ref('')
const busy = ref(false)
const confirmTitle = ref('永久删除')
const confirmText = ref('永久删除后无法恢复。')
const confirmButton = ref('确认永久删除')
const pending = ref<RecycleItem | null>(null)
const emptying = ref(false)
const dialog = ref<HTMLDialogElement>()

const labels: Record<string, string> = { document: '文档', note: '笔记', folder: '文件夹' }

async function load() {
  try {
    items.value = await listRecycle(kind.value)
    error.value = ''
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

function openPurge(item: RecycleItem) {
  pending.value = item
  emptying.value = false
  confirmTitle.value = '永久删除'
  confirmText.value = `永久删除「${item.title}」后无法恢复。`
  confirmButton.value = '确认永久删除'
  dialog.value?.showModal()
}

function openEmpty() {
  pending.value = null
  emptying.value = true
  confirmTitle.value = '清空回收站'
  confirmText.value = '将永久删除回收站中你有权清理的资料，且无法恢复。'
  confirmButton.value = '确认清空'
  dialog.value?.showModal()
}

function closeConfirm() {
  dialog.value?.close()
  pending.value = null
  emptying.value = false
}

async function confirmAction() {
  busy.value = true
  try {
    if (emptying.value) {
      await emptyRecycle()
      notice.value = '回收站已清空'
    } else if (pending.value) {
      await purgeRecycle(pending.value.kind, pending.value.id)
      notice.value = '已永久删除'
    }
    closeConfirm()
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function restore(item: RecycleItem) {
  busy.value = true
  notice.value = ''
  try {
    await restoreRecycle(item.kind, item.id)
    notice.value = item.kind === 'document' || item.kind === 'folder'
      ? '已还原，索引完成前不会出现在检索中'
      : '已还原'
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

onMounted(load)
watch(kind, load)
</script>

<template>
  <section class="recycle">
    <header>
      <h1>回收站</h1>
      <p>删除的资料默认保留 7 天，问答会话保留 30 天。这里只显示你有权处理的内容。</p>
    </header>
    <div class="toolbar">
      <label>显示范围
        <select v-model="kind">
          <option value="">全部</option>
          <option value="document">文档</option>
          <option value="note">笔记</option>
          <option value="folder">文件夹</option>
        </select>
      </label>
      <button type="button" :disabled="busy || !items.length" @click="openEmpty">清空回收站</button>
    </div>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="doc-scroll">
      <table>
        <thead>
          <tr><th>名称</th><th>类型</th><th>剩余保留</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.kind + item.id">
            <td>{{ item.title }}</td>
            <td>{{ labels[item.kind] || item.kind }}</td>
            <td>剩余 {{ item.remaining_days }} 天</td>
            <td>
              <button type="button" :disabled="busy" @click="restore(item)">还原</button>
              <button type="button" :disabled="busy" @click="openPurge(item)">永久删除</button>
            </td>
          </tr>
          <tr v-if="!items.length"><td colspan="4">还没有可还原的资料</td></tr>
        </tbody>
      </table>
    </div>
    <dialog ref="dialog" class="confirm" aria-label="删除确认" @close="pending = null">
      <h2>{{ confirmTitle }}</h2>
      <p>{{ confirmText }}</p>
      <footer>
        <button type="button" @click="closeConfirm">取消</button>
        <button type="button" :disabled="busy" @click="confirmAction">{{ confirmButton }}</button>
      </footer>
    </dialog>
  </section>
</template>

<style scoped>
.recycle { text-align: left; display: grid; gap: 12px; }
.recycle h1 { font-size: 22px; }
.recycle p { margin: 0; }
.toolbar, .confirm footer { display: flex; gap: 8px; align-items: end; flex-wrap: wrap; }
.toolbar label { display: grid; gap: 4px; font-size: 13px; color: var(--subtle); }
.toolbar select, .recycle button { font: inherit; }
.doc-scroll { overflow-x: auto; max-width: 100%; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--line); }
.confirm {
  width: min(420px, calc(100% - 32px)); border: none; border-radius: 16px; padding: 24px;
}
.confirm::backdrop { background: var(--overlay); }
.confirm h2 { margin: 0 0 8px; font-size: 18px; }
@media (max-width: 768px) {
  table { min-width: 640px; }
}
</style>
