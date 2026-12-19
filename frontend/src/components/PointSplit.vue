<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, type CSSProperties } from 'vue'
import { moveSplit } from './readerLayout'
import { pointsLayout } from './knowledgePoints'

const panel = defineModel<string>('panel', { default: 'conversation' })
const collapsed = defineModel<boolean>('collapsed', { default: false })
const textShare = ref(64)
const width = ref(1440)
const dragging = ref(false)
const narrow = computed(() => pointsLayout(width.value) === 'tabs')

const deskStyle = computed((): CSSProperties => {
  if (narrow.value || collapsed.value) return { display: 'block', width: '100%' }
  return {
    display: 'grid',
    width: '100%',
    minWidth: '0',
    gridTemplateColumns: `minmax(0,${textShare.value}fr) 12px minmax(0,${100 - textShare.value}fr)`,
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
  window.addEventListener('resize', measure)
})
onUnmounted(() => window.removeEventListener('resize', measure))
</script>

<template>
  <div class="point-split">
    <div v-if="narrow" class="tablist" role="tablist" aria-label="问答栏">
      <button type="button" role="tab" :aria-selected="panel === 'conversation'" @click="panel = 'conversation'">对话</button>
      <button type="button" role="tab" :aria-selected="panel === 'points'" @click="panel = 'points'">要点</button>
    </div>
    <div class="desk" :class="{ narrow, collapsed }" :style="deskStyle">
      <div v-show="!narrow || panel === 'conversation'" class="conversation">
        <slot name="conversation" />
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
        aria-label="调整要点栏宽度"
        @keydown="onKey"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
      />
      <section v-show="!collapsed && (!narrow || panel === 'points')" class="point-pane">
        <div v-if="!narrow" class="pane-bar">
          <button type="button" @click="collapsed = true">折叠要点</button>
        </div>
        <slot name="points" />
      </section>
    </div>
    <button v-if="collapsed && !narrow" type="button" class="reopen" @click="collapsed = false">展开要点</button>
  </div>
</template>

<style scoped>
.point-split, .desk, .conversation, .point-pane { min-width: 0; max-width: 100%; }
.desk { min-height: 420px; height: calc(100vh - 220px); }
.desk.narrow, .desk.collapsed { height: auto; }
.conversation, .point-pane { min-height: 0; overflow: auto; }
.point-pane {
  display: flex; flex-direction: column; background: var(--surface);
  border: 1px solid var(--line); border-radius: 12px; padding: 12px 14px;
}
.separator { cursor: col-resize; background: var(--line); border-radius: 999px; }
.separator:focus-visible { outline: 3px solid var(--focus); }
.tablist, .pane-bar { display: flex; flex-wrap: wrap; gap: 4px; }
.tablist { margin-bottom: 8px; }
.tablist button[aria-selected=true] { background: var(--action-soft); color: var(--action); font-weight: 600; }
.pane-bar { justify-content: flex-end; }
.reopen { margin-top: 8px; }
</style>
