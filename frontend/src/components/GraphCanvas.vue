<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import type { GraphEdge, GraphNode } from '../api/graph'
import { chartColors, prefersReducedMotion, useTheme } from '../stores/theme'

const props = defineProps<{ nodes: GraphNode[]; edges: GraphEdge[]; selected?: string }>()
const emit = defineEmits<{ select: [string] }>()
const theme = useTheme()
const colors = computed(() => chartColors(theme.resolved))
const host = ref<HTMLDivElement>()
let chart: echarts.ECharts | undefined
let resize: ResizeObserver | undefined
let roam: { zoom?: number; center?: number[] } = {}
let lastNodes: GraphNode[] | undefined = props.nodes
let lastEdges: GraphEdge[] | undefined = props.edges

const legendItems = computed(() => {
  const palette = chartColors(theme.resolved).palette
  const counts = new Map<string, number>()
  const types: string[] = []
  for (const node of props.nodes) {
    const type = node.type || '未分类'
    if (!counts.has(type)) {
      types.push(type)
      counts.set(type, 0)
    }
    counts.set(type, (counts.get(type) || 0) + 1)
  }
  return types.map((type, index) => ({
    type,
    count: counts.get(type) || 0,
    color: palette[index % palette.length],
  }))
})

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

function draw() {
  if (!chart) return
  const palette = colors.value
  const reduced = prefersReducedMotion()
  const types = [...new Set(props.nodes.map(node => node.type || '未分类'))]
  readRoam()
  chart.setOption({
    animation: !reduced,
    animationDuration: reduced ? 0 : 300,
    backgroundColor: palette.background,
    textStyle: { color: palette.text },
    tooltip: {
      backgroundColor: palette.tooltipBackground,
      borderColor: palette.tooltipBorder,
      textStyle: { color: palette.tooltipText },
    },
    series: [{
      type: 'graph',
      layout: 'force',
      roam: true,
      ...(roam.zoom !== undefined ? { zoom: roam.zoom } : {}),
      ...(roam.center ? { center: roam.center } : {}),
      force: { repulsion: 160, edgeLength: 110 },
      label: { show: true, color: palette.text },
      lineStyle: { color: palette.edge },
      emphasis: { focus: 'adjacency', label: { color: palette.text } },
      data: props.nodes.map(node => ({
        id: node.id,
        name: node.name,
        value: node.degree,
        symbolSize: Math.min(55, 18 + node.degree * 4),
        itemStyle: {
          color: palette.palette[types.indexOf(node.type || '未分类') % palette.palette.length],
          borderColor: props.selected === node.id ? palette.selectedBorder : palette.nodeBorder,
          borderWidth: props.selected === node.id ? 3 : 1,
        },
      })),
      links: props.edges.map(edge => ({
        source: edge.source,
        target: edge.target,
        value: edge.weight,
        lineStyle: {
          width: Math.max(1, Math.min(6, Number(edge.weight) || 1)),
          color: palette.edge,
        },
      })),
    }],
  }, true)
}

function mountChart() {
  if (chart) return chart
  if (!host.value) return undefined
  chart = echarts.init(host.value)
  chart.on('click', params => {
    if (params.dataType === 'node') {
      emit('select', String((params.data as { id: string }).id))
    }
  })
  resize = new ResizeObserver(() => chart?.resize())
  resize.observe(host.value)
  draw()
  return chart
}

onMounted(mountChart)

watch(
  () => [props.nodes, props.edges, props.selected, theme.resolved] as const,
  ([nodes, edges]) => {
    if (nodes !== lastNodes || edges !== lastEdges) {
      roam = {}
      lastNodes = nodes
      lastEdges = edges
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
  exportPng() {
    const instance = chart || mountChart()
    const url = instance?.getDataURL({
      type: 'png', pixelRatio: 2, backgroundColor: colors.value.background,
    })
    if (url) return url
    const element = host.value?.querySelector('canvas')
    return element ? element.toDataURL('image/png') : undefined
  },
})
</script>

<template>
  <div class="graph-canvas-wrap">
    <div
      ref="host"
      class="graph-canvas"
      role="img"
      :aria-label="`知识图谱力导向视图，共 ${nodes.length} 个节点`"
    />
    <ul v-if="legendItems.length" class="graph-legend" aria-label="节点类型图例">
      <li v-for="item in legendItems" :key="item.type">
        <span class="legend-swatch" :style="{ backgroundColor: item.color }" aria-hidden="true" />
        <span>{{ item.type }} · {{ item.count }}</span>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.graph-canvas-wrap { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.graph-canvas { flex: 1; min-width: 0; width: 100%; height: min(68vh, 650px); min-height: 340px; }
.graph-legend {
  display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center;
  list-style: none; margin: 0; padding: 8px 12px 10px; border-top: 1px solid var(--line);
  color: var(--text-muted); font-size: 12px; max-height: 92px; overflow: auto;
}
.graph-legend li { display: flex; align-items: center; gap: 6px; min-width: 0; }
.legend-swatch {
  width: 10px; height: 10px; border-radius: 3px; flex: none;
  border: 1px solid var(--line-strong);
}
</style>
