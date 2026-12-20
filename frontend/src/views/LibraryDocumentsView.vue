<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Link, Upload } from 'lucide-vue-next'
import {
  formatSize, importUrl, listDocuments, listGroups, retryDocument, retryDocuments,
  STATUS_OPTIONS, switchGroup, trashDocument, TYPE_OPTIONS, uploadDocuments,
  type DocumentGroup, type StudyDocument,
} from '../api/documents'
import {
  createFolder, deleteFolder, listFolders, listTags, moveFolder, organizeDocuments, renameFolder,
} from '../api/organization'
import { localTime } from '../api/settings'
import DocumentVersionGroup from '../components/DocumentVersionGroup.vue'
import FolderTree from '../components/FolderTree.vue'
import IngestionProgress from '../components/IngestionProgress.vue'
import TagFilter from '../components/TagFilter.vue'
import {
  flattenFolders, folderName, readScope, scopeLabel, writeScope, type FolderNode,
} from '../components/libraryScope'

type Action = '' | 'link' | 'create' | 'moveDocs' | 'tags' | 'filter' | 'folder'

const props = defineProps<{ libraryId: string; canEdit?: boolean }>()
const rows = ref<StudyDocument[]>([])
const groups = ref<DocumentGroup[]>([])
const deleteMode = ref<'keep' | 'trash'>('keep')
const switchingId = ref('')
const switchingGroup = ref('')
const versionNotice = ref('')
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
const dialogError = ref('')
const url = ref('')
const busy = ref(false)
const selected = ref<string[]>([])
const active = ref<Action>('')
const newFolderName = ref('')
const newFolderParent = ref('')
const moveTarget = ref('')
const tagDraft = ref('')
const draftStatus = ref('')
const draftKind = ref('')
const draftTitle = ref('')
const draftTags = ref<string[]>([])
const folderNameDraft = ref('')
const folderParent = ref('')
const treeOpen = ref(true)
const narrow = ref(false)
const file = ref<HTMLInputElement>()
const panel = ref<HTMLDialogElement>()
let timer = 0
let requestId = 0
const flatFolders = computed(() => flattenFolders(folders.value))
const currentFolder = computed(() => flatFolders.value.find(item => item.id === selectedFolder.value))
const scopeText = computed(() => {
  const name = selectedFolder.value === 'uncategorized'
    ? '未分类'
    : folderName(folders.value, selectedFolder.value)
  return scopeLabel(name, selectedTags.value)
})
const dialogLabel = computed(() => ({
  link: '导入链接',
  create: '新建文件夹',
  moveDocs: '移动文档',
  tags: '打标签',
  filter: '筛选',
  folder: '整理文件夹',
  '': '操作',
}[active.value]))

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
  const [tree, tags] = await Promise.all([
    listFolders(props.libraryId),
    listTags(props.libraryId),
  ])
  folders.value = tree.folders
  uncategorizedCount.value = tree.uncategorized_count
  suggestions.value = tags
}

async function load() {
  const current = ++requestId
  try {
    const [next, grouped] = await Promise.all([
      listDocuments(props.libraryId, {
        status: status.value, type: kind.value, title: title.value.trim(),
        folder: selectedFolder.value, tags: [...selectedTags.value],
      }),
      listGroups(props.libraryId),
    ])
    if (current !== requestId) return
    rows.value = next
    groups.value = grouped
    if (switchingId.value) {
      const group = grouped.find(item => item.id === switchingGroup.value)
      const target = group?.versions.find(item => item.id === switchingId.value)
      if (group?.current_id === switchingId.value) {
        versionNotice.value = '已切换到当前检索版'
        switchingId.value = ''
      } else if (target?.status === 'failed') {
        versionNotice.value = '切换失败，仍使用当前检索版'
        switchingId.value = ''
      }
    }
    error.value = ''
  } catch (failure) {
    if (current !== requestId) return
    error.value = (failure as Error).message
  }
}

