<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Expand, FoldHorizontal, ListTree, Maximize, Minus, Plus, Shrink, UnfoldHorizontal } from 'lucide-vue-next'
import type { ECharts, graphic } from 'echarts'
import { flattenNodes, type MindmapNode } from './mindmapTree'
import { layoutTree, type MapBox } from './mindmapLayout'
import { chartColors, useTheme } from '../stores/theme'

const props = defineProps<{ tree: MindmapNode; selected?: string }>()
const emit = defineEmits<{ select: [string]; rename: [string] }>()
const theme = useTheme()
const colors = computed(() => chartColors(theme.resolved))
const outline = computed(() => flattenNodes(props.tree))
const host = ref<HTMLDivElement>()
const board = ref<HTMLDivElement>()
const folded = ref(new Set<string>())
const expanded = ref(false)
const compact = ref(false)
const zoom = ref(1)
let viewX = 0
let viewY = 0
let chart: ECharts | undefined
let scene: graphic.Group | undefined
let renderer: typeof import('./mindmapDrawing') | undefined
let resize: ResizeObserver | undefined
let context: CanvasRenderingContext2D | null

function measure(text: string, font: string) {
  context ??= document.createElement('canvas').getContext('2d')
  if (!context) return text.length * 19
  context.font = font
  return context.measureText(text).width
}

const layout = computed(() => layoutTree(props.tree, folded.value, measure, compact.value))
function move() {
  scene?.attr({ x: viewX, y: viewY, scaleX: zoom.value, scaleY: zoom.value })
}
function paint() {
  if (!chart || !renderer) return
  const zr = chart.getZr()
  if (scene) zr.remove(scene)
  scene = renderer.drawing(layout.value, colors.value, props.selected, folded.value)
  move()
  zr.setBackgroundColor(colors.value.background)
  zr.add(scene)
}
function fit(overview = false) {
  if (!chart) return
  const { width, height } = layout.value
  zoom.value = Math.max(overview ? 0.001 : compact.value ? 0.7 : 0.8,
    Math.min(overview ? 1.5 : 1.1, chart.getWidth() / width, chart.getHeight() / height))
  viewX = Math.max(0, (chart.getWidth() - width * zoom.value) / 2)
  viewY = (chart.getHeight() - height * zoom.value) / 2
  move()
}
function scale(factor: number, x = (chart?.getWidth() || 0) / 2, y = (chart?.getHeight() || 0) / 2) {
  const next = Math.max(Math.min(zoom.value, 0.1), Math.min(3, zoom.value * factor))
  const ratio = next / zoom.value
  viewX = x - (x - viewX) * ratio
  viewY = y - (y - viewY) * ratio
  zoom.value = next
  move()
}
function wheel(event: WheelEvent) {
  const bounds = host.value!.getBoundingClientRect()
  scale(Math.exp(-Math.sign(event.deltaY) * 0.17), event.clientX - bounds.left, event.clientY - bounds.top)
}
function toggle(box: MapBox) {
  const id = box.node.id
  if (folded.value.has(id)) folded.value.delete(id)
  else folded.value.add(id)
  const next = layout.value.boxes.find(item => item.node.id === id)!
  if (compact.value && !folded.value.has(id)) viewX = 14 - next.x * zoom.value
  viewY += (box.y - next.y) * zoom.value
  if (!layout.value.boxes.some(item => item.node.id === props.selected)) emit('select', id)
  paint()
}
function toggleAll() {
  if (folded.value.size) folded.value.clear()
  else {
    folded.value = new Set(props.tree.children.filter(n => n.children.length).map(n => n.id))
    emit('select', props.tree.id)
  }
  fit()
  paint()
}
function locate(id: string) {
  // Choosing a hidden outline entry also opens its ancestor branches.
  const row = outline.value.findIndex(item => item.node.id === id)
  let depth = outline.value[row].depth
  for (let i = row - 1; i >= 0 && depth > 0; i--) {
    if (outline.value[i].depth < depth) {
      folded.value.delete(outline.value[i].node.id)
      depth--
    }
  }
  const box = layout.value.boxes.find(item => item.node.id === id)
  if (box && chart) {
    zoom.value = Math.max(0.85, zoom.value)
    viewX = chart.getWidth() / 2 - (box.x + box.width / 2) * zoom.value
    viewY = chart.getHeight() / 2 - (box.y + box.height / 2) * zoom.value
    paint()
  }
  emit('select', id)
}

