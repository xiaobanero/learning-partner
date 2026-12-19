<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useLibraries } from '../stores/libraries'
import { listDocuments } from '../api/documents'
import { listFolders } from '../api/organization'
import {
  deleteMindmap, downloadMindmapExport, generateMindmap, importMindmap, listMindmaps,
  readMindmap, renameMindmapNode, updateMindmap,
} from '../api/mindmap'
import MindmapTree from '../components/MindmapTree.vue'
import {
  findNode, nodeSourceHref, parseImportJson, writebackState,
  type MindmapData, type MindmapSummary, type WritebackState,
} from '../components/mindmapTree'

interface DocumentOption {
  id: string
  title: string
  doc_type: string
  status?: string
}

interface FolderOption {
  id: string
  name: string
}

interface RenameForm {
  nodeId: string
  oldName: string
  name: string
  writeBack: boolean
  step: 'edit' | 'confirm'
  state: WritebackState
  baseVersion?: number
}

const libraries = useLibraries()
const mode = ref<'single' | 'multi'>('single')
const kbId = ref('')
const documents = ref<DocumentOption[]>([])
const documentId = ref('')
const multiScope = ref<'all' | 'selected'>('all')
const multiIds = ref<string[]>([])
const folderId = ref('')
const tagsInput = ref('')
const folderOptions = ref<FolderOption[]>([])
const maps = ref<MindmapSummary[]>([])
const current = ref<MindmapData>()
const selectedId = ref('')
const error = ref('')
const notice = ref('')
const writebackStatus = ref('')
const busy = ref(false)
const editingMapId = ref('')
const editingMapTitle = ref('')
const treeRef = ref<InstanceType<typeof MindmapTree>>()
const renameDialog = ref<HTMLDialogElement>()
const renameInput = ref<HTMLInputElement>()
const confirmButton = ref<HTMLButtonElement>()
const importInput = ref<HTMLInputElement>()
const renameError = ref('')
const renameForm = ref<RenameForm>({
  nodeId: '', oldName: '', name: '', writeBack: false, step: 'edit',
  state: { mode: 'point', canCheckbox: false, hint: '该节点无对应原文标题' },
})

const selectedNode = computed(() => current.value ? findNode(current.value.tree, selectedId.value) : null)
const selectedState = computed(() => selectedNode.value ? writebackState(selectedNode.value) : null)
const sourceHref = computed(() => nodeSourceHref(selectedNode.value?.ref))

function flattenFolders(nodes: { id: string; name: string; children?: unknown[] }[], out: FolderOption[] = []) {
  for (const node of nodes) {
    out.push({ id: node.id, name: node.name })
    const children = (node.children || []) as { id: string; name: string; children?: unknown[] }[]
    if (children.length) flattenFolders(children, out)
  }
  return out
}

async function loadDocuments() {
  if (!kbId.value) {
    documents.value = []
    folderOptions.value = []
    return
  }
  try {
    const rows = await listDocuments(kbId.value, {})
    documents.value = rows.map(row => ({
      id: row.id, title: row.title, doc_type: row.doc_type, status: row.status,
    }))
    if (documentId.value && !documents.value.some(doc => doc.id === documentId.value)) documentId.value = ''
  } catch {
    documents.value = []
  }
  try {
    const payload = await listFolders(kbId.value)
    folderOptions.value = flattenFolders((payload.folders || []) as { id: string; name: string; children?: unknown[] }[])
  } catch {
    folderOptions.value = []
  }
}

async function loadMaps() {
  try {
    maps.value = await listMindmaps(kbId.value || undefined)
  } catch {
    maps.value = []
  }
}

