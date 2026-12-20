<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { buildRows, type PaletteDocument, type PaletteRow, type PaletteSnippet, type PageCommand } from './commandPalette'

const props = withDefaults(defineProps<{
  query: string
  loading: boolean
  active: number
  pages: PageCommand[]
  documents: PaletteDocument[]
  snippets: PaletteSnippet[]
  documentError: string
  snippetError: string
  actionError?: string
}>(), { actionError: '' })

const emit = defineEmits<{
  input: [value: string]
  activate: [row: PaletteRow]
  search: []
  close: []
}>()

const input = ref<HTMLInputElement>()
const rows = computed(() => buildRows(props.pages, props.documents, props.snippets))
const groups = ['页面', '文档', '知识片段'] as const

onMounted(() => { void nextTick(() => input.value?.focus()) })

function rowsIn(group: PaletteRow['group']) {
  return rows.value.filter(item => item.group === group)
}

function selected(row: PaletteRow) {
  return rows.value[props.active] === row
}

function emptyText(group: PaletteRow['group']) {
  if (group === '页面') return '没有匹配的页面'
  if (group === '文档') return '没有找到文档'
  return '没有找到知识片段'
}

function remoteError(group: PaletteRow['group']) {
  if (group === '文档') return props.documentError
  if (group === '知识片段') return props.snippetError
  return ''
}

function showEmpty(group: PaletteRow['group']) {
  return !props.loading && !!props.query.trim() && !remoteError(group) && !rowsIn(group).length
}
</script>

<template>
  <div class="palette-layer">
    <button class="palette-shade" type="button" aria-label="关闭命令面板" @click="emit('close')" />
    <div class="palette" role="dialog" aria-label="命令面板" @keydown.esc.stop="emit('close')">
      <div class="query">
        <input ref="input" :value="query" aria-label="搜索或跳转" autocomplete="off"
               placeholder="搜索页面、文档或知识片段" @input="emit('input', ($event.target as HTMLInputElement).value)" />
        <kbd>Esc</kbd>
      </div>
      <p v-if="actionError" role="alert">{{ actionError }}</p>
      <p v-if="loading" role="status">正在搜索</p>
      <div class="results">
        <section v-for="group in groups" :key="group">
          <h2>{{ group }}</h2>
          <p v-if="remoteError(group)" role="alert">{{ remoteError(group) }}</p>
          <p v-else-if="showEmpty(group)" role="status">{{ emptyText(group) }}</p>
          <button v-for="row in rowsIn(group)" :key="row.group + row.href" type="button" role="option"
                  :aria-selected="selected(row)" :class="{ selected: selected(row) }" @click="emit('activate', row)">
            <strong>{{ row.title }}</strong>
            <small v-if="row.subtitle">{{ row.subtitle }}</small>
          </button>
        </section>
      </div>
      <footer v-if="query.trim()">
        <button type="button" @click="emit('search')">在搜索页打开</button>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.palette-shade {
  position: fixed; inset: 0; z-index: 50; border: 0; background: var(--overlay); padding: 0;
}
.palette {
  position: fixed; z-index: 60; top: 76px; left: 50%; transform: translateX(-50%);
  width: min(640px, calc(100vw - 32px)); max-height: min(70vh, 560px);
  display: flex; flex-direction: column; background: var(--surface); color: var(--text);
  border: 1px solid var(--line); border-radius: 16px; box-shadow: 0 24px 80px var(--shadow);
  overflow: hidden;
}
.query { display: flex; align-items: center; gap: 8px; padding: 12px; border-bottom: 1px solid var(--line); }
.query input {
  flex: 1; min-width: 0; height: 40px; border: 1px solid var(--line-strong); border-radius: 8px;
  padding: 0 12px; font: inherit; font-size: 15px; color: var(--text);
}
.query kbd { color: var(--subtle); }
.results { overflow: auto; padding: 8px 12px 12px; }
section + section { margin-top: 8px; }
h2 { font-size: 12px; font-weight: 600; color: var(--subtle); padding: 8px 8px 4px; }
button[role=option] {
  width: 100%; min-height: 42px; justify-content: space-between; gap: 12px; text-align: left;
  padding: 8px 10px; border-radius: 8px;
}
button[role=option] strong { font-weight: 600; overflow-wrap: anywhere; }
button[role=option] small {
  color: var(--subtle); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  max-width: 46%;
}
button.selected { background: var(--action-soft); color: var(--action); }
footer { border-top: 1px solid var(--line); padding: 8px 12px; }
footer button { color: var(--action); font-weight: 600; }
[role=alert], [role=status] { margin: 0 12px 4px; font-size: 13px; }
@media (max-width: 768px) {
  .palette { top: 12px; max-height: calc(100vh - 24px); }
  button[role=option] { align-items: flex-start; flex-direction: column; }
  button[role=option] small { max-width: 100%; white-space: normal; }
}
</style>