let drag: { id: number; x: number; y: number; left: number; top: number; moved: boolean } | undefined
function down(event: PointerEvent) {
  if (event.button !== 0 || drag) return
  host.value!.setPointerCapture(event.pointerId)
  drag = { id: event.pointerId, x: event.clientX, y: event.clientY, left: viewX, top: viewY, moved: false }
}
function hit(event: MouseEvent) {
  const bounds = host.value!.getBoundingClientRect()
  const x = (event.clientX - bounds.left - viewX) / zoom.value
  const y = (event.clientY - bounds.top - viewY) / zoom.value
  for (const box of layout.value.boxes) {
    if (box.node.children.length && Math.hypot(x - box.x - box.width - 9, y - box.y - box.height / 2) <= 13) {
      return { box, fold: true }
    }
    if (x >= box.x && x <= box.x + box.width && y >= box.y && y <= box.y + box.height) {
      return { box, fold: false }
    }
  }
}
function pan(event: PointerEvent) {
  if (!drag) {
    host.value!.style.cursor = hit(event) ? 'pointer' : 'grab'
    return
  }
  if (drag.id !== event.pointerId) return
  const dx = event.clientX - drag.x
  const dy = event.clientY - drag.y
  if (Math.hypot(dx, dy) < 4 && !drag.moved) return
  drag.moved = true
  host.value!.style.cursor = 'grabbing'
  viewX = drag.left + dx
  viewY = drag.top + dy
  move()
}
function up(event: PointerEvent) {
  if (drag?.id !== event.pointerId) return
  const target = !drag.moved && hit(event)
  drag = undefined
  host.value!.style.cursor = 'grab'
  if (target) {
    if (target.fold) toggle(target.box)
    else emit('select', target.box.node.id)
  }
}
function rename(event: MouseEvent) {
  const target = hit(event)
  if (target && !target.fold) emit('rename', target.box.node.id)
}
function fullScreen() {
  if (document.fullscreenElement) void document.exitFullscreen()
  else void board.value?.requestFullscreen?.()
}
function updateFullscreen() { expanded.value = document.fullscreenElement === board.value }

onMounted(async () => {
  renderer = await import('./mindmapDrawing')
  if (!host.value) return
  chart = renderer.init(host.value)
  compact.value = chart.getWidth() < 500
  if (compact.value) {
    folded.value = new Set(props.tree.children.filter(n => n.children.length).map(n => n.id))
  }
  resize = new ResizeObserver(() => {
    if (!chart) return
    chart.resize()
    const narrow = chart.getWidth() < 500
    if (compact.value !== narrow) {
      compact.value = narrow
      paint()
    }
    fit()
  })
  resize.observe(host.value)
  document.addEventListener('fullscreenchange', updateFullscreen)
  fit()
  paint()
})
watch(() => [props.selected, theme.resolved], paint)
watch(() => props.tree, () => {
  fit()
  paint()
})
onBeforeUnmount(() => {
  document.removeEventListener('fullscreenchange', updateFullscreen)
  resize?.disconnect()
  chart?.dispose()
  chart = undefined
})
async function render(format: 'svg' | 'png') {
  const { renderExport } = await import('./mindmapDrawing')
  return renderExport(layoutTree(props.tree, new Set(), measure), colors.value, format)
}
defineExpose({ exportPng: () => render('png'), exportSvg: () => render('svg') })
</script>

