<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Link, Upload } from 'lucide-vue-next'
import {
  formatSize, importUrl, listDocuments, retryDocument, retryDocuments,
  STATUS_OPTIONS, TYPE_OPTIONS, uploadDocuments, type StudyDocument,
} from '../api/documents'
import { localTime } from '../api/settings'
import IngestionProgress from '../components/IngestionProgress.vue'

const props = defineProps<{ libraryId: string }>()
const rows = ref<StudyDocument[]>([])
const status = ref('')
const kind = ref('')
const title = ref('')
const notice = ref('')
const error = ref('')
const url = ref('')
const busy = ref(false)
const selected = ref<string[]>([])
const file = ref<HTMLInputElement>()
let timer = 0

async function load() {
  try {
    rows.value = await listDocuments(props.libraryId, {
      status: status.value, type: kind.value, title: title.value.trim(),
    })
    error.value = ''
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

async function sendFiles(list: FileList | null) {
  if (!list?.length || busy.value) return
  busy.value = true
  notice.value = ''
  try {
    const result = await uploadDocuments(props.libraryId, [...list])
    notice.value = result.message === 'ok' ? '已开始导入' : result.message
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
    if (file.value) file.value.value = ''
  }
}

async function submitUrl() {
  if (!url.value.trim() || busy.value) return
  busy.value = true
  try {
    const result = await importUrl(props.libraryId, url.value.trim())
    notice.value = result.message === 'ok' ? '已开始导入链接' : result.message
    url.value = ''
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function retry(item: StudyDocument) {
  await retryDocument(item.id)
  await load()
}

async function retryBatch() {
  const ids = selected.value.length
    ? selected.value
    : rows.value.filter(item => item.status === 'failed').map(item => item.id)
  if (!ids.length) {
    notice.value = '没有需要重试的文档'
    return
  }
  await retryDocuments(props.libraryId, ids)
  selected.value = []
  await load()
}

function toggle(id: string) {
  selected.value = selected.value.includes(id)
    ? selected.value.filter(item => item !== id)
    : [...selected.value, id]
}

const terminal = new Set(['indexed', 'indexed_partial', 'failed'])
let poll = 0
onMounted(() => {
  load()
  poll = window.setInterval(() => {
    if (rows.value.some(item => !terminal.has(item.status))) load()
  }, 600)
})
onBeforeUnmount(() => {
  window.clearTimeout(timer)
  window.clearInterval(poll)
})
watch(() => props.libraryId, load)
watch([status, kind, title], () => {
  window.clearTimeout(timer)
  timer = window.setTimeout(load, 200)
})
</script>

<template>
  <section class="library-docs">
    <div class="doc-toolbar">
      <h2>文档</h2>
      <button type="button" class="doc-primary" :disabled="busy" @click="file?.click()">
        <Upload />上传文件
      </button>
      <input ref="file" type="file" multiple aria-label="选择文件" @change="sendFiles(($event.target as HTMLInputElement).files)" />
    </div>
    <form class="url-import" @submit.prevent="submitUrl">
      <label>链接入库
        <input v-model="url" type="url" placeholder="https://example.com/article" />
      </label>
      <button class="doc-primary" :disabled="busy || !url.trim()"><Link />链接入库</button>
    </form>
    <div class="doc-filters">
      <label>状态
        <select v-model="status">
          <option v-for="[value, label] in STATUS_OPTIONS" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <label>类型
        <select v-model="kind">
          <option v-for="[value, label] in TYPE_OPTIONS" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <label>搜索标题
        <input v-model="title" type="search" placeholder="按标题搜索" />
      </label>
      <button type="button" @click="retryBatch">批量重试</button>
    </div>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="doc-scroll">
      <table>
        <thead>
          <tr><th></th><th>名称</th><th>类型</th><th>大小</th><th>状态</th><th>更新时间</th></tr>
        </thead>
        <tbody>
          <template v-for="item in rows" :key="item.id">
            <tr>
              <td><input type="checkbox" :checked="selected.includes(item.id)" :aria-label="'选择 ' + item.title" @change="toggle(item.id)" /></td>
              <td class="doc-name"><RouterLink :to="'/documents/' + item.id + '/preview'">{{ item.title }}</RouterLink></td>
              <td>{{ item.doc_type.toUpperCase() }}</td>
              <td>{{ formatSize(item.size_bytes) }}</td>
              <td>
                <IngestionProgress :id="item.id" :status="item.status" @done="load" />
                <span v-if="item.warning">{{ item.warning }}</span>
              </td>
              <td><time :datetime="item.updated_at || item.created_at">{{ localTime(item.updated_at || item.created_at).slice(0, 16) }}</time></td>
            </tr>
            <tr v-if="item.error">
              <td></td>
              <td colspan="5" class="failure">失败原因：{{ item.error }}
                <button type="button" @click="retry(item)">重试</button>
              </td>
            </tr>
          </template>
          <tr v-if="!rows.length"><td colspan="6">还没有文档</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.library-docs { text-align: left; width: 100%; }
.doc-toolbar, .doc-filters, .url-import, .doc-primary, .failure { display: flex; align-items: center; gap: 10px; }
.doc-toolbar { justify-content: space-between; }
.doc-toolbar h2 { font-size: 19px; }
.doc-filters, .url-import { flex-wrap: wrap; margin-top: 14px; }
.doc-filters label, .url-import label { display: grid; gap: 6px; font-size: 13px; color: var(--subtle); }
.doc-filters input, .doc-filters select, .url-import input {
  height: 36px; border: 1px solid #cbd6e6; border-radius: 8px; padding: 0 10px; font: inherit; color: #162745; background: white;
}
.url-import input { min-width: min(360px, 100%); }
.doc-primary { background: var(--action); color: white; border-radius: 8px; padding: 8px 12px; }
.doc-primary:disabled { opacity: .6; }
input[type=file] { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
.doc-scroll { overflow-x: auto; max-width: 100%; margin-top: 16px; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
th { color: var(--subtle); font-weight: 600; }
.doc-name { overflow-wrap: anywhere; min-width: 12em; }
.doc-name a { color: var(--action); font-weight: 600; }
.failure { color: #a43117; }
@media (max-width: 768px) {
  table { min-width: 920px; }
}
</style>
