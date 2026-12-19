<script setup lang="ts">
import { computed } from 'vue'
import { selectionState } from './readerSelection'

const props = defineProps<{ text: string }>()
const emit = defineEmits<{
  ask: [text: string]
  note: [text: string]
  copy: [text: string]
  explain: [text: string]
}>()
const state = computed(() => selectionState(props.text))

function ask() {
  if (state.value.allowed) emit('ask', props.text)
}

function explain() {
  if (state.value.allowed) emit('explain', props.text)
}

function note() {
  if (state.value.allowed) emit('note', props.text)
}
</script>

<template>
  <div class="selection-actions" role="toolbar" aria-label="选区操作" @mousedown.prevent>
    <p v-if="state.notice" role="alert">{{ state.notice }}</p>
    <button type="button" :disabled="!state.allowed" @click="explain">深度讲解</button>
    <button type="button" :disabled="!state.allowed" @click="ask">就此提问</button>
    <button type="button" :disabled="!state.allowed" @click="note">存为笔记</button>
    <button type="button" @click="emit('copy', text)">复制</button>
  </div>
</template>

<style scoped>
.selection-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.selection-actions p { flex-basis: 100%; color: var(--danger); margin: 0; }
button { border: 1px solid var(--line); background: var(--surface); border-radius: 8px; padding: 6px 10px; }
button:disabled { opacity: .55; }
</style>
