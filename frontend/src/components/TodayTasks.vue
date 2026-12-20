<script setup lang="ts">
import {
  taskLinkLabel, taskStatusLabel, taskTypeLabel, type PathTask,
} from '../api/paths'

withDefaults(defineProps<{
  tasks: PathTask[]
  busy?: boolean
  title?: string
  emptyText?: string
  planHref?: string
}>(), {
  busy: false,
  title: '今日任务',
  emptyText: '今天没有待办任务',
  planHref: '',
})

const emit = defineEmits<{
  complete: [task: PathTask]
  skip: [task: PathTask]
  postpone: [task: PathTask]
}>()

function canAct(task: PathTask) {
  return task.status === 'todo' || task.status === 'doing'
}
</script>

<template>
  <section class="today-tasks" :aria-label="title">
    <header class="today-head">
      <h3>{{ title }}</h3>
      <div class="today-links">
        <RouterLink v-if="planHref" :to="planHref" class="plan-link">学习路径</RouterLink>
        <span class="today-count">{{ tasks.length }} 项</span>
      </div>
    </header>
    <p v-if="!tasks.length" class="hint">{{ emptyText }}</p>
    <ul v-else class="task-list">
      <li v-for="task in tasks" :key="task.id" class="task-item" :class="task.status">
        <div class="task-main">
          <span class="type-badge" :class="task.task_type">{{ taskTypeLabel(task.task_type) }}</span>
          <span class="task-title">{{ task.title }}</span>
          <span class="task-meta">
            {{ task.est_minutes }} 分钟 · {{ task.due_date }}
            <template v-if="task.question_count"> · {{ task.question_count }} 题</template>
          </span>
          <span v-if="task.status !== 'todo'" class="task-status">
            {{ taskStatusLabel(task.status) }}
          </span>
        </div>
        <div class="task-side">
          <RouterLink v-if="task.href" :to="task.href" class="task-link">
            {{ taskLinkLabel(task) }}
          </RouterLink>
          <span v-else class="unavailable">目标不可用</span>
          <template v-if="canAct(task)">
            <button
              type="button" class="primary" :disabled="busy"
              @click="emit('complete', task)"
            >完成</button>
            <button type="button" :disabled="busy" @click="emit('skip', task)">跳过</button>
            <button type="button" :disabled="busy" @click="emit('postpone', task)">延期</button>
          </template>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.today-tasks {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 18px 20px; min-width: 0; box-shadow: 0 1px 2px var(--shadow);
}
.today-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.today-head h3 { font-size: 17px; margin: 0; }
.today-links { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.today-count { font-size: 12px; color: var(--text-muted); background: var(--surface-muted); border-radius: 999px; padding: 2px 9px; }
.plan-link { color: var(--action); text-decoration: none; font-size: 13px; }
.plan-link:hover { text-decoration: underline; }
.task-list { list-style: none; margin: 14px 0 0; padding: 0; display: grid; gap: 10px; }
.task-item {
  display: flex; justify-content: space-between; align-items: flex-start; gap: 12px;
  border: 1px solid var(--line); border-radius: 11px; padding: 11px 13px; min-width: 0;
  background: var(--surface-muted);
}
.task-item.done { border-color: var(--success); background: var(--success-bg); }
.task-item.skipped { opacity: .8; }
.task-main { display: grid; gap: 5px; min-width: 0; }
.task-title { font-weight: 600; overflow-wrap: anywhere; line-height: 1.55; }
.task-meta, .task-status { font-size: 12px; color: var(--text-muted); overflow-wrap: anywhere; }
.task-item.done .task-status { color: var(--success); }
.type-badge {
  justify-self: start; font-size: 11px; font-weight: 600; border-radius: 999px; padding: 2px 8px;
  background: var(--chip-bg); border: 1px solid var(--chip-line); color: var(--chip-text);
}
.type-badge.practice { background: var(--teal-bg); border-color: var(--teal); color: var(--teal); }
.type-badge.review { background: var(--warning-bg); border-color: var(--warning-line); color: var(--warning); }
.task-side { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; justify-content: flex-end; }
.task-link { color: var(--action); text-decoration: none; font-size: 13px; padding: 0 4px; }
.task-link:hover { text-decoration: underline; }
.task-side button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px;
  padding: 6px 11px; cursor: pointer; color: var(--text); font: inherit; font-size: 13px;
}
.task-side button:not(:disabled):hover { background: var(--action-soft); border-color: var(--chip-line); color: var(--action); }
.task-side button:disabled { opacity: .5; cursor: default; }
.primary { background: var(--action) !important; border-color: var(--action) !important; color: var(--on-action) !important; }
.primary:not(:disabled):hover { background: var(--action-hover) !important; color: var(--on-action) !important; }
.unavailable { font-size: 12px; color: var(--text-muted); }
.hint { color: var(--text-muted); font-size: 13px; margin: 8px 0 0; }
@media (max-width: 768px) {
  .task-item { flex-direction: column; }
  .task-side { justify-content: flex-start; }
}
</style>
