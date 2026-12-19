<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { ECharts, EChartsOption } from 'echarts'
import { flattenNodes, toEchartsNode, truncateLabel, type MindmapNode } from './mindmapTree'
import { chartColors, prefersReducedMotion, useTheme } from '../stores/theme'

const props = defineProps<{ tree: MindmapNode; selected?: string }>()
const emit = defineEmits<{ select: [string]; rename: [string] }>()

const theme = useTheme()
const colors = computed(() => chartColors(theme.resolved))
const host = ref<HTMLDivElement>()
const outline = computed(() => flattenNodes(props.tree))
let chart: ECharts | undefined
let resize: ResizeObserver | undefined
let echartsModule: typeof import('echarts') | undefined
let roam: { zoom?: number; center?: number[] } = {}
let lastTree: MindmapNode | undefined = props.tree

function readRoam() {
  if (!chart) return
  try {
    const current = chart.getOption() as {
      series?: { zoom?: unknown; center?: unknown }[]
    } | undefined
    const series = current?.series?.[0]
    if (typeof series?.zoom === 'number' && Number.isFinite(series.zoom)) roam.zoom = series.zoom
    if (Array.isArray(series?.center) && series.center.every(value => typeof value === 'number')) {
      roam.center = series.center as number[]
    }
  } catch {
    /* 首次绘制或尚未建立坐标系时无需恢复视图。 */
  }
}

function option(): EChartsOption {
  const palette = colors.value
  const reduced = prefersReducedMotion()
  return {
    animation: !reduced,
    animationDuration: reduced ? 0 : 250,
    backgroundColor: palette.background,
    textStyle: { color: palette.text },
    tooltip: {
      trigger: 'item',
      backgroundColor: palette.tooltipBackground,
      borderColor: palette.tooltipBorder,
      textStyle: { color: palette.tooltipText },
      formatter: (params: unknown) => {
        const data = (params as { data?: { fullName?: string; name?: string } })?.data
        return data?.fullName || data?.name || ''
      },
    },
    series: [{
      type: 'tree',
      orient: 'LR',
      layout: 'orthogonal',
      roam: true,
      ...(roam.zoom !== undefined ? { zoom: roam.zoom } : {}),
      ...(roam.center ? { center: roam.center } : {}),
      initialTreeDepth: 2,
      expandAndCollapse: true,
      edgeShape: 'curve',
      symbolSize: 7,
      lineStyle: { color: palette.edge },
      data: [toEchartsNode(props.tree, props.selected, palette)],
      label: {
        position: 'left',
        verticalAlign: 'middle',
        align: 'right',
        fontSize: 12,
        color: palette.text,
        formatter: (params: unknown) => {
          const name = (params as { name?: string })?.name || ''
          return truncateLabel(name, 12)
        },
      },
      leaves: {
        label: { position: 'right', verticalAlign: 'middle', align: 'left', color: palette.text },
      },
      emphasis: { focus: 'descendant', label: { color: palette.text } },
    }],
  } as EChartsOption
}

async function loadEcharts() {
  if (!echartsModule) echartsModule = await import('echarts')
  return echartsModule
}

function bindChart() {
  if (!chart) return
  chart.off('click')
  chart.off('dblclick')
  chart.on('click', params => {
    if (params.dataType === 'node') {
      const id = (params.data as { id?: string })?.id
      if (id) emit('select', String(id))
    }
  })
  chart.on('dblclick', params => {
    if (params.dataType === 'node') {
      const id = (params.data as { id?: string })?.id
      if (id) emit('rename', String(id))
    }
  })
}

function draw() {
  if (!chart) return
  readRoam()
  chart.setOption(option(), true)
}

async function mountChart() {
  if (chart || !host.value) return chart
  const echarts = await loadEcharts()
  if (!host.value) return undefined
  chart = echarts.init(host.value)
  bindChart()
  resize = new ResizeObserver(() => chart?.resize())
  resize.observe(host.value)
  draw()
  return chart
}

onMounted(() => { void mountChart() })
watch(
  () => [props.tree, props.selected, theme.resolved] as const,
  ([tree]) => {
    if (tree !== lastTree) {
      roam = {}
      lastTree = tree
    }
    draw()
  },
  { deep: true },
)
onBeforeUnmount(() => {
  resize?.disconnect()
  chart?.dispose()
  chart = undefined
})

defineExpose({
  async exportPng() {
    const instance = chart || await mountChart()
    if (!instance) return undefined
    return instance.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: colors.value.background })
  },
  async exportSvg() {
    const echarts = await loadEcharts()
    const width = host.value?.clientWidth || 960
    const height = host.value?.clientHeight || 540
    const holder = document.createElement('div')
    holder.style.width = width + 'px'
    holder.style.height = height + 'px'
    holder.style.position = 'fixed'
    holder.style.left = '-10000px'
    holder.style.top = '0'
    document.body.appendChild(holder)
    const renderer = echarts.init(holder, undefined, { renderer: 'svg' })
    try {
      renderer.setOption(option(), true)
      const svg = (renderer as unknown as { renderToSVGString?: () => string }).renderToSVGString?.()
      if (svg) return svg
      return renderer.getDataURL({ type: 'svg' })
    } finally {
      renderer.dispose()
      holder.remove()
    }
  },
})
</script>

<template>
  <div class="mindmap-tree">
    <div
      ref="host"
      class="mindmap-canvas"
      role="img"
      :aria-label="`思维导图左右树状视图，共 ${outline.length} 个节点`"
    />
    <section class="mindmap-outline" aria-label="导图文字大纲">
      <h3>文字大纲</h3>
      <ul>
        <li
          v-for="item in outline"
          :key="item.node.id"
          :style="{ paddingLeft: item.depth * 14 + 'px' }"
          :aria-level="item.depth + 1"
        >
          <button
            type="button"
            :aria-pressed="selected === item.node.id"
            @click="emit('select', item.node.id)"
            @dblclick="emit('rename', item.node.id)"
          >{{ item.node.name }}</button>
          <span v-if="item.node.alias" class="alias">别名</span>
        </li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.mindmap-tree { display: grid; gap: 12px; min-width: 0; }
.mindmap-canvas { width: 100%; height: min(62vh, 560px); min-height: 320px; min-width: 0; }
.mindmap-outline { border-top: 1px solid var(--line); padding-top: 10px; min-width: 0; }
.mindmap-outline h3 { margin: 0 0 8px; font-size: 14px; color: var(--subtle); }
.mindmap-outline ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; }
.mindmap-outline li { min-width: 0; display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
.mindmap-outline button {
  border: 1px solid var(--line); background: var(--surface); border-radius: 6px; padding: 4px 8px;
  color: inherit; cursor: pointer; max-width: 100%; overflow-wrap: anywhere; text-align: left;
}
.mindmap-outline button[aria-pressed="true"] { border-color: var(--action); background: var(--action-soft); }
.alias { font-size: 12px; color: var(--subtle); }
</style>
