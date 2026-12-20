<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { BookOpen, FileUp, GitFork, RefreshCw, Save, Sparkles, Network, Trash2, Pencil } from 'lucide-vue-next'
import { useLibraries } from '../stores/libraries'
import { listDocuments, STATUS_LABEL } from '../api/documents'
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
const docError = ref('')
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
const readyDocuments = computed(() => documents.value.filter(doc => readyDocument(doc)))

function readyDocument(doc: DocumentOption) {
  return !doc.status || ['indexed', 'indexed_partial', 'stale'].includes(doc.status)
}

function documentLabel(doc: DocumentOption) {
  if (readyDocument(doc)) return doc.title
  return `${doc.title}（${STATUS_LABEL[doc.status || ''] || doc.status}）`
}

async function refreshSources() {
  docError.value = ''
  await Promise.all([loadDocuments(), loadMaps()])
}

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
    if (documentId.value && !readyDocuments.value.some(doc => doc.id === documentId.value)) documentId.value = ''
    multiIds.value = multiIds.value.filter(id => readyDocuments.value.some(doc => doc.id === id))
    docError.value = ''
  } catch (failure) {
    documents.value = []
    docError.value = (failure as Error).message || '资料列表读取失败'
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
    notice.value = '已导出完整导图 PNG'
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
  <div class="mindmap-page">
    <div class="page-heading">
      <div>
        <h1>思维导图</h1>
        <p class="page-lead">把单份资料整理为标题层级导图，或按主题汇总整个知识库，并保留原文来源。</p>
      </div>
      <div class="heading-actions">
        <button type="button" @click="refreshSources"><RefreshCw :size="15" />刷新资料</button>
        <button type="button" @click="pickImport"><FileUp :size="16" />导入 JSON</button>
      </div>
    </div>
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
            <option v-for="doc in documents" :key="doc.id" :value="doc.id" :disabled="!readyDocument(doc)">
              {{ documentLabel(doc) }}
            </option>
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
          <label v-for="doc in readyDocuments" :key="doc.id">
            <input v-model="multiIds" type="checkbox" :value="doc.id" /> {{ doc.title }}
          </label>
          <p v-if="!readyDocuments.length" class="hint">资料入库完成后才能生成导图。</p>
        </fieldset>
      </template>
      <button type="button" class="generate" :disabled="busy" @click="generate"><Sparkles :size="16" />生成</button>
    </div>
    <div v-if="current" class="map-meta">
      <h2><Network :size="18" />{{ current.title }}</h2>
      <button type="button" :disabled="busy" @click="saveCurrent"><Save :size="15" />保存</button>
      <button type="button" :disabled="!current || busy" @click="exportPng">导出 PNG</button>
      <button type="button" :disabled="!current || busy" @click="exportSvg">导出 SVG</button>
      <button type="button" :disabled="!current || busy" @click="exportJson">导出 JSON</button>
      <button type="button" :disabled="!current || busy" @click="exportMarkdown">导出 Markdown</button>
    </div>
      <input
        ref="importInput"
        class="file-input"
        type="file"
        accept="application/json,.json"
        aria-label="导入导图 JSON"
        @change="onImportFile"
      />
    <p v-if="docError" role="alert">资料列表读取失败：{{ docError }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="writebackStatus" role="status">
      资料状态：{{ writebackStatus }}，请在资料列表重新入库
    </p>
    <p v-if="busy">正在处理…</p>
    <MindmapTree v-if="current" :key="current.id" ref="treeRef"
      :tree="current.tree" :selected="selectedId" @select="selectedId = $event" @rename="openRename">
      <div class="source-panel" role="complementary" aria-label="来源信息">
        <h2><BookOpen :size="17" />节点来源</h2>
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
    </MindmapTree>
    <div v-else class="empty">
      <svg width="236" height="124" viewBox="0 0 236 124" aria-hidden="true">
        <g fill="none" stroke-width="2.4" stroke-linecap="round">
          <path stroke="var(--action)" d="M73 62 C105 62 88 23 121 23 H159 M159 23 C180 23 168 10 188 10 H218 M159 23 C180 23 168 36 188 36 H204"/>
          <path stroke="var(--teal)" d="M73 62 H209"/>
          <path stroke="var(--purple)" d="M73 62 C105 62 88 101 121 101 H146 M146 101 C172 101 161 88 186 88 H219 M146 101 C172 101 161 114 186 114 H199"/>
        </g>
        <rect x="9" y="44" width="68" height="36" rx="10" fill="var(--text)"/>
        <path stroke="var(--surface)" stroke-linecap="round" stroke-width="4" d="M24 58 H60 M24 67 H47"/>
        <rect x="112" y="12" width="49" height="22" rx="7" fill="var(--action-soft)" stroke="var(--action)"/>
        <rect x="112" y="51" width="62" height="22" rx="7" fill="var(--teal-bg)" stroke="var(--teal)"/>
        <rect x="112" y="90" width="40" height="22" rx="7" fill="var(--purple-bg)" stroke="var(--purple)"/>
      </svg>
      <strong>{{ busy ? '正在整理知识点…' : '从资料生成思维导图' }}</strong>
      <span>选择文档后点击「生成」，或打开下方已保存的导图。</span>
    </div>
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
              <GitFork :size="16" />{{ item.title }}<small>{{ item.node_count }} 个节点</small>
            </button>
            <button type="button" @click="startMapRename(item)"><Pencil :size="14" />重命名</button>
            <button type="button" @click="removeMap(item)"><Trash2 :size="14" />删除</button>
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
  </div>
</template>

<style scoped>
.mindmap-page { max-width: 1620px; margin: 0 auto; padding: 0; min-width: 0; }
.page-heading, .map-meta, .mindmap-tools, .saved-maps li, footer { display: flex; align-items: center; flex-wrap: wrap; gap: 9px; }
.page-heading { justify-content: space-between; align-items: flex-start; margin-bottom: 18px; gap: 14px; }
.heading-actions { display: flex; gap: 8px; flex-wrap: wrap; }
h1 { font-size: 26px; margin: 0; }
.page-lead { margin: 6px 0 0; color: var(--subtle); font-size: 14px; line-height: 1.7; }
h2 { margin: 0; display: flex; align-items: center; gap: 8px; font-size: 16px; overflow-wrap: anywhere; }
svg { flex: none; }
h2 svg, .saved-maps svg { color: var(--action); }
button, .source-panel a { color: inherit; background: var(--surface); font: inherit; font-size: 13px; padding: 8px 12px; display: inline-flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid var(--line); border-radius: 8px; cursor: pointer; }
button:hover, button[aria-pressed=true] { background: var(--action-soft); color: var(--action); }
button:disabled { opacity: .6; cursor: wait; }
.mindmap-tools { align-items: end; gap: 12px; background: var(--surface); border: 1px solid var(--line); padding: 14px 16px; border-radius: 14px; margin-bottom: 16px; }
label { display: grid; gap: 6px; color: var(--subtle); font-size: 13px; min-width: 0; }
.mindmap-tools > label { flex: 1 1 130px; }
.mindmap-tools > label:nth-child(3) { flex-grow: 2; }
input:not([type=checkbox]), select { background: var(--surface-muted); border: 1px solid var(--line); border-radius: 7px; color: var(--text); padding: 8px; font: inherit; font-size: 14px; min-width: 0; width: 100%; height: 38px; }
button.generate, .kb-primary { height: 38px; padding-inline: 22px; color: var(--on-action); background: var(--action); border: none; font-weight: 600; font-size: 14px; }
button.generate:not(:disabled):hover, button.kb-primary:hover { background: var(--action-hover); color: var(--on-action); }
.file-input { display: none; }
.doc-picker { display: flex; flex-wrap: wrap; flex: 2 1 330px; gap: 8px; border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; min-width: 0; max-height: 170px; overflow: auto; }
.doc-picker label, label.check { display: flex; align-items: center; gap: 6px; overflow-wrap: anywhere; }
.map-meta { margin: 18px 0 12px; gap: 6px; }
.map-meta h2 { margin-right: auto; max-width: 100%; }
.map-meta button { padding: 7px 10px; }
.source-panel { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 16px; display: grid; gap: 9px; font-size: 13px; min-width: 0; overflow-wrap: anywhere; overflow-y: auto; max-height: 55%; scrollbar-width: thin; }
.source-panel h2 { font-size: 14px; }
.source-panel h3 { font-size: 15px; line-height: 1.6; margin: 0; }
.source-panel p, .hint, small, .empty span, .saved-maps p { margin: 0; font-size: 13px; color: var(--subtle); }
.source-panel a { background: var(--action-soft); border: 0; text-decoration: none; color: var(--action); }
.empty { background: radial-gradient(var(--line) .9px, transparent 1px) 0 0/20px 20px, var(--surface); padding: 44px 20px; display: grid; gap: 10px; justify-items: center; text-align: center; border: 1px solid var(--line); border-radius: 14px; }
.empty svg { margin-bottom: 10px; max-width: 100%; }
.empty strong { font-size: 18px; }
.saved-maps { margin-top: 24px; }
.saved-maps h2 { margin-bottom: 12px; }
.saved-maps ul { list-style: none; padding: 0; display: grid; gap: 7px; }
.saved-maps li { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 6px; }
.saved-maps button { border: 0; }
.saved-maps button:first-child { flex: 1; text-align: left; justify-content: flex-start; font-weight: 600; overflow-wrap: anywhere; min-width: 0; gap: 10px; }
.saved-maps small { font-weight: 400; white-space: nowrap; }
.saved-maps button:not(:first-child) svg { color: var(--subtle); }
.kb-dialog { background: var(--surface); color: var(--text); border: 1px solid var(--line); border-radius: 14px; padding: 20px; width: min(440px, 92vw); }
.kb-dialog::backdrop { background: var(--overlay); }
.kb-dialog label { margin: 14px 0; }
footer { justify-content: flex-end; margin-top: 16px; }
.confirm-text { background: var(--warning-bg); border: 1px solid var(--warning-line); border-radius: 8px; padding: 10px; }
[role=status] { font-size: 13px; color: var(--success); }
@media (max-width: 1100px) {
  .source-panel { max-height: 100%; }
}
@media (max-width: 660px) {
  .mindmap-tools { padding: 12px; gap: 8px; }
  .mindmap-tools > label { flex-basis: 40%; }
  .source-panel { max-height: 300px; }
  .map-meta h2 { width: 100%; }
  .map-meta button { padding: 6px 8px; flex: 1 1 auto; }
  .saved-maps button:first-child { flex-basis: 100%; }
}
</style>