<template>
  <div class="mindmap-tree">
    <div ref="board" class="board mindmap-main" @keydown.esc="expanded && fullScreen()">
      <div class="toolbar">
        <span class="count">{{ outline.length }} 个节点</span>
        <div class="control">
          <button type="button" title="缩小" aria-label="缩小" @click="scale(0.83)"><Minus /></button>
          <button type="button" class="zoom" title="恢复默认视图" @click="fit()">{{ Math.round(zoom * 100) }}%</button>
          <button type="button" title="放大" aria-label="放大" @click="scale(1.2)"><Plus /></button>
        </div>
        <button type="button" title="适应画布" aria-label="适应画布" @click="fit(true)"><Expand /></button>
        <button v-if="tree.children.some(child => child.children.length)" type="button"
          :title="folded.size ? '全部展开' : '折叠分支'" :aria-label="folded.size ? '全部展开' : '折叠分支'" @click="toggleAll">
          <UnfoldHorizontal v-if="folded.size" /><FoldHorizontal v-else />
        </button>
        <button type="button" :title="expanded ? '退出全屏' : '全屏查看'" :aria-label="expanded ? '退出全屏' : '全屏查看'" @click="fullScreen">
          <Shrink v-if="expanded" /><Maximize v-else />
        </button>
      </div>
      <div
        ref="host" class="mindmap-canvas" role="img"
        :aria-label="`思维导图左右树状视图，共 ${outline.length} 个节点`"
        @wheel.prevent="wheel" @pointerdown="down" @pointermove="pan" @pointerup="up"
        @pointercancel="drag = undefined" @dblclick="rename"
      />
      <div class="tips">拖动画布 · 滚轮缩放 · 点击圆点收放分支 · 双击节点改名</div>
    </div>
    <div class="side">
      <slot />
      <section class="mindmap-outline" aria-label="导图文字大纲">
        <h3><ListTree :size="17" />文字大纲</h3>
        <ul>
          <li v-for="item in outline" :key="item.node.id" :aria-level="item.depth + 1">
            <button type="button" :aria-pressed="selected === item.node.id"
              :style="{ paddingLeft: 11 + item.depth * 14 + 'px', fontWeight: item.depth < 2 ? 600 : 400 }"
              @click="locate(item.node.id)" @dblclick="emit('rename', item.node.id)">
              {{ item.node.name }}<span v-if="item.node.alias"> · 别名</span>
            </button>
          </li>
        </ul>
      </section>
    </div>
  </div>
</template>

<style scoped>
.mindmap-tree { display: grid; grid-template-columns: minmax(0, 1fr) 248px; gap: 14px; min-width: 0; }
.board, .side { --board-height: clamp(460px, 65vh, 800px); height: var(--board-height); min-width: 0; }
.board, .mindmap-outline { border-radius: 14px; background: var(--surface); border: 1px solid var(--line); overflow: hidden; }
.board { display: flex; flex-direction: column; }
.board:fullscreen { border-radius: 0; height: 100vh; width: 100vw; }
.mindmap-canvas { position: relative; flex: 1; min-height: 0; min-width: 0; touch-action: none; cursor: grab; user-select: none; }
.mindmap-canvas::after { content: ''; position: absolute; inset: 0; pointer-events: none; background: radial-gradient(circle, var(--line-strong) .9px, transparent 1px) 0 0 / 19px 19px; opacity: .45; }
.toolbar, .control, button, h3 { display: flex; align-items: center; }
.toolbar { gap: 5px; padding: 9px 14px; border-bottom: 1px solid var(--line-soft); }
.count { margin-right: auto; font-size: 13px; color: var(--subtle); }
.control { border-right: 1px solid var(--line); padding-right: 8px; }
button { background: transparent; border: none; border-radius: 7px; font: inherit; color: inherit; cursor: pointer; }
.toolbar button { padding: 7px; justify-content: center; }
.toolbar svg { width: 17px; height: 17px; }
.zoom { font-size: 13px; min-width: 52px; font-variant-numeric: tabular-nums; }
.tips { padding: 10px; font-size: 12px; color: var(--subtle); text-align: center; }
.side { display: flex; flex-direction: column; gap: 12px; }
.mindmap-outline { flex: 1; min-height: 0; display: flex; flex-direction: column; }
h3 { font-size: 14px; margin: 0; gap: 7px; padding: 16px 16px 8px; }
h3 svg { color: var(--action); }
ul { list-style: none; margin: 0; padding: 3px 9px 10px; overflow-y: auto; scrollbar-width: thin; }
li button { text-align: left; display: block; width: 100%; font-size: 13px; line-height: 1.6; padding: 7px 8px; overflow-wrap: anywhere; }
button:hover { color: var(--action); background: var(--surface-muted); }
button[aria-pressed="true"] { color: var(--action); background: var(--action-soft); }
@media (max-width: 1100px) {
  .mindmap-tree { grid-template-columns: minmax(0, 1fr); }
  .side { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); height: 280px; }
}
@media (max-width: 660px) {
  .side { display: flex; height: auto; }
  .mindmap-outline { flex: auto; max-height: 320px; }
  .toolbar { padding: 8px 6px; gap: 1px; }
  .count { padding-left: 4px; font-size: 12px; }
  .tips { display: none; }
}
</style>
