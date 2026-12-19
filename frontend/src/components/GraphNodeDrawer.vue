<script setup lang="ts">
import { computed } from 'vue'
import type { GraphEdge, GraphNode } from '../api/graph'

const props = defineProps<{
  node: GraphNode | null
  nodes?: GraphNode[]
  edges?: GraphEdge[]
}>()

const related = computed(() => {
  if (!props.node) return []
  const names = new Map((props.nodes || []).map(item => [item.id, item.name]))
  return (props.edges || [])
    .filter(edge => edge.source === props.node!.id || edge.target === props.node!.id)
    .map(edge => {
      const other = edge.source === props.node!.id ? edge.target : edge.source
      return {
        id: edge.source + '|' + edge.target,
        name: names.get(other) || other,
        description: edge.description,
        weight: edge.weight,
        manual: edge.manual,
        sources: edge.sources,
      }
    })
})
</script>

<template>
  <div v-if="node" class="node-drawer" role="complementary" aria-label="节点证据">
    <header class="drawer-head">
      <h2>{{ node.name }}</h2>
      <span v-if="node.manual" class="badge">人工编辑</span>
    </header>
    <p class="description">{{ node.description || '暂无描述' }}</p>
    <dl class="facts">
      <div><dt>类型</dt><dd>{{ node.type || '未分类' }}</dd></div>
      <div><dt>度数</dt><dd>{{ node.degree }}</dd></div>
    </dl>
    <section class="evidence">
      <h3>关联文档（{{ node.sources.length }}）</h3>
      <ul v-if="node.sources.length">
        <li v-for="source in node.sources" :key="source.chunk_id">
          <RouterLink
            :to="{
              path: '/documents/' + source.document_id + '/preview',
              query: { page: source.page_no || undefined, chunk: source.chunk_id },
            }"
          >
            {{ source.title }}
            <span v-if="source.page_no">P{{ source.page_no }}</span>
          </RouterLink>
        </li>
      </ul>
      <p v-else class="empty">暂无可定位原文</p>
    </section>
    <section class="evidence">
      <h3>关联实体（{{ related.length }}）</h3>
      <ul v-if="related.length">
        <li v-for="item in related" :key="item.id">
          <div class="related-title">
            <strong>{{ item.name }}</strong>
            <span v-if="item.description">· {{ item.description }}</span>
            <span class="weight">权重 {{ item.weight }}</span>
          </div>
          <div v-if="item.sources.length" class="sources">
            <RouterLink
              v-for="source in item.sources"
              :key="source.chunk_id"
              :to="{
                path: '/documents/' + source.document_id + '/preview',
                query: { page: source.page_no || undefined, chunk: source.chunk_id },
              }"
            >
              {{ source.title }}
            </RouterLink>
          </div>
        </li>
      </ul>
      <p v-else class="empty">暂无关联实体</p>
    </section>
  </div>
</template>

<style scoped>
.node-drawer {
  flex: none;
  width: 300px;
  max-width: 38%;
  padding: 18px;
  border-left: 1px solid var(--line);
  background: var(--surface);
  overflow-wrap: anywhere;
}
.drawer-head { display: flex; align-items: center; gap: 8px; }
.drawer-head h2 { font-size: 18px; }
.badge {
  border-radius: 999px;
  background: var(--warning-bg);
  color: var(--warning);
  padding: 2px 8px;
  font-size: 12px;
  white-space: nowrap;
}
.description { margin: 10px 0 14px; font-size: 14px; line-height: 1.7; color: var(--subtle); }
.facts { display: flex; gap: 18px; margin: 0 0 14px; font-size: 14px; }
.facts div { display: flex; gap: 6px; }
.facts dt { color: var(--subtle); }
.facts dd { margin: 0; font-weight: 600; }
.evidence { border-top: 1px solid var(--line); padding-top: 12px; margin-top: 12px; }
.evidence h3 { font-size: 14px; margin-bottom: 8px; }
.evidence ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 8px; }
.evidence a { color: var(--action); font-size: 14px; gap: 6px; width: fit-content; }
.related-title { font-size: 14px; line-height: 1.6; }
.weight { margin-left: 6px; color: var(--subtle); font-size: 12px; }
.sources { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 2px; }
.empty { color: var(--subtle); font-size: 13px; }
@media (max-width: 800px) {
  .node-drawer { width: 100%; max-width: none; border-left: 0; border-top: 1px solid var(--line); }
}
</style>
