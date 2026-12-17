<script setup lang="ts">
import { computed, ref } from 'vue'
import { flattenFolders, type FolderNode } from './libraryScope'

const props = defineProps<{
  folders: FolderNode[]
  selected: string
  canEdit: boolean
  uncategorizedCount: number
}>()

const emit = defineEmits<{
  select: [id: string]
  create: [name: string, parentId: string | null]
  rename: [id: string, name: string]
  move: [id: string, parentId: string | null]
  remove: [id: string]
}>()

const draft = ref('')
const nextName = ref('')
const target = ref('')
const dragging = ref('')
const flat = computed(() => flattenFolders(props.folders))
const current = computed(() => flat.value.find(item => item.id === props.selected))

function choose(id: string) {
  emit('select', id)
  const found = flat.value.find(item => item.id === id)
  nextName.value = found?.name || ''
}

function create() {
  const name = draft.value.trim()
  if (!name) return
  const parentId = current.value ? current.value.id : null
  emit('create', name, parentId)
  draft.value = ''
}

function rename() {
  if (!current.value) return
  const name = nextName.value.trim()
  if (!name) return
  emit('rename', current.value.id, name)
}

function move() {
  if (!current.value) return
  emit('move', current.value.id, target.value || null)
}

function remove() {
  if (!current.value) return
  emit('remove', current.value.id)
}

function onDragStart(event: DragEvent, id: string) {
  dragging.value = id
  event.dataTransfer?.setData('text/plain', id)
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move'
}

function onDrop(event: DragEvent, parentId: string | null) {
  event.preventDefault()
  const id = event.dataTransfer?.getData('text/plain') || dragging.value
  dragging.value = ''
  if (!id || id === parentId) return
  emit('move', id, parentId)
}
</script>

<template>
  <nav class="folder-tree" aria-label="文件夹">
    <button type="button" :aria-current="selected === '' ? 'true' : undefined" @click="choose('')">全部</button>
    <button
      type="button"
      :aria-current="selected === 'uncategorized' ? 'true' : undefined"
      @dragover.prevent
      @drop="onDrop($event, null)"
      @click="choose('uncategorized')"
    >未分类 {{ uncategorizedCount }}</button>
    <ul>
      <li v-for="item in flat" :key="item.id">
        <button
          type="button"
          :draggable="canEdit"
          :data-folder-id="item.id"
          :aria-current="selected === item.id ? 'true' : undefined"
          :style="{ paddingLeft: `${8 + item.depth * 12}px` }"
          @click="choose(item.id)"
          @dragstart="onDragStart($event, item.id)"
          @dragover.prevent
          @drop="onDrop($event, item.id)"
        >{{ item.name }} · {{ item.document_count }}</button>
      </li>
    </ul>
    <template v-if="canEdit">
      <form @submit.prevent="create">
        <label>文件夹名称
          <input v-model="draft" maxlength="40" />
        </label>
        <button type="submit">新建文件夹</button>
      </form>
      <form v-if="current" @submit.prevent="rename">
        <label>重命名
          <input v-model="nextName" maxlength="40" />
        </label>
        <button type="submit">保存名称</button>
      </form>
      <label>移动到
        <select v-model="target">
          <option value="">未分类</option>
          <option v-for="item in flat" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
      </label>
      <button type="button" @click="move">移动</button>
      <fieldset v-if="current">
        <legend>删除文件夹</legend>
        <label><input type="radio" name="folder-delete" value="keep" checked />保留子项，移到上一级</label>
        <label><input type="radio" name="folder-delete" value="trash" disabled />连同子项移入回收站（待开发 · 阶段 13）</label>
        <button type="button" @click="remove">确认删除</button>
      </fieldset>
    </template>
  </nav>
</template>

<style scoped>
.folder-tree { display: grid; gap: 8px; min-width: 0; }
.folder-tree ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 4px; }
.folder-tree button, .folder-tree input, .folder-tree select { max-width: 100%; min-width: 0; }
.folder-tree button { justify-content: flex-start; text-align: left; overflow-wrap: anywhere; }
.folder-tree label { display: grid; gap: 4px; font-size: 13px; color: var(--subtle); }
.folder-tree input, .folder-tree select {
  height: 36px; border: 1px solid #cbd6e6; border-radius: 8px; padding: 0 8px; font: inherit; background: white;
}
fieldset { border: 1px solid var(--line); border-radius: 8px; display: grid; gap: 8px; padding: 8px; }
button[aria-current="true"] { background: #edf3ff; color: var(--action); font-weight: 600; }
</style>
