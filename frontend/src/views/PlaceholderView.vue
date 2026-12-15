<script setup lang="ts">
import { ArrowLeft, ArrowUpRight, Clock3 } from 'lucide-vue-next'
import { ElTag } from 'element-plus'
import 'element-plus/es/components/tag/style/css'
import { groups, phaseNumber, type Feature } from '../router/features'
import FeatureIcon from '../components/FeatureIcon.vue'

defineProps<{ feature: Feature }>()
</script>

<template>
  <div class="page">
    <div class="intro">
      <div>
        <h1>{{ feature.title }}</h1>
        <ElTag class="phase" round disable-transitions>
          <Clock3 />待开发 · 阶段 {{ phaseNumber(feature.phase) }}
        </ElTag>
        <p>{{ feature.description }}</p>
      </div>
      <svg class="books" viewBox="0 0 300 150" aria-hidden="true" fill="none">
        <ellipse cx="145" cy="131" rx="123" ry="11" fill="#dcebff"/>
        <g stroke="#4375db" stroke-linejoin="round" stroke-width="2" stroke-linecap="round">
          <path d="M39 90L138 64 263 85 263 95 154 138 39 100Z" fill="#3d6fe3"/>
          <path d="M43 72L137 47 257 67 257 91 153 133 43 96Z" fill="#d9e7ff"/>
          <path d="M43 89L153 124 257 84M43 82L153 117 257 77" stroke="#9bbcf7"/>
          <path d="M35 72Q86 32 151 74Q199 36 264 67L154 114Q137 95 35 72Z" fill="white"/>
          <path d="M43 70L117 32Q150 37 151 74L154 114Q129 68 43 70Z" fill="#f8fbff"/>
          <path d="M151 74Q156 32 229 29L258 64Q186 61 154 114Z" fill="white"/>
          <path d="M191 34L211 32 226 66 213 63 205 74Z" fill="#ffbd56" stroke="#eea341"/>
          <path d="M82 59Q118 52 137 72M95 51Q120 49 133 61M169 78Q177 61 194 57M172 67Q178 53 190 50" stroke="#99baf3"/>
          <path d="M20 38q13 0 13-13 0 13 13 13-13 0-13 13 0-13-13-13ZM263 30q8 0 8-9 0 9 9 9-9 0-9 9 0-9-8-9Z" fill="#fff"/>
          <path d="M126 14l6 8m13-15 1 10m17-7-6 9" stroke="#efaa38"/>
        </g>
      </svg>
    </div>
    <template v-if="feature.path === '/'">
      <h2 class="directory-title">功能导航</h2>
      <div class="directory">
        <section v-for="group in groups" :key="group.label">
          <h3>{{ group.label }}</h3>
          <RouterLink v-for="item in group.items.filter(i => i.path !== '/')" :to="item.path" :key="item.path">
            <span class="icon"><FeatureIcon :path="item.path" /></span>
            <span>{{ item.title }}</span>
            <small v-if="!item.ready">阶段 {{ phaseNumber(item.phase) }}</small>
            <ArrowUpRight class="arrow" />
          </RouterLink>
        </section>
      </div>
    </template>
    <RouterLink v-else class="back" to="/"><ArrowLeft />返回工作台</RouterLink>
  </div>
</template>
