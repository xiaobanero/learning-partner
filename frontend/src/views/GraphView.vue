<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useLibraries } from '../stores/libraries'
import { useAuth } from '../stores/auth'
import {
  editGraph, previewGraph, readGraph, readHistory, rebuildGraph,
  type GraphData, type GraphHistory, type GraphPreview,
} from '../api/graph'
import GraphCanvas from '../components/GraphCanvas.vue'
import GraphNodeDrawer from '../components/GraphNodeDrawer.vue'

type EditAction = 'rename' | 'merge' | 'add_edge' | 'delete_edge' | 'delete_node'

const ACTION_TITLES: Record<EditAction, string> = {
  rename: '重命名节点',
  merge: '合并节点',
  add_edge: '添加关系',
  delete_edge: '删除关系',
  delete_node: '删除节点',
}

const emptyGraph = (): GraphData => ({
  nodes: [], edges: [], sampled: false, total_nodes: 0, revision: 0,
  can_undo: false, can_redo: false,
})
const emptyHistory = (kbId = ''): GraphHistory => ({
  kb_id: kbId, revision: 0, cursor: 0, undo_steps: 0, redo_steps: 0, batches: [],
})

const libraries = useLibraries()
const auth = useAuth()
const kbId = ref('')
const word = ref('')
const typeName = ref('')
const sourceId = ref('')
const minDegree = ref(0)
const graph = ref<GraphData>(emptyGraph())
const history = ref<GraphHistory>(emptyHistory())
const selected = ref('')
const error = ref('')
const notice = ref('')
const busy = ref(false)
const canvas = ref<InstanceType<typeof GraphCanvas>>()
const dialog = ref<HTMLDialogElement>()
const rebuildDialog = ref<HTMLDialogElement>()
const step = ref<'form' | 'confirm'>('form')
const impact = ref<GraphPreview | null>(null)
const pendingBody = ref<Record<string, unknown> | null>(null)
const edit = ref<{ action: EditAction; target: string; description: string; weight: number }>({
  action: 'rename', target: '', description: '', weight: 1,
})

const node = computed(() => graph.value.nodes.find(item => item.id === selected.value) || null)
const canEditShared = computed(() => auth.user?.role === 'admin')
const editable = computed(() => canEditShared.value && !!node.value?.id.startsWith('shared:'))
const dialogTitle = computed(() => ACTION_TITLES[edit.value.action] || '编辑图谱')
const relatedEdges = computed(() => {
  if (!node.value) return []
  return graph.value.edges.filter(
    edge => edge.source === node.value!.id || edge.target === node.value!.id,
  )
})
const needsTarget = computed(() => ['merge', 'add_edge', 'delete_edge'].includes(edit.value.action))
const targetOptions = computed(() => {
  if (!node.value) return []
  if (edit.value.action === 'delete_edge') {
    const ids = new Set(relatedEdges.value.map(
      edge => edge.source === node.value!.id ? edge.target : edge.source,
    ))
    return graph.value.nodes.filter(item => ids.has(item.id))
  }
  return graph.value.nodes.filter(
    item => item.id !== node.value!.id && item.id.startsWith('shared:'),
  )
})

function nameParts(name: string) {
  const term = word.value.trim()
  if (!term) return [{ text: name, mark: false }]
  const index = name.toLowerCase().indexOf(term.toLowerCase())
  if (index < 0) return [{ text: name, mark: false }]
  return [
    { text: name.slice(0, index), mark: false },
    { text: name.slice(index, index + term.length), mark: true },
    { text: name.slice(index + term.length), mark: false },
  ].filter(part => part.text)
}

async function loadHistory() {
  if (!kbId.value) return
  try {
    history.value = await readHistory(kbId.value)
  } catch {
    /* 历史暂时不可读时保留当前图谱。 */
  }
}

