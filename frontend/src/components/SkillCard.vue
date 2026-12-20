<script setup lang="ts">
import type { SkillItem } from '../api/skills'

defineProps<{ skill: SkillItem }>()
const emit = defineEmits<{
  toggle: []
  detail: []
  dry: []
  edit: []
  copy: []
  remove: []
}>()
</script>

<template>
  <article class="skill-card" :aria-label="skill.name">
    <header>
      <h2>{{ skill.name }}</h2>
      <span class="badge">{{ skill.badge }}</span>
      <button type="button" role="switch" :aria-checked="skill.enabled"
              :aria-label="'启用 ' + skill.name" @click="emit('toggle')">
        {{ skill.enabled ? '开' : '关' }}
      </button>
    </header>
    <p class="meta">{{ skill.id }} v{{ skill.version }}</p>
    <p>{{ skill.description }}</p>
    <p v-if="skill.overrides">覆盖 {{ skill.overrides }}</p>
    <p v-if="skill.overridden">已被导入版覆盖</p>
    <p>使用 {{ skill.applied_count }} 次</p>
    <p v-if="skill.last_used_at">最近使用 {{ skill.last_used_at }}</p>
    <div class="actions">
      <button type="button" @click="emit('detail')">详情</button>
      <button type="button" @click="emit('dry')">试运行</button>
      <button v-if="skill.editable" type="button" @click="emit('edit')">编辑</button>
      <button v-if="skill.source === 'builtin'" type="button" @click="emit('copy')">另存为导入版</button>
      <button v-if="skill.source === 'imported'" type="button" @click="emit('remove')">删除</button>
    </div>
  </article>
</template>

<style scoped>
.skill-card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 18px;
  display: grid; gap: 8px; min-width: 0; box-shadow: 0 1px 2px var(--shadow);
}
.skill-card header, .actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.skill-card h2 { font-size: 16px; margin-right: auto; }
.badge {
  border: 1px solid var(--chip-line); background: var(--action-soft); color: var(--chip-text);
  border-radius: 999px; padding: 2px 8px; font-size: 12px;
}
.skill-card p { margin: 0; color: var(--subtle); line-height: 1.65; overflow-wrap: anywhere; font-size: 13px; }
.meta { color: var(--text) !important; font-weight: 600; }
button[role="switch"] { border: 1px solid var(--line); min-width: 42px; justify-content: center; padding: 4px 8px; font-size: 12px; }
button[role="switch"][aria-checked="true"] { background: var(--success-bg); color: var(--success); }
.actions { margin-top: 4px; padding-top: 10px; border-top: 1px solid var(--line-soft); }
.actions button {
  border: 1px solid var(--line); background: var(--surface); border-radius: 8px;
  padding: 5px 10px; font-size: 12.5px; color: var(--text-muted);
}
.actions button:not(:disabled):hover { background: var(--action-soft); border-color: var(--chip-line); color: var(--action); }
</style>
