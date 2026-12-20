<script setup lang="ts">
import {
  stageStatusLabel, taskLinkLabel, taskStatusLabel, taskTypeLabel,
  type PathStage, type PathTask,
} from '../api/paths'

defineProps<{
  stage: PathStage
  busy?: boolean
}>()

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
  <section class="path-stage" :aria-label="`阶段 ${stage.seq} ${stage.title}`">
    <header class="stage-head">
      <div class="stage-title-wrap">
        <h3>阶段 {{ stage.seq }} · {{ stage.title }}</h3>
        <p class="stage-meta">
          {{ stage.start_date }} ~ {{ stage.end_date }} · {{ stage.est_minutes }} 分钟
        </p>
      </div>
      <span class="stage-status" :class="stage.status">{{ stageStatusLabel(stage.status) }}</span>
    </header>
    <div
      class="stage-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100"
      :aria-valuenow="stage.progress" :aria-label="`阶段 ${stage.seq} 进度`"
    >
      <span :style="{ width: stage.progress + '%' }" />
    </div>
    <p v-if="stage.objective" class="stage-objective">{{ stage.objective }}</p>
    <ul class="stage-tasks">
      <li v-for="task in stage.tasks" :key="task.id" class="stage-task" :class="task.status">
        <div class="task-line">
          <span class="type-badge" :class="task.task_type">{{ taskTypeLabel(task.task_type) }}</span>
          <span class="task-title">{{ task.title }}</span>
          <span class="task-meta">
            {{ task.due_date }} · {{ task.est_minutes }} 分钟
            <template v-if="task.question_count"> · {{ task.question_count }} 题</template>
          </span>
          <span class="task-status">{{ taskStatusLabel(task.status) }}</span>
        </div>
        <ul v-if="task.chapters.length" class="chapter-list">
          <li v-for="chapter in task.chapters" :key="chapter.document_id + chapter.section">
            <RouterLink v-if="chapter.href" :to="chapter.href" class="chapter-link">
              《{{ chapter.title }}》{{ chapter.section ? ' · ' + chapter.section : '' }}
            </RouterLink>
            <span v-else class="unavailable">
              《{{ chapter.title }}》{{ chapter.section ? ' · ' + chapter.section : '' }}（不可用）
            </span>
          </li>
        </ul>
        <div class="task-actions">
          <RouterLink
            v-if="task.task_type !== 'read' && task.href"
            :to="task.href" class="task-link"
          >{{ taskLinkLabel(task) }}</RouterLink>
          <span v-else-if="task.task_type !== 'read'" class="unavailable">目标不可用</span>
          <RouterLink
            v-else-if="task.href" :to="task.href" class="task-link"
          >{{ taskLinkLabel(task) }}</RouterLink>
          <span v-else class="unavailable">目标不可用</span>
          <template v-if="canAct(task)">
            <button
              type="button" :disabled="busy" @click="emit('complete', task)"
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
.path-stage {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  padding: 16px 18px; display: grid; gap: 10px; min-width: 0; box-shadow: 0 1px 2px var(--shadow);
}
.stage-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
.stage-title-wrap { min-width: 0; }
.stage-head h3 { margin: 0; font-size: 16px; overflow-wrap: anywhere; line-height: 1.5; }
.stage-meta { margin: 4px 0 0; font-size: 12px; color: var(--text-muted); }
.stage-status {
  font-size: 12px; border-radius: 999px; padding: 3px 10px; white-space: nowrap;
  background: var(--surface-muted); color: var(--text-muted); border: 1px solid var(--line);
}
.stage-status.doing { background: var(--action-soft); color: var(--action); border-color: var(--action); }
.stage-status.done { background: var(--success-bg); color: var(--success); border-color: var(--success); }
.stage-bar {
  height: 7px; border-radius: 999px; background: var(--surface-muted);
  border: 1px solid var(--line); overflow: hidden;
}
.stage-bar span { display: block; height: 100%; background: var(--action); border-radius: 999px; }
.stage-objective { margin: 0; color: var(--text-muted); font-size: 13px; overflow-wrap: anywhere; line-height: 1.65; }
.stage-tasks { list-style: none; margin: 0; padding: 0; display: grid; gap: 9px; }
.stage-task {
  border: 1px solid var(--line); border-radius: 11px; padding: 10px 12px;
  display: grid; gap: 6px; background: var(--surface-muted); min-width: 0;
}
.stage-task.done { border-color: var(--success); background: var(--success-bg); }
.stage-task.skipped { opacity: .82; }
.task-line { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; min-width: 0; }
.task-title { font-weight: 600; overflow-wrap: anywhere; }
.task-meta, .task-status { font-size: 12px; color: var(--text-muted); }
.type-badge {
  font-size: 12px; border-radius: 999px; padding: 2px 8px; background: var(--chip-bg);
  border: 1px solid var(--chip-line); color: var(--chip-text);
}
.type-badge.practice { background: var(--teal-bg); border-color: var(--teal); color: var(--teal); }
.type-badge.review { background: var(--warning-bg); border-color: var(--warning-line); color: var(--warning); }
.chapter-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 3px; font-size: 13px; }
.chapter-link, .task-link { color: var(--action); text-decoration: none; overflow-wrap: anywhere; }
.chapter-link:hover, .task-link:hover { text-decoration: underline; }
.unavailable { font-size: 12px; color: var(--text-muted); overflow-wrap: anywhere; }
.task-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.task-actions button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 7px;
  padding: 6px 10px; cursor: pointer; color: var(--text); font: inherit; font-size: 13px;
}
.task-actions button:disabled { opacity: .5; cursor: default; }
@media (max-width: 768px) {
  .path-stage { padding: 12px; }
  .stage-head { flex-direction: column; gap: 6px; }
}
</style>