async function runOrganize(action: () => Promise<unknown>) {
  organizeError.value = ''
  dialogError.value = ''
  try {
    await action()
    await refreshTree()
    await load()
    closeDialog()
  } catch (failure) {
    const message = (failure as Error).message
    if (panel.value?.open) dialogError.value = message
    else organizeError.value = message
  }
}

function closeDialog() {
  if (panel.value?.open) panel.value.close()
  active.value = ''
  dialogError.value = ''
}

function addTag(tag: string) {
  const current = tagDraft.value.split(/\s+/).filter(Boolean)
  if (!current.includes(tag)) tagDraft.value = [...current, tag].join(' ')
}

async function openDialog(action: Action) {
  dialogError.value = ''
  if (action === 'link') url.value = ''
  if (action === 'create') {
    newFolderName.value = ''
    newFolderParent.value = currentFolder.value?.id || ''
  }
  if (action === 'moveDocs') moveTarget.value = ''
  if (action === 'tags') tagDraft.value = ''
  if (action === 'filter') {
    draftStatus.value = status.value
    draftKind.value = kind.value
    draftTitle.value = title.value
    draftTags.value = [...selectedTags.value]
  }
  if (action === 'folder' && currentFolder.value) {
    folderNameDraft.value = currentFolder.value.name
    folderParent.value = currentFolder.value.parent_id || ''
    deleteMode.value = 'keep'
  }
  active.value = action
  await nextTick()
  panel.value?.showModal()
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
    closeDialog()
  } catch (failure) {
    dialogError.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function createNamedFolder() {
  const name = newFolderName.value.trim()
  if (!name) {
    dialogError.value = '请填写文件夹名称'
    return
  }
  void runOrganize(() => createFolder({
    kb_id: props.libraryId,
    name,
    parent_id: newFolderParent.value || null,
  }))
}

function moveSelectedDocuments() {
  if (!selected.value.length) {
    dialogError.value = '请先在列表中勾选文档'
    return
  }
  void runOrganize(() => organizeDocuments({
    document_ids: selected.value,
    folder_id: moveTarget.value || 'uncategorized',
  }))
}

function tagSelectedDocuments() {
  if (!selected.value.length) {
    dialogError.value = '请先在列表中勾选文档'
    return
  }
  const tags = tagDraft.value.split(/\s+/).map(item => item.trim()).filter(Boolean)
  if (!tags.length) {
    dialogError.value = '请填写标签'
    return
  }
  void runOrganize(() => organizeDocuments({ document_ids: selected.value, tags }))
}

function applyFilter() {
  status.value = draftStatus.value
  kind.value = draftKind.value
  title.value = draftTitle.value
  selectedTags.value = [...draftTags.value]
  closeDialog()
}

function renameCurrent() {
  if (!currentFolder.value) return
  const name = folderNameDraft.value.trim()
  if (!name) {
    dialogError.value = '请填写文件夹名称'
    return
  }
  void runOrganize(() => renameFolder(currentFolder.value!.id, name))
}

function moveCurrent() {
  if (!currentFolder.value) return
  void runOrganize(() => moveFolder(currentFolder.value!.id, folderParent.value || null))
}

function deleteCurrent() {
  if (!currentFolder.value) return
  const mode = deleteMode.value
  void runOrganize(() => deleteFolder(currentFolder.value!.id, mode))
}

function groupOf(id: string) {
  return groups.value.find(group => group.current_id === id || group.versions.some(item => item.id === id))
}

async function activateVersion(groupId: string, documentId: string) {
  switchingGroup.value = groupId
  switchingId.value = documentId
  versionNotice.value = '正在切换'
  try {
    await switchGroup(groupId, documentId)
    await load()
  } catch (failure) {
    versionNotice.value = (failure as Error).message || '切换失败，仍使用当前检索版'
    switchingId.value = ''
  }
}

async function trash(item: StudyDocument) {
  try {
    await trashDocument(item.id)
    notice.value = '已移入回收站'
    await load()
    await refreshTree()
  } catch (failure) {
    error.value = (failure as Error).message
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
    const rowPending = rows.value.some(item => !terminal.has(item.status))
    const versionPending = groups.value.some(group => group.versions.some(
      item => !terminal.has(item.status) || item.pending,
    ))
    if (rowPending || versionPending || switchingId.value) load()
  }, 600)
})
onBeforeUnmount(() => {
  window.clearTimeout(timer)
  window.clearInterval(poll)
  window.removeEventListener('resize', measure)
})
watch(() => props.libraryId, () => {
  applyScope()
  closeDialog()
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
          @move="(id, parentId) => runOrganize(() => moveFolder(id, parentId))"
        />
      </div>
    </div>
    <div class="doc-main">
      <div class="doc-toolbar">
        <div>
          <h2>文档</h2>
          <p class="picked">已选 {{ selected.length }} 份</p>
        </div>
        <div class="actions">
          <button type="button" class="doc-primary" :disabled="busy" @click="file?.click()">
            <Upload />上传文件
          </button>
          <button type="button" @click="openDialog('link')"><Link />导入链接</button>
          <button v-if="canEdit" type="button" @click="openDialog('create')">新建文件夹</button>
          <button type="button" @click="openDialog('moveDocs')">移动文档</button>
          <button type="button" @click="openDialog('tags')">打标签</button>
          <button v-if="canEdit && currentFolder" type="button" @click="openDialog('folder')">整理文件夹</button>
          <button type="button" @click="openDialog('filter')">筛选</button>
          <button type="button" @click="retryBatch">批量重试</button>
        </div>
      </div>
      <input ref="file" type="file" multiple aria-label="选择文件" @change="sendFiles(($event.target as HTMLInputElement).files)" />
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
                <td class="doc-name">
                  <RouterLink class="doc-title-link" :to="'/documents/' + item.id + '/preview'">{{ item.title }}</RouterLink>
                  <div class="doc-actions">
                    <RouterLink :to="'/explain?document_id=' + item.id + '&target=document'">整篇讲解</RouterLink>
                    <button v-if="canEdit || item.visibility === 'personal'" type="button" @click="trash(item)">移入回收站</button>
                  </div>
                  <DocumentVersionGroup
                    v-if="groupOf(item.id)"
                    :title="item.title"
                    :versions="groupOf(item.id)!.versions"
                    :usage-bytes="groupOf(item.id)!.usage_bytes"
                    :busy="Boolean(switchingId)"
                    :notice="switchingGroup === groupOf(item.id)!.id ? versionNotice : ''"
                    @switch="activateVersion(groupOf(item.id)!.id, $event)"
                  />
                </td>
                <td class="nowrap"><span class="type-chip">{{ item.doc_type.toUpperCase() }}</span></td>
                <td class="nowrap">{{ formatSize(item.size_bytes) }}</td>
                <td class="status-cell">
                  <IngestionProgress :id="item.id" :status="item.status" @done="load" />
                  <span v-if="item.warning" class="warning-text">{{ item.warning }}</span>
                </td>
                <td class="nowrap time-cell"><time :datetime="item.updated_at || item.created_at">{{ localTime(item.updated_at || item.created_at).slice(0, 16) }}</time></td>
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

    <dialog ref="panel" class="action-dialog" :aria-label="dialogLabel" @close="active = ''">
      <form @submit.prevent>
        <h2>{{ dialogLabel }}</h2>
        <p v-if="dialogError" role="alert">{{ dialogError }}</p>
        <template v-if="active === 'link'">
          <label>网页地址
            <input v-model="url" type="url" placeholder="https://example.com/article" />
          </label>
          <footer>
            <button type="button" @click="closeDialog">取消</button>
            <button type="button" class="doc-primary" :disabled="busy || !url.trim()" @click="submitUrl">开始导入</button>
          </footer>
        </template>
        <template v-else-if="active === 'create'">
          <label>文件夹名称
            <input v-model="newFolderName" maxlength="40" />
          </label>
          <label>放在
            <select v-model="newFolderParent">
              <option value="">最上层</option>
              <option v-for="item in flatFolders" :key="item.id" :value="item.id">{{ item.name }}</option>
            </select>
          </label>
          <footer>
            <button type="button" @click="closeDialog">取消</button>
            <button type="button" class="doc-primary" @click="createNamedFolder">创建</button>
          </footer>
        </template>
        <template v-else-if="active === 'moveDocs'">
          <p v-if="!selected.length">请先在列表中勾选要移动的文档。</p>
          <label v-else>移动到
            <select v-model="moveTarget">
              <option value="">未分类</option>
              <option v-for="item in flatFolders" :key="item.id" :value="item.id">{{ item.name }}</option>
            </select>
          </label>
          <footer>
            <button type="button" @click="closeDialog">取消</button>
            <button type="button" class="doc-primary" :disabled="!selected.length" @click="moveSelectedDocuments">确认移动</button>
          </footer>
        </template>
        <template v-else-if="active === 'tags'">
          <p v-if="!selected.length">请先在列表中勾选要打标签的文档。</p>
          <template v-else>
            <label>标签
              <input v-model="tagDraft" placeholder="多个标签用空格分隔" />
            </label>
            <div v-if="suggestions.length" class="chips">
              <button v-for="tag in suggestions" :key="tag" type="button" @click="addTag(tag)">{{ tag }}</button>
            </div>
          </template>
          <footer>
            <button type="button" @click="closeDialog">取消</button>
            <button type="button" class="doc-primary" :disabled="!selected.length" @click="tagSelectedDocuments">确认打标签</button>
          </footer>
        </template>
        <template v-else-if="active === 'filter'">
          <label>状态
            <select v-model="draftStatus">
              <option v-for="[value, label] in STATUS_OPTIONS" :key="value" :value="value">{{ label }}</option>
            </select>
          </label>
          <label>类型
            <select v-model="draftKind">
              <option v-for="[value, label] in TYPE_OPTIONS" :key="value" :value="value">{{ label }}</option>
            </select>
          </label>
          <label>搜索标题
            <input v-model="draftTitle" type="search" placeholder="按标题搜索" />
          </label>
          <TagFilter v-model:selected="draftTags" :suggestions="suggestions" />
          <footer>
            <button type="button" @click="closeDialog">取消</button>
            <button type="button" class="doc-primary" @click="applyFilter">应用筛选</button>
          </footer>
        </template>
        <template v-else-if="active === 'folder' && currentFolder">
          <label>新名称
            <input v-model="folderNameDraft" maxlength="40" />
          </label>
          <button type="button" @click="renameCurrent">保存名称</button>
          <label>移动到
            <select v-model="folderParent">
              <option value="">最上层</option>
              <option v-for="item in flatFolders" :key="item.id" :value="item.id">{{ item.name }}</option>
            </select>
          </label>
          <button type="button" @click="moveCurrent">移动到这里</button>
          <fieldset>
            <legend>删除文件夹</legend>
            <label><input v-model="deleteMode" type="radio" name="folder-delete" value="keep" />保留子项，移到上一级</label>
            <label><input v-model="deleteMode" type="radio" name="folder-delete" value="trash" />连同子项移入回收站</label>
            <button type="button" @click="deleteCurrent">确认删除</button>
          </fieldset>
          <footer>
            <button type="button" @click="closeDialog">关闭</button>
          </footer>
        </template>
      </form>
    </dialog>
  </section>
</template>

<style scoped>
.library-docs { text-align: left; width: 100%; display: grid; grid-template-columns: minmax(190px, 240px) minmax(0, 1fr); gap: 16px; align-items: start; }
.folder-pane, .doc-main, .tree-body, .actions { min-width: 0; }
.folder-pane {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 12px;
  box-shadow: 0 1px 2px var(--shadow);
}
.tree-body { display: grid; gap: 10px; }
.scope, .picked { margin: 0; color: var(--subtle); overflow-wrap: anywhere; }
.scope { font-size: 12px; line-height: 1.6; }
.picked { font-size: 13px; }
.tree-toggle { display: none; }
.library-docs.narrow { grid-template-columns: 1fr; }
.library-docs.narrow .tree-toggle { display: inline-flex; }
.doc-toolbar, .actions, .failure { display: flex; align-items: center; gap: 8px; }
.doc-toolbar { justify-content: space-between; align-items: flex-start; gap: 12px; }
.doc-toolbar h2 { font-size: 19px; margin: 0; }
.actions { flex-wrap: wrap; justify-content: flex-end; }
.actions button, .action-dialog button {
  border: 1px solid var(--line); background: var(--surface); border-radius: 8px; padding: 7px 11px;
  font-size: 13px; color: var(--text);
}
.actions button:not(:disabled):hover, .action-dialog button:not(:disabled):hover {
  background: var(--action-soft); border-color: var(--chip-line); color: var(--action);
}
.doc-primary, .actions .doc-primary:not(:disabled):hover {
  background: var(--action); color: var(--on-action); border-color: var(--action); border-radius: 8px;
  padding: 8px 13px; font-weight: 600;
}
.doc-primary:not(:disabled):hover { background: var(--action-hover) !important; color: var(--on-action) !important; }
.doc-primary:disabled { opacity: .6; }
input[type=file] { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
.doc-scroll {
  overflow-x: auto; max-width: 100%; margin-top: 14px; background: var(--surface);
  border: 1px solid var(--line); border-radius: 14px; box-shadow: 0 1px 2px var(--shadow);
}
table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
th, td { text-align: left; padding: 11px 10px; border-bottom: 1px solid var(--line-soft); vertical-align: top; }
th {
  color: var(--text-muted); font-weight: 600; font-size: 12px; background: var(--surface-muted);
  border-bottom-color: var(--line); white-space: nowrap;
}
tbody tr:last-child td { border-bottom: 0; }
tbody tr:hover { background: var(--surface-muted); }
.nowrap { white-space: nowrap; }
.doc-name { overflow-wrap: anywhere; min-width: 13em; line-height: 1.6; }
.doc-title-link { color: var(--action); font-weight: 600; font-size: 14px; }
.doc-title-link:hover { text-decoration: underline; }
.doc-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; margin-top: 4px; }
.doc-actions a, .doc-actions button { padding: 0; font-size: 12px; }
.doc-actions a { color: var(--action); }
.doc-actions button { color: var(--danger); background: transparent; border: 0; }
.doc-actions button:hover { background: transparent; color: var(--danger); text-decoration: underline; }
.type-chip {
  display: inline-flex; align-items: center; padding: 2px 7px; border-radius: 999px;
  background: var(--action-soft); color: var(--action); font-size: 11px; font-weight: 600; letter-spacing: .02em;
}
.status-cell { min-width: 130px; }
.time-cell { color: var(--text-muted); font-size: 12.5px; }
.warning-text { display: block; margin-top: 4px; color: var(--warning); font-size: 12px; }
.failure { color: var(--danger); }
.failure button { border: 1px solid var(--danger-line); background: var(--danger-bg); color: var(--danger); border-radius: 7px; padding: 3px 9px; font-size: 12px; }
.action-dialog {
  width: min(460px, calc(100% - 32px)); padding: 26px; border: none; border-radius: 16px;
  color: inherit; background: var(--surface); box-shadow: 0 24px 80px var(--shadow);
}
.action-dialog::backdrop { background: var(--overlay); }
.action-dialog h2 { font-size: 18px; margin-bottom: 8px; }
.action-dialog form { display: grid; gap: 12px; }
.action-dialog label { display: grid; gap: 6px; font-size: 13px; color: var(--subtle); }
.action-dialog input, .action-dialog select {
  height: 36px; border: 1px solid var(--line-strong); border-radius: 8px; padding: 0 10px; font: inherit; color: var(--text); background: var(--surface);
}
.action-dialog fieldset { border: 1px solid var(--line); border-radius: 8px; display: grid; gap: 8px; padding: 8px; }
.action-dialog footer, .chips { display: flex; justify-content: flex-end; gap: 8px; }
.chips { flex-wrap: wrap; justify-content: flex-start; }
.chips button { border-radius: 999px; }
@media (max-width: 768px) {
  table { min-width: 920px; }
  .doc-toolbar { flex-direction: column; }
  .actions { justify-content: flex-start; }
  .folder-pane { padding: 10px; }
}
</style>
