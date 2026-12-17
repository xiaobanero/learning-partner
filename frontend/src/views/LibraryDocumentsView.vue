<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Link, Upload } from 'lucide-vue-next'
import {
  formatSize, importUrl, listDocuments, retryDocument, retryDocuments,
  STATUS_OPTIONS, TYPE_OPTIONS, uploadDocuments, type StudyDocument,
} from '../api/documents'
import {
  createFolder, deleteFolder, listFolders, listTags, moveFolder, organizeDocuments, renameFolder,
} from '../api/organization'
import { localTime } from '../api/settings'
import FolderTree from '../components/FolderTree.vue'
import IngestionProgress from '../components/IngestionProgress.vue'
import TagFilter from '../components/TagFilter.vue'
import {
  flattenFolders, folderName, readScope, scopeLabel, writeScope, type FolderNode,
} from '../components/libraryScope'

const props = defineProps<{ libraryId: string; canEdit?: boolean }>()
const rows = ref<StudyDocument[]>([])
const folders = ref<FolderNode[]>([])
const uncategorizedCount = ref(0)
const suggestions = ref<string[]>([])
const selectedFolder = ref('')
const selectedTags = ref<string[]>([])
const status = ref('')
const kind = ref('')
const title = ref('')
const notice = ref('')
const error = ref('')
const organizeError = ref('')
const url = ref('')
const busy = ref(false)
const selected = ref<string[]>([])
const batchFolder = ref('')
const batchTags = ref('')
const treeOpen = ref(true)
const narrow = ref(false)
const file = ref<HTMLInputElement>()
let timer = 0
let requestId = 0
const flatFolders = computed(() => flattenFolders(folders.value))
const scopeText = computed(() => {
  const name = selectedFolder.value === 'uncategorized'
    ? '未分类'
    : folderName(folders.value, selectedFolder.value)
  return scopeLabel(name, selectedTags.value)
})

function browserStorage() {
  return typeof localStorage === 'undefined' ? null : localStorage
}

function applyScope() {
  const storage = browserStorage()
  const scope = storage ? readScope(storage, props.libraryId) : { folderId: '', tags: [] }
  selectedFolder.value = scope.folderId
  selectedTags.value = [...scope.tags]
}

function remember() {
  const storage = browserStorage()
  if (!storage) return
  writeScope(storage, props.libraryId, {
    folderId: selectedFolder.value, tags: [...selectedTags.value],
  })
}

function measure() {
  if (typeof window === 'undefined') return
  const next = window.innerWidth <= 768
  if (next && !narrow.value) treeOpen.value = false
  narrow.value = next
}

async function refreshTree() {
  const tree = await listFolders(props.libraryId)
  folders.value = tree.folders
  uncategorizedCount.value = tree.uncategorized_count
  suggestions.value = await listTags(props.libraryId)
}

async function load() {
  const current = ++requestId
  try {
    const next = await listDocuments(props.libraryId, {
      status: status.value, type: kind.value, title: title.value.trim(),
      folder: selectedFolder.value, tags: [...selectedTags.value],
    })
    if (current !== requestId) return
    rows.value = next
    error.value = ''
  } catch (failure) {
    if (current !== requestId) return
    error.value = (failure as Error).message
  }
}

async function removeFolder(id: string) {
  await deleteFolder(id)
  if (selectedFolder.value === id) selectedFolder.value = ''
}

async function runOrganize(action: () => Promise<unknown>) {
  organizeError.value = ''
  try {
    await action()
    await refreshTree()
    await load()
  } catch (failure) {
    organizeError.value = (failure as Error).message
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
  measure()
  window.addEventListener('resize', measure)
  applyScope()
  void refreshTree().catch(failure => { organizeError.value = (failure as Error).message })
  void load()
  poll = window.setInterval(() => {
    if (rows.value.some(item => !terminal.has(item.status))) load()
  }, 600)
})
onBeforeUnmount(() => {
  window.clearTimeout(timer)
  window.clearInterval(poll)
  window.removeEventListener('resize', measure)
})
watch(() => props.libraryId, () => {
  applyScope()
  void refreshTree().catch(failure => { organizeError.value = (failure as Error).message })
  void load()
})
watch([selectedFolder, selectedTags], () => {
  remember()
  void load()
}, { deep: true })
watch([status, kind, title], () => {
  window.clearTimeout(timer)
  timer = window.setTimeout(load, 200)
})
</script>

<template>
  <section class="library-docs" :class="{ narrow }">
    <div class="folder-pane">
      <button type="button" class="tree-toggle" @click="treeOpen = !treeOpen">目录</button>
      <div v-show="!narrow || treeOpen" class="tree-body">
        <p class="scope">{{ scopeText }}</p>
        <p v-if="organizeError" role="alert">{{ organizeError }}</p>
        <FolderTree
          :folders="folders"
          :selected="selectedFolder"
          :can-edit="Boolean(canEdit)"
          :uncategorized-count="uncategorizedCount"
          @select="selectedFolder = $event"
          @create="(name, parentId) => runOrganize(() => createFolder({ kb_id: libraryId, name, parent_id: parentId }))"
          @rename="(id, name) => runOrganize(() => renameFolder(id, name))"
          @move="(id, parentId) => runOrganize(() => moveFolder(id, parentId))"
          @remove="id => runOrganize(() => removeFolder(id))"
        />
        <TagFilter v-model:selected="selectedTags" :suggestions="suggestions" />
      </div>
    </div>
    <div class="doc-main">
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
      <label>批量移动到
        <select v-model="batchFolder">
          <option value="">未分类</option>
          <option v-for="item in flatFolders" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
      </label>
      <button type="button" @click="runOrganize(() => organizeDocuments({
        document_ids: selected, folder_id: batchFolder || 'uncategorized',
      }))">批量移动</button>
      <label>批量标签
        <input v-model="batchTags" placeholder="用空格分隔" />
      </label>
      <button type="button" @click="runOrganize(() => organizeDocuments({
        document_ids: selected,
        tags: batchTags.split(/\s+/).map(item => item.trim()).filter(Boolean),
      }))">批量打标签</button>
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
    </div>
  </section>
</template>

<style scoped>
.library-docs { text-align: left; width: 100%; display: grid; grid-template-columns: minmax(180px, 260px) minmax(0, 1fr); gap: 16px; align-items: start; }
.folder-pane, .doc-main, .tree-body { min-width: 0; }
.tree-body { display: grid; gap: 10px; }
.scope { margin: 0; color: var(--subtle); overflow-wrap: anywhere; }
.tree-toggle { display: none; }
.library-docs.narrow { grid-template-columns: 1fr; }
.library-docs.narrow .tree-toggle { display: inline-flex; }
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