async function generate() {
  if (!kbId.value) {
    error.value = '请选择知识库'
    return
  }
  error.value = ''
  notice.value = ''
  writebackStatus.value = ''
  busy.value = true
  try {
    const body: Record<string, unknown> = { mode: mode.value }
    if (mode.value === 'single') {
      if (!documentId.value) throw new Error('请选择文档')
      body.document_id = documentId.value
    } else {
      body.kb_id = kbId.value
      if (multiScope.value === 'selected') {
        if (multiIds.value.length < 2) throw new Error('请选择至少两份资料')
        body.document_ids = multiIds.value
      } else {
        if (folderId.value) body.folder_id = folderId.value
        const tags = tagsInput.value.split(/[,，\s]+/).filter(Boolean)
        if (tags.length) body.tags = tags
      }
    }
    current.value = await generateMindmap(body)
    selectedId.value = current.value.tree.id
    notice.value = '已生成并保存导图'
    await loadMaps()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function openMap(id: string) {
  error.value = ''
  notice.value = ''
  writebackStatus.value = ''
  try {
    current.value = await readMindmap(id)
    selectedId.value = current.value.tree.id
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

async function saveCurrent() {
  if (!current.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    current.value = await updateMindmap(current.value.id, { tree: current.value.tree })
    notice.value = '已保存导图'
    await loadMaps()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function startMapRename(item: MindmapSummary) {
  editingMapId.value = item.id
  editingMapTitle.value = item.title
}

async function saveMapRename(item: MindmapSummary) {
  const title = editingMapTitle.value.trim()
  if (!title) {
    error.value = '请填写导图标题'
    return
  }
  error.value = ''
  try {
    const updated = await updateMindmap(item.id, { title })
    maps.value = maps.value.map(map => map.id === item.id
      ? { ...map, title: updated.title, updated_at: updated.updated_at || map.updated_at }
      : map)
    if (current.value?.id === item.id) current.value = { ...current.value, title: updated.title }
    editingMapId.value = ''
    notice.value = '已重命名导图'
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

async function removeMap(item: MindmapSummary) {
  error.value = ''
  try {
    await deleteMindmap(item.id)
    if (current.value?.id === item.id) {
      current.value = undefined
      selectedId.value = ''
      writebackStatus.value = ''
    }
    await loadMaps()
    notice.value = '已删除导图'
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

function openRename(nodeId: string) {
  if (!current.value) return
  const node = findNode(current.value.tree, nodeId)
  if (!node) return
  selectedId.value = nodeId
  renameError.value = ''
  const state = writebackState(node)
  renameForm.value = {
    nodeId,
    oldName: node.name,
    name: node.name,
    writeBack: false,
    step: 'edit',
    state,
    baseVersion: node.ref?.version,
  }
  renameDialog.value?.showModal()
  void nextTick(() => renameInput.value?.focus())
}

function closeRename() {
  renameDialog.value?.close()
  renameForm.value = { ...renameForm.value, step: 'edit' }
}

async function submitRename() {
  if (!current.value || busy.value) return
  const form = renameForm.value
  const name = form.name.trim()
  if (!name) {
    renameError.value = '请填写节点名称'
    return
  }
  if (form.step === 'edit' && form.writeBack) {
    form.step = 'confirm'
    await nextTick()
    confirmButton.value?.focus()
    return
  }
  busy.value = true
  renameError.value = ''
  try {
    const payload: { node_id: string; name: string; write_back: boolean; base_version?: number } = {
      node_id: form.nodeId, name, write_back: form.writeBack,
    }
    if (form.writeBack) {
      if (typeof form.baseVersion !== 'number') throw new Error('缺少原文版本，请重新打开节点')
      payload.base_version = form.baseVersion
    }
    const updated = await renameMindmapNode(current.value.id, payload)
    current.value = updated
    selectedId.value = form.nodeId
    writebackStatus.value = updated.write_back?.applied ? '待重新入库' : ''
    notice.value = updated.notice || '已保存改名'
    closeRename()
    await loadMaps()
  } catch (failure) {
    renameError.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function safeFilename() {
  const cleaned = (current.value?.title || 'mindmap').replace(/[\\/:*?"<>|]+/g, '_').trim()
  return (cleaned || 'mindmap').slice(0, 80)
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function dataUrlToBlob(dataUrl: string) {
  const [head, body] = dataUrl.split(',')
  const mime = /data:([^;]+)/.exec(head || '')?.[1] || 'application/octet-stream'
  const binary = atob(body || '')
  const bytes = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index)
  return new Blob([bytes], { type: mime })
}

async function recheckExport() {
  if (!current.value) return false
  await readMindmap(current.value.id)
  return true
}

async function exportPng() {
  if (!current.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await recheckExport()
    const url = await treeRef.value?.exportPng()
    if (!url) throw new Error('导图尚未渲染')
    downloadBlob(dataUrlToBlob(url), safeFilename() + '.png')
    notice.value = '已导出 PNG（2x）'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function exportSvg() {
  if (!current.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await recheckExport()
    const svg = await treeRef.value?.exportSvg()
    if (!svg) throw new Error('导图尚未渲染')
    downloadBlob(new Blob([svg], { type: 'image/svg+xml' }), safeFilename() + '.svg')
    notice.value = '已导出 SVG'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function exportJson() {
  if (!current.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { blob } = await downloadMindmapExport(current.value.id, 'json')
    downloadBlob(blob, safeFilename() + '.json')
    notice.value = '已导出 JSON'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function exportMarkdown() {
  if (!current.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { blob } = await downloadMindmapExport(current.value.id, 'markdown')
    downloadBlob(blob, safeFilename() + '.md')
    notice.value = '已导出 Markdown'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function pickImport() {
  importInput.value?.click()
}

async function onImportFile(event: Event) {
  const target = event.target as HTMLInputElement
  const file = target.files?.[0]
  target.value = ''
  if (!file) return
  error.value = ''
  notice.value = ''
  try {
    const text = await file.text()
    const parsed = parseImportJson(text)
    const kb = kbId.value || parsed.kb_id || ''
    if (!kb) throw new Error('请选择知识库')
    current.value = await importMindmap({ ...parsed, kb_id: kb })
    selectedId.value = current.value.tree.id
    writebackStatus.value = ''
    notice.value = '已导入导图'
    await loadMaps()
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

onMounted(async () => {
  try {
    await libraries.refresh()
  } catch {
    /* 库列表错误由 store 展示。 */
  }
  kbId.value = libraries.current?.id || libraries.items[0]?.id || ''
  await Promise.all([loadDocuments(), loadMaps()])
})

watch(kbId, () => {
  documentId.value = ''
  multiIds.value = []
  folderId.value = ''
  tagsInput.value = ''
  void loadDocuments()
  void loadMaps()
})
</script>

<template>
  <main class="mindmap-page">
    <header class="page-heading">
      <h1>思维导图</h1>
      <p>把文档和笔记整理为左右树状导图，查看来源、改名并导出。</p>
    </header>
    <div class="mindmap-tools" role="search">
      <label>知识库
        <select v-model="kbId" aria-label="知识库">
          <option value="">请选择</option>
          <option v-for="lib in libraries.items" :key="lib.id" :value="lib.id">{{ lib.name }}</option>
        </select>
      </label>
      <label>来源模式
        <select v-model="mode" aria-label="生成模式">
          <option value="single">单文件</option>
          <option value="multi">多文件</option>
        </select>
      </label>
      <template v-if="mode === 'single'">
        <label>选择文档
          <select v-model="documentId" aria-label="选择文档">
            <option value="">请选择</option>
            <option v-for="doc in documents" :key="doc.id" :value="doc.id">{{ doc.title }}</option>
          </select>
        </label>
      </template>
      <template v-else>
        <label>多文件范围
          <select v-model="multiScope" aria-label="多文件范围">
            <option value="all">整库或筛选</option>
            <option value="selected">指定文档</option>
          </select>
        </label>
        <template v-if="multiScope === 'all'">
          <label>目录（可选）
            <select v-model="folderId" aria-label="目录筛选">
              <option value="">整个知识库</option>
              <option v-for="folder in folderOptions" :key="folder.id" :value="folder.id">{{ folder.name }}</option>
            </select>
          </label>
          <label>标签（可选）<input v-model="tagsInput" aria-label="标签筛选" placeholder="多个标签用逗号分隔" /></label>
        </template>
        <fieldset v-else class="doc-picker" aria-label="选择多份文档">
          <legend>选择多份文档</legend>
          <label v-for="doc in documents" :key="doc.id">
            <input v-model="multiIds" type="checkbox" :value="doc.id" /> {{ doc.title }}
          </label>
        </fieldset>
      </template>
      <button type="button" :disabled="busy" @click="generate">生成</button>
      <button type="button" :disabled="!current || busy" @click="saveCurrent">保存</button>
      <button type="button" :disabled="!current || busy" @click="exportPng">导出 PNG</button>
      <button type="button" :disabled="!current || busy" @click="exportSvg">导出 SVG</button>
      <button type="button" :disabled="!current || busy" @click="exportJson">导出 JSON</button>
      <button type="button" :disabled="!current || busy" @click="exportMarkdown">导出 Markdown</button>
      <button type="button" @click="pickImport">导入 JSON</button>
      <input
        ref="importInput"
        class="file-input"
        type="file"
        accept="application/json,.json"
        aria-label="导入导图 JSON"
        @change="onImportFile"
      />
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="writebackStatus" role="status">
      资料状态：{{ writebackStatus }}，请在资料列表重新入库
    </p>
    <p v-if="busy">正在处理…</p>
    <p v-if="current" class="map-meta">
      当前导图：{{ current.title }} · {{ current.mode === 'single' ? '单文件' : '多文件' }}
      <template v-if="current.skill_id"> · {{ current.skill_id }} {{ current.skill_version }}</template>
    </p>
    <div v-if="current" class="mindmap-layout">
      <div class="mindmap-main">
        <MindmapTree
          ref="treeRef"
          :tree="current.tree"
          :selected="selectedId"
          @select="selectedId = $event"
          @rename="openRename"
        />
      </div>
      <div class="source-panel" role="complementary" aria-label="来源信息">
        <h2>节点来源</h2>
        <template v-if="selectedNode">
          <h3>{{ selectedNode.name }}</h3>
          <template v-if="selectedNode.ref">
            <p>来源：{{ selectedNode.ref.title || '未命名资料' }}</p>
            <p v-if="selectedNode.ref.heading">章节：{{ selectedNode.ref.heading }}</p>
            <p v-if="selectedNode.ref.available === false" role="status">来源不可用</p>
            <p v-else>来源可用</p>
            <RouterLink
              v-if="selectedNode.ref.available !== false && sourceHref"
              :to="sourceHref"
            >跳到原文</RouterLink>
            <p v-if="selectedNode.alias" class="hint">
              已作为别名保存（原名：{{ selectedNode.original_name || selectedNode.ref.heading }}）
            </p>
            <p v-if="selectedState" class="hint">{{ selectedState.hint }}</p>
          </template>
          <p v-else class="hint">该节点为导图主题，无对应原文标题</p>
          <button type="button" @click="openRename(selectedNode.id)">重命名节点</button>
        </template>
        <p v-else>点击节点查看来源</p>
      </div>
    </div>
    <p v-else>请选择资料并生成导图</p>
    <section class="saved-maps" aria-label="已保存导图">
      <h2>已保存导图</h2>
      <p v-if="!maps.length">暂无保存的导图</p>
      <ul v-else>
        <li v-for="item in maps" :key="item.id">
          <template v-if="editingMapId === item.id">
            <label>导图标题<input v-model="editingMapTitle" aria-label="导图标题" /></label>
            <button type="button" @click="saveMapRename(item)">保存标题</button>
            <button type="button" @click="editingMapId = ''">取消</button>
          </template>
          <template v-else>
            <button type="button" :aria-pressed="current?.id === item.id" @click="openMap(item.id)">
              {{ item.title }}
            </button>
            <button type="button" @click="startMapRename(item)">重命名</button>
            <button type="button" @click="removeMap(item)">删除</button>
          </template>
        </li>
      </ul>
    </section>
    <dialog ref="renameDialog" class="kb-dialog" aria-label="节点改名" @close="renameForm.step = 'edit'">
      <form @submit.prevent="submitRename">
        <h2>节点改名</h2>
        <label>新名称
          <input ref="renameInput" v-model="renameForm.name" required />
        </label>
        <p class="hint">{{ renameForm.state.hint }}</p>
        <label v-if="renameForm.state.canCheckbox && renameForm.step === 'edit'" class="check">
          <input v-model="renameForm.writeBack" type="checkbox" /> 同时更新文档标题
        </label>
        <p v-if="renameForm.step === 'confirm'" role="alert" class="confirm-text">
          将修改原文标题，并需要重新入库，是否继续？
        </p>
        <p v-if="renameError" role="alert">{{ renameError }}</p>
        <footer>
          <button type="button" @click="closeRename">取消</button>
          <button
            v-if="renameForm.step === 'confirm'"
            ref="confirmButton"
            type="submit"
            class="kb-primary"
            :disabled="busy"
          >确认回写</button>
          <button v-else type="submit" class="kb-primary" :disabled="busy">
            {{ renameForm.writeBack ? '下一步' : '保存改名' }}
          </button>
        </footer>
      </form>
    </dialog>
  </main>
</template>

<style scoped>
.mindmap-page { max-width: 1500px; margin: auto; padding: 28px 24px; overflow-x: clip; }
.page-heading p { margin-top: 8px; color: var(--subtle); }
.mindmap-tools { display: flex; flex-wrap: wrap; gap: 10px; align-items: end; margin: 16px 0; }
.mindmap-tools label { display: grid; gap: 4px; font-size: 13px; color: var(--subtle); min-width: 120px; }
.mindmap-tools input, .mindmap-tools select, .kb-dialog input {
  padding: 8px 10px; border: 1px solid var(--line-strong); border-radius: 6px; font: inherit; color: inherit;
  background: var(--surface); max-width: 100%;
}
.mindmap-tools button, .saved-maps button, .source-panel button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 7px; padding: 8px 12px; cursor: pointer;
  color: inherit;
}
.mindmap-tools button:disabled { opacity: .55; cursor: default; }
.file-input { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); opacity: 0; }
.doc-picker { display: flex; flex-wrap: wrap; gap: 8px; border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; }
.doc-picker label { display: flex; align-items: center; gap: 4px; min-width: 0; }
.map-meta { color: var(--subtle); font-size: 13px; margin: 8px 0; }
.mindmap-layout { display: flex; gap: 16px; align-items: flex-start; min-width: 0; }
.mindmap-main { flex: 1; min-width: 0; background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 12px; }
.source-panel {
  width: 320px; flex: 0 0 320px; background: var(--surface); border: 1px solid var(--line);
  border-radius: 10px; padding: 14px; display: grid; gap: 8px; min-width: 0; overflow-wrap: anywhere;
}
.source-panel h2, .saved-maps h2 { font-size: 16px; margin: 0; }
.source-panel h3 { font-size: 15px; margin: 0; }
.source-panel p { margin: 0; font-size: 13px; }
.hint { color: var(--subtle); font-size: 13px; }
.saved-maps { margin-top: 20px; }
.saved-maps ul { list-style: none; padding: 0; margin: 10px 0 0; display: grid; gap: 8px; }
.saved-maps li { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.kb-dialog { border: 1px solid var(--line); border-radius: 10px; padding: 18px; max-width: min(440px, 92vw); }
.kb-dialog label { display: grid; gap: 6px; margin: 12px 0; font-size: 14px; }
.kb-dialog label.check { display: flex; align-items: center; gap: 6px; }
.kb-dialog footer { display: flex; gap: 8px; justify-content: flex-end; margin-top: 14px; }
.kb-dialog button { border: 1px solid var(--line-strong); background: var(--surface); border-radius: 7px; padding: 8px 12px; cursor: pointer; }
.confirm-text { background: var(--warning-bg); border: 1px solid var(--warning-line); border-radius: 8px; padding: 10px; }
@media (max-width: 900px) {
  .mindmap-page { padding: 16px; }
  .mindmap-layout { display: block; }
  .source-panel { width: 100%; flex: none; margin-top: 14px; }
  .mindmap-tools label { min-width: 0; flex: 1 1 140px; }
}
</style>
