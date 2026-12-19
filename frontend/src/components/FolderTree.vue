<script setup lang="ts">
import { ref } from 'vue'
import { flattenFolders, type FolderNode } from './libraryScope'

defineProps<{
  folders: FolderNode[]
  selected: string
  canEdit: boolean
  uncategorizedCount: number
}>()

const emit = defineEmits<{
  select: [id: string]
  move: [id: string, parentId: string | null]
}>()

const dragging = ref('')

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
    <button type="button" :aria-current="selected === '' ? 'true' : undefined" @click="emit('select', '')">全部</button>
    <button
      type="button"
      :aria-current="selected === 'uncategorized' ? 'true' : undefined"
      @dragover.prevent
      @drop="onDrop($event, null)"
      @click="emit('select', 'uncategorized')"
    >未分类 {{ uncategorizedCount }}</button>
    <ul>
      <li v-for="item in flattenFolders(folders)" :key="item.id">
        <button
          type="button"
          :draggable="canEdit"
          :data-folder-id="item.id"
          :aria-current="selected === item.id ? 'true' : undefined"
          :style="{ paddingLeft: `${8 + item.depth * 12}px` }"
          @click="emit('select', item.id)"
          @dragstart="onDragStart($event, item.id)"
          @dragover.prevent
          @drop="onDrop($event, item.id)"
        >{{ item.name }} · {{ item.document_count }}</button>
      </li>
    </ul>
  </nav>
</template>

<style scoped>
.folder-tree { display: grid; gap: 8px; min-width: 0; }
.folder-tree ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 4px; }
.folder-tree button { max-width: 100%; min-width: 0; justify-content: flex-start; text-align: left; overflow-wrap: anywhere; }
button[aria-current="true"] { background: var(--action-soft); color: var(--action); font-weight: 600; }
</style>
