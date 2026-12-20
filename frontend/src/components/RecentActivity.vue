<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, History, Trash2 } from 'lucide-vue-next'

const props = defineProps<{
  title: string
  items: { id: string; label: string; info: string; created_at: string }[]
  disabled?: boolean
  expanded?: boolean
  error?: string
  active?: string
}>()
const emit = defineEmits<{ pick: [id: string]; remove: [id: string] }>()
const open = ref(!!props.expanded)
const filter = ref('')
const filtered = computed(() => props.items.filter(row =>
  (row.label + ' ' + row.info).toLowerCase().includes(filter.value.trim().toLowerCase()),
))

function pick(id: string) {
  open.value = false
  filter.value = ''
  emit('pick', id)
}
</script>

<template>
  <section class="history" :aria-label="title">
    <button type="button" class="toggle" :aria-expanded="open" @click="open = !open">
      <History :size="17" />{{ title }}<span>{{ items.length }}</span><ChevronDown :size="16" />
    </button>
    <div v-if="open" class="panel">
      <p v-if="error" role="alert">{{ error }}</p>
      <input v-if="items.length" v-model="filter" :aria-label="'筛选' + title" placeholder="筛选历史记录" />
      <p v-if="!filtered.length && !error">{{ items.length ? '没有匹配的记录' : '暂无' + title }}</p>
      <ul v-else>
        <li v-for="row in filtered" :key="row.id" :class="{ current: active === row.id }">
          <button class="entry" type="button" :disabled="disabled" @click="pick(row.id)">
            <strong>{{ row.label }}</strong>
            <small>{{ row.info }} · {{ new Date(row.created_at).toLocaleString('zh-CN', { hour12: false }) }}</small>
          </button>
          <button type="button" class="delete" :disabled="disabled" :aria-label="'删除记录 ' + row.label"
            @click="emit('remove', row.id)"><Trash2 :size="16" /></button>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.history { min-width: 0; margin: 6px 0 12px; }
button { font: inherit; color: inherit; background: transparent; border: none; cursor: pointer; }
button:disabled { cursor: wait; opacity: .65; }
.toggle { display: inline-flex; align-items: center; gap: 7px; color: var(--action); padding: 9px 0; font-size: 14px; }
.toggle span { border-radius: 10px; padding: 0 7px; background: var(--action-soft); }
.toggle[aria-expanded=true] svg:last-child { transform: rotate(180deg); }
.panel { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 12px; }
input { width: 100%; padding: 8px 12px; border: 1px solid var(--line-strong); border-radius: 8px; background: var(--surface); color: var(--text); }
ul { max-height: min(44vh, 370px); overflow-y: auto; padding: 0; margin: 6px 0 0; }
li { display: flex; align-items: center; border-radius: 8px; }
li:hover, li.current { background: var(--action-soft); }
.entry { display: grid; gap: 4px; flex: 1; text-align: left; min-width: 0; padding: 11px; overflow-wrap: anywhere; }
.delete { color: var(--subtle); padding: 12px; }
.delete:hover { color: var(--danger); }
small, p { font-size: 13px; color: var(--subtle); }
</style>
