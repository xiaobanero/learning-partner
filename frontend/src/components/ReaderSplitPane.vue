<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, type CSSProperties } from 'vue'
import { moveSplit, readerColumns, TEXT_SHARE } from './readerLayout'

const panel = defineModel<string>('panel', { default: 'notes' })
const collapsed = defineModel<boolean>('collapsed', { default: false })
const textShare = ref(TEXT_SHARE)
const width = ref(1440)
const dragging = ref(false)
const narrow = computed(() => readerColumns(width.value) === 'tabs')

const deskStyle = computed((): CSSProperties => {
  if (narrow.value) return { display: 'flex', flexDirection: 'column', height: 'auto', minHeight: '0', width: '100%' }
  if (collapsed.value) return { display: 'block', width: '100%' }
  return {
    display: 'grid',
    width: 'min(100%, calc(100vw - 320px))',
    minWidth: '0',
    gridTemplateColumns: `minmax(0,${textShare.value}fr) 12px minmax(0,${100 - textShare.value}fr)`,
    justifyItems: 'stretch',
  }
})

function measure() {
  width.value = window.innerWidth
}

function onKey(event: KeyboardEvent) {
  const next = moveSplit(textShare.value, event.key)
  if (next === textShare.value) return
  event.preventDefault()
  textShare.value = next
}

function onPointerDown(event: PointerEvent) {
  dragging.value = true
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
}

function onPointerMove(event: PointerEvent) {
  if (!dragging.value) return
  const desk = (event.currentTarget as HTMLElement).parentElement
  if (!desk) return
  const rect = desk.getBoundingClientRect()
  const ratio = ((event.clientX - rect.left) / rect.width) * 100
  textShare.value = Math.min(80, Math.max(20, Math.round(ratio)))
}

function onPointerUp() {
  dragging.value = false
}

onMounted(() => {
  measure()
  if (narrow.value) panel.value = 'text'
  window.addEventListener('resize', measure)
})
onUnmounted(() => window.removeEventListener('resize', measure))
</script>

<template>
<div class="reader-split">
  <div v-if="narrow" class="tablist" role="tablist" aria-label="阅读侧栏">
    <button type="button" role="tab" :aria-selected="panel === 'text'" @click="panel = 'text'">原文</button>
    <button type="button" role="tab" :aria-selected="panel === 'explain'" @click="panel = 'explain'">讲解</button>
    <button type="button" role="tab" :aria-selected="panel === 'notes'" @click="panel = 'notes'">笔记</button>
    <button type="button" role="tab" :aria-selected="panel === 'chat'" @click="panel = 'chat'">对话</button>
    <button type="button" role="tab" :aria-selected="panel === 'points'" @click="panel = 'points'">要点</button>
  </div>
  <div class="reader-desk" :class="{ narrow, collapsed }" :style="deskStyle">
    <div v-show="!narrow || panel === 'text'" class="text-column">
      <slot name="text" />
    </div>
    <div
      v-if="!narrow && !collapsed"
      class="separator"
      role="separator"
      tabindex="0"
      aria-orientation="vertical"
      aria-valuemin="20"
      aria-valuemax="80"
      :aria-valuenow="textShare"
      aria-label="调整原文宽度"
      @keydown="onKey"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
    />
    <div v-show="!collapsed && (!narrow || panel !== 'text')" class="side-pane">
      <div v-if="!narrow" class="tablist" role="tablist" aria-label="阅读侧栏">
        <button type="button" role="tab" :aria-selected="panel === 'explain'" @click="panel = 'explain'">讲解</button>
        <button type="button" role="tab" :aria-selected="panel === 'notes'" @click="panel = 'notes'">笔记</button>
        <button type="button" role="tab" :aria-selected="panel === 'chat'" @click="panel = 'chat'">对话</button>
        <button type="button" role="tab" :aria-selected="panel === 'points'" @click="panel = 'points'">要点</button>
        <button type="button" class="fold" @click="collapsed = true">折叠侧栏</button>
      </div>
      <div v-show="panel === 'explain'" role="tabpanel">
        <slot name="explain" />
      </div>
      <div v-show="panel === 'notes'" role="tabpanel">
        <slot name="notes" />
      </div>
      <div v-show="panel === 'chat'" role="tabpanel">
        <slot name="chat" />
      </div>
      <div v-show="panel === 'points'" role="tabpanel">
        <slot name="points" />
      </div>
    </div>
  </div>
</div>
</template>

<style scoped>
.reader-split { min-width: 0; }
.reader-desk { width: 100%; min-width: 0; max-width: 100%; min-height: 420px; height: calc(100vh - 220px); position: relative; z-index: 1; overflow: hidden; }
.reader-desk.narrow { height: auto; min-height: 0; overflow: hidden; }
.text-column, .side-pane { width: auto; min-width: 0; max-width: none; min-height: 0; justify-self: stretch; overflow: hidden; }
.side-pane {
  display: flex; flex-direction: column;
  background: var(--surface); border: 1px solid var(--line); border-radius: 12px;
}
.separator { cursor: col-resize; background: var(--line); border-radius: 999px; }
.separator:focus-visible { outline: 3px solid var(--focus); }
.tablist {
  position: relative; z-index: 4; background: var(--surface);
  display: flex; flex-wrap: wrap; gap: 4px; padding: 8px; border-bottom: 1px solid var(--line);
}
.tablist button[aria-selected=true] { background: var(--action-soft); color: var(--action); font-weight: 600; }
.fold { margin-left: auto; }
.side-pane [role=tabpanel] { padding: 12px 14px; overflow: auto; }
</style>
