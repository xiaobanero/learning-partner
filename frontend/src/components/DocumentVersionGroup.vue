<script setup lang="ts">
import { computed, ref } from 'vue'

export interface DocumentVersion {
  id: string
  version: number
  is_current: boolean
  status: string
  size_bytes: number
  download_url: string | null
  pending?: boolean
}

const props = defineProps<{
  title: string
  versions: DocumentVersion[]
  usageBytes: number
  busy?: boolean
  notice?: string
}>()
const emit = defineEmits<{ switch: [id: string] }>()
const open = ref(false)
const current = computed(() => props.versions.find(item => item.is_current) || props.versions[props.versions.length - 1])

function usage(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}
</script>

<template>
  <div class="version-group">
    <p class="current">当前检索版 v{{ current?.version || 1 }}
      <a v-if="current?.download_url" :href="current.download_url">下载</a>
    </p>
    <button type="button" @click="open = !open">{{ open ? '收起版本' : '展开版本' }}</button>
    <ul v-show="open">
      <li v-for="item in versions" :key="item.id">
        <span>v{{ item.version }}</span>
        <span v-if="item.is_current">当前检索版</span>
        <a v-if="item.download_url" :href="item.download_url">下载</a>
        <button v-if="!item.is_current" type="button" :disabled="busy" @click="emit('switch', item.id)">切换到此版本</button>
      </li>
    </ul>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p class="usage">占用 {{ usage(usageBytes) }} · {{ title }}</p>
  </div>
</template>

<style scoped>
.version-group { display: grid; gap: 4px; margin-top: 6px; font-size: 13px; }
.current, .usage { margin: 0; color: var(--subtle); }
.version-group button, .version-group a { margin-right: 8px; }
.version-group ul { margin: 0; padding-left: 1.2em; display: grid; gap: 4px; }
</style>