async function load() {
  if (!kbId.value) {
    graph.value = emptyGraph()
    history.value = emptyHistory()
    return
  }
  busy.value = true
  error.value = ''
  try {
    graph.value = await readGraph(kbId.value, {
      word: word.value,
      types: typeName.value,
      source_id: sourceId.value,
      min_degree: String(minDegree.value),
    })
    if (selected.value && !graph.value.nodes.some(item => item.id === selected.value)) {
      selected.value = ''
    }
    await loadHistory()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  window.addEventListener('keydown', keys)
  try {
    await libraries.refresh()
  } catch {
    /* 库列表错误由 store 展示。 */
  }
  const initial = libraries.current?.id || libraries.items[0]?.id || ''
  if (initial) kbId.value = initial
  else {
    graph.value = emptyGraph()
    history.value = emptyHistory()
  }
})

watch(kbId, () => {
  selected.value = ''
  error.value = ''
  notice.value = ''
  resetEdit()
  void load()
})

onBeforeUnmount(() => window.removeEventListener('keydown', keys))

async function graphml() {
  if (!kbId.value) return
  try {
    const response = await fetch(
      '/api/v1/graph/export?kb_id=' + encodeURIComponent(kbId.value),
      { credentials: 'same-origin', cache: 'no-store' },
    )
    if (!response.ok) throw new Error('导出失败')
    const url = URL.createObjectURL(await response.blob())
    download(url, 'knowledge-graph.graphml')
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

function download(url: string, name: string) {
  const link = document.createElement('a')
  link.href = url
  link.download = name
  document.body.appendChild(link)
  link.click()
  link.remove()
}

function png() {
  const url = canvas.value?.exportPng()
  if (!url) {
    error.value = '图谱尚未渲染'
    return
  }
  download(url, 'knowledge-graph.png')
}

function resetEdit() {
  step.value = 'form'
  impact.value = null
  pendingBody.value = null
}

function closeEdit() {
  dialog.value?.close()
}

function openDialog(action: EditAction) {
  if (!editable.value || !node.value) return
  edit.value = {
    action,
    target: action === 'rename' ? node.value.name : '',
    description: '',
    weight: 1,
  }
  resetEdit()
  if (action === 'delete_edge') {
    const first = relatedEdges.value[0]
    edit.value.target = first
      ? (first.source === node.value.id ? first.target : first.source)
      : ''
  } else if (action === 'merge' || action === 'add_edge') {
    edit.value.target = targetOptions.value[0]?.id || ''
  }
  dialog.value?.showModal()
}

function buildBody() {
  if (!node.value || !kbId.value) throw new Error('请选择共享图谱节点')
  const body: Record<string, unknown> = {
    kb_id: kbId.value,
    revision: graph.value.revision,
    action: edit.value.action,
    source: node.value.id,
  }
  if (edit.value.action === 'rename') {
    const name = edit.value.target.trim()
    if (!name) throw new Error('请输入新名称')
    body.target = name
  } else if (edit.value.action !== 'delete_node') {
    if (!edit.value.target) throw new Error('请选择目标节点')
    body.target = edit.value.target
  }
  if (edit.value.action === 'add_edge') {
    const weight = Number(edit.value.weight)
    if (!Number.isFinite(weight) || weight <= 0 || weight > 100) {
      throw new Error('边权重应在 0–100 之间')
    }
    body.description = edit.value.description.trim()
    body.weight = weight
  }
  return body
}

async function submitEdit() {
  if (!node.value || !kbId.value || busy.value) return
  if (step.value === 'confirm') {
    await confirmEdit()
    return
  }
  let body: Record<string, unknown>
  try {
    body = buildBody()
  } catch (failure) {
    error.value = (failure as Error).message
    return
  }
  busy.value = true
  error.value = ''
  try {
    impact.value = await previewGraph(body)
    pendingBody.value = body
    step.value = 'confirm'
  } catch (failure) {
    error.value = (failure as Error).message
    dialog.value?.close()
  } finally {
    busy.value = false
  }
}

async function confirmEdit() {
  if (!pendingBody.value || busy.value) return
  const action = edit.value.action
  const target = edit.value.target.trim()
  busy.value = true
  error.value = ''
  try {
    graph.value = await editGraph('edits', pendingBody.value)
    if (action === 'rename') {
      selected.value = graph.value.nodes.find(item => item.name === target)?.id || ''
    } else if (action === 'merge') {
      selected.value = graph.value.nodes.some(item => item.id === target) ? target : ''
    } else if (action === 'delete_node') {
      selected.value = ''
    } else if (selected.value && !graph.value.nodes.some(item => item.id === selected.value)) {
      selected.value = ''
    }
    notice.value = '已保存图谱修改'
    dialog.value?.close()
    await loadHistory()
  } catch (failure) {
    error.value = (failure as Error).message
    dialog.value?.close()
  } finally {
    busy.value = false
  }
}

async function historyAction(kind: 'undo' | 'redo') {
  if (!kbId.value || !canEditShared.value || busy.value) return
  if (kind === 'undo' && !graph.value.can_undo) return
  if (kind === 'redo' && !graph.value.can_redo) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    graph.value = await editGraph(kind, {
      kb_id: kbId.value,
      revision: graph.value.revision,
    })
    if (selected.value && !graph.value.nodes.some(item => item.id === selected.value)) {
      selected.value = ''
    }
    notice.value = kind === 'undo' ? '已撤销上一步' : '已重做'
    await loadHistory()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function keys(event: KeyboardEvent) {
  if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'z') return
  const target = event.target as HTMLElement | null
  if (target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return
  if (!canEditShared.value || dialog.value?.open || rebuildDialog.value?.open) return
  if (event.shiftKey) {
    if (!graph.value.can_redo) return
    event.preventDefault()
    void historyAction('redo')
  } else {
    if (!graph.value.can_undo) return
    event.preventDefault()
    void historyAction('undo')
  }
}

function openRebuild() {
  if (!kbId.value || !canEditShared.value) return
  rebuildDialog.value?.showModal()
}

async function confirmRebuild() {
  if (!kbId.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await rebuildGraph(kbId.value)
    rebuildDialog.value?.close()
    notice.value = '重建任务已提交，完成后刷新图谱查看'
  } catch (failure) {
    error.value = (failure as Error).message
    rebuildDialog.value?.close()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="graph-page">
    <header class="page-heading">
      <h1>知识图谱</h1>
      <p>查看概念之间的关系及对应原文证据，管理员可编辑共享图谱并撤销或重做。</p>
    </header>
    <div class="graph-tools" role="search">
      <label>知识库
        <select v-model="kbId">
          <option value="">请选择</option>
          <option v-for="lib in libraries.items" :key="lib.id" :value="lib.id">{{ lib.name }}</option>
        </select>
      </label>
      <label>关键词<input v-model="word" placeholder="节点名或描述" /></label>
      <label>类型<input v-model="typeName" placeholder="多个用逗号分隔" /></label>
      <label>来源文档 ID<input v-model="sourceId" /></label>
      <label>最低度数<input v-model.number="minDegree" type="number" min="0" /></label>
      <button type="button" class="primary" @click="load">筛选</button>
      <button type="button" @click="load">刷新图谱</button>
      <button type="button" @click="graphml">导出 GraphML</button>
      <button type="button" @click="png">导出 PNG</button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="graph.sampled" role="status">
      已启用抽样：节点超过 800，已按度数保留前 500 个（共可见 {{ graph.total_nodes }} 个节点）
    </p>
    <div class="graph-status">
      <span role="status">已显示 {{ graph.nodes.length }} 节点</span>
      <span v-if="canEditShared">可撤销 {{ history.undo_steps }} 步</span>
    </div>
    <p v-if="busy">正在加载…</p>
    <p v-else-if="!graph.nodes.length">暂无可查看的图谱来源</p>
    <div class="graph-layout">
      <GraphCanvas
        ref="canvas"
        :nodes="graph.nodes"
        :edges="graph.edges"
        :selected="selected"
        @select="selected = $event"
      />
      <GraphNodeDrawer :node="node" :nodes="graph.nodes" :edges="graph.edges" />
    </div>
    <section class="node-summary" aria-label="节点摘要">
      <h2>节点摘要</h2>
      <ul>
        <li v-for="item in graph.nodes" :key="item.id">
          <button type="button" :aria-pressed="selected === item.id" @click="selected = item.id">
            <span><template v-for="(part, index) in nameParts(item.name)" :key="index"><mark v-if="part.mark">{{ part.text }}</mark><template v-else>{{ part.text }}</template></template></span>
            · {{ item.type || '未分类' }} · 度数 {{ item.degree }}
          </button>
        </li>
      </ul>
    </section>
    <div v-if="canEditShared" class="graph-tools admin-tools" aria-label="图谱编辑">
      <button type="button" :disabled="!editable" @click="openDialog('rename')">重命名</button>
      <button type="button" :disabled="!editable" @click="openDialog('merge')">合并节点</button>
      <button type="button" :disabled="!editable" @click="openDialog('add_edge')">添加关系</button>
      <button type="button" :disabled="!editable" @click="openDialog('delete_edge')">删除关系</button>
      <button type="button" :disabled="!editable" @click="openDialog('delete_node')">删除节点</button>
      <button
        type="button"
        aria-keyshortcuts="Control+Z"
        :disabled="!graph.can_undo || busy"
        @click="historyAction('undo')"
      >撤销 Ctrl+Z</button>
      <button
        type="button"
        aria-keyshortcuts="Control+Shift+Z"
        :disabled="!graph.can_redo || busy"
        @click="historyAction('redo')"
      >重做 Ctrl+Shift+Z</button>
      <button type="button" :disabled="busy" @click="openRebuild">重新抽取</button>
    </div>
    <section v-if="canEditShared" class="history" aria-label="编辑历史">
      <h2>编辑历史</h2>
      <p v-if="!history.batches.length">暂无人工编辑记录</p>
      <ol v-else>
        <li v-for="batch in history.batches" :key="batch.seq">
          #{{ batch.seq }} {{ batch.summary }} · {{ batch.applied ? '已生效' : '已撤销' }} · {{ batch.time }}
        </li>
      </ol>
    </section>
    <dialog ref="dialog" class="kb-dialog" :aria-label="dialogTitle" @close="resetEdit">
      <form @submit.prevent="submitEdit">
        <h2>{{ dialogTitle }}</h2>
        <p v-if="edit.action === 'delete_node'">删除节点及其关联关系，仅影响图谱，不影响原始文档。</p>
        <p v-if="edit.action === 'delete_edge'">删除所选关系，仅影响图谱，不影响原始文档。</p>
        <label v-if="edit.action === 'rename'">
          新名称
          <input v-model="edit.target" required />
        </label>
        <label v-if="needsTarget">
          目标节点
          <select v-model="edit.target" required>
            <option value="" disabled>请选择</option>
            <option v-for="item in targetOptions" :key="item.id" :value="item.id">{{ item.name }}</option>
          </select>
        </label>
        <label v-if="edit.action === 'add_edge'">
          关系描述
          <input v-model="edit.description" />
        </label>
        <label v-if="edit.action === 'add_edge'">
          权重
          <input v-model.number="edit.weight" type="number" min="0.1" max="100" step="0.1" required />
        </label>
        <div v-if="step === 'confirm' && impact" class="impact" role="status">
          <p>将影响 {{ impact.affected_nodes.length }} 个节点和 {{ impact.affected_edges.length }} 条关系。</p>
          <p v-if="impact.conflict && edit.action === 'rename'">名称冲突，请取消后使用合并节点。</p>
          <p v-if="impact.subsequent_batches.length">
            该步与后续 {{ impact.subsequent_batches.length }} 步相关，将一并回滚
          </p>
        </div>
        <footer>
          <button type="button" @click="closeEdit">取消</button>
          <button
            type="submit"
            class="kb-primary"
            :disabled="busy || (step === 'confirm' && impact?.conflict && edit.action === 'rename')"
          >{{ step === 'form' ? '预览影响' : '确认执行' }}</button>
        </footer>
      </form>
    </dialog>
    <dialog ref="rebuildDialog" class="kb-dialog" aria-label="确认重新抽取">
      <h2>重新抽取图谱</h2>
      <p>重新抽取图谱并回放人工编辑？图谱已重建，历史操作不可撤销。</p>
      <footer>
        <button type="button" @click="rebuildDialog?.close()">取消</button>
        <button type="button" class="kb-primary" :disabled="busy" @click="confirmRebuild">确认重新抽取</button>
      </footer>
    </dialog>
  </div>
</template>

<style scoped>
.graph-page { max-width: 1440px; margin: 0 auto; padding: 0; overflow-x: clip; display: grid; gap: 12px; min-width: 0; }
.page-heading { margin-bottom: 0; }
.graph-tools {
  display: flex; flex-wrap: wrap; gap: 10px; align-items: end; margin: 0;
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 14px 16px;
}
.graph-tools label { display: grid; gap: 5px; font-size: 12px; font-weight: 500; color: var(--subtle); min-width: 112px; }
.graph-tools input, .graph-tools select, .kb-dialog input, .kb-dialog select {
  height: 38px; padding: 0 10px; border: 1px solid var(--line-strong); border-radius: 8px; font: inherit;
  font-size: 14px; color: var(--text); background: var(--surface);
}
.kb-dialog label { display: grid; gap: 6px; margin: 12px 0; font-size: 14px; }
.graph-tools button, .node-summary button, .history button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px; padding: 8px 12px;
  cursor: pointer; font-size: 13px; color: var(--text); height: 38px; justify-content: center;
}
.graph-tools button:not(:disabled):hover, .node-summary button:not(:disabled):hover, .history button:not(:disabled):hover {
  background: var(--action-soft); border-color: var(--chip-line); color: var(--action);
}
.graph-tools .primary { background: var(--action); border-color: var(--action); color: var(--on-action); font-weight: 600; }
.graph-tools .primary:not(:disabled):hover { background: var(--action-hover); color: var(--on-action); }
.graph-tools button:disabled { opacity: .55; cursor: default; }
.graph-status { display: flex; flex-wrap: wrap; gap: 14px; color: var(--subtle); font-size: 13px; margin: 0 2px; }
.graph-layout {
  display: flex; width: 100%; margin: 0; background: var(--surface);
  border: 1px solid var(--line); border-radius: 14px; overflow: hidden;
  box-shadow: 0 1px 2px var(--shadow);
}
.node-summary {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 14px 16px;
}
.node-summary h2, .history h2 { font-size: 16px; margin-bottom: 10px; }
.node-summary ul {
  display: flex; flex-wrap: wrap; gap: 8px; list-style: none; padding: 0 4px 0 0; margin: 0;
  max-height: 236px; overflow: auto;
}
.node-summary button {
  gap: 2px; max-width: 100%; text-align: left; white-space: normal; overflow-wrap: anywhere;
  color: var(--text); height: auto; font-size: 12.5px; border-color: var(--line); background: var(--surface-muted);
}
.node-summary button[aria-pressed="true"] { background: var(--action-soft); color: var(--action); border-color: var(--chip-line); font-weight: 600; }
.node-summary mark { background: var(--mark-bg); border-radius: 3px; padding: 0 1px; }
.admin-tools { margin-top: 4px; }
.history {
  margin: 0; color: var(--subtle); font-size: 13px; background: var(--surface);
  border: 1px solid var(--line); border-radius: 14px; padding: 14px 16px;
}
.history h2 { margin-bottom: 8px; }
.history ol { margin: 0; padding-left: 22px; display: grid; gap: 6px; }
.impact { margin-top: 14px; padding: 10px 12px; border-radius: 8px; background: var(--surface-muted); }
@media (max-width: 800px) {
  .graph-layout { display: block; }
  .graph-tools { padding: 12px; }
  .graph-tools label { min-width: 0; flex: 1 1 140px; }
  .node-summary button { width: 100%; }
  .node-summary ul { max-height: 220px; }
}
</style>
