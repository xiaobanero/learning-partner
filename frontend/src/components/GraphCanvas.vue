<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import type { GraphEdge, GraphNode } from '../api/graph'

const PALETTE = ['#3468cf', '#16a394', '#d4842f', '#8e5dd4', '#ca5370', '#528a42', '#ba6640', '#557b9f']
const props = defineProps<{ nodes: GraphNode[]; edges: GraphEdge[]; selected?: string }>()
const emit = defineEmits<{ select: [string] }>()
const host = ref<HTMLDivElement>()
let chart: echarts.ECharts | undefined
let resize: ResizeObserver | undefined

function draw() {
  if (!chart) return
  const types = [...new Set(props.nodes.map(node => node.type || '未分类'))]
  chart.setOption({
    animationDuration: 300,
    tooltip: {},
    series: [{
      type: 'graph',
      layout: 'force',
      roam: true,
      force: { repulsion: 160, edgeLength: 110 },
      label: { show: true },
      emphasis: { focus: 'adjacency' },
      data: props.nodes.map(node => ({
        id: node.id,
        name: node.name,
        value: node.degree,
        symbolSize: Math.min(55, 18 + node.degree * 4),
        itemStyle: {
          color: PALETTE[types.indexOf(node.type || '未分类') % PALETTE.length],
          borderColor: props.selected === node.id ? '#162745' : '#ffffff',
          borderWidth: props.selected === node.id ? 3 : 1,
        },
      })),
      links: props.edges.map(edge => ({
        source: edge.source,
        target: edge.target,
        value: edge.weight,
        lineStyle: { width: Math.max(1, Math.min(6, Number(edge.weight) || 1)) },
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

watch(() => [props.nodes, props.edges, props.selected], draw, { deep: true })
onBeforeUnmount(() => {
  resize?.disconnect()
  chart?.dispose()
  chart = undefined
})

defineExpose({
  exportPng() {
    const instance = chart || mountChart()
    const url = instance?.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#fff' })
    if (url) return url
    const element = host.value?.querySelector('canvas')
    return element ? element.toDataURL('image/png') : undefined
  },
})
</script>

<template>
  <div
    ref="host"
    class="graph-canvas"
    role="img"
    :aria-label="`知识图谱力导向视图，共 ${nodes.length} 个节点`"
  />
</template>

<style scoped>
.graph-canvas { flex: 1; min-width: 0; width: 100%; height: min(68vh, 650px); min-height: 340px; }
</style>
