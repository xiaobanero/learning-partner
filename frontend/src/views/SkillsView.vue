<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import SkillCard from '../components/SkillCard.vue'
import {
  deleteSkill, dryRunSkill, importSkill, listSkills, previewSkill, saveSkillAsImport,
  setSkillEnabled, updateSkill, type SkillIssue, type SkillItem,
} from '../api/skills'

const skills = ref<SkillItem[]>([])
const issues = ref<SkillIssue[]>([])
const error = ref('')
const notice = ref('')
const file = ref<File | null>(null)
const previewReady = ref(false)
const detail = ref<SkillItem | null>(null)
const sample = ref('事件循环')
const dryOutput = ref('')
const busy = ref(false)
const editor = ref<HTMLDialogElement>()
const editing = ref<SkillItem | null>(null)
const editName = ref('')
const editBody = ref('')

const frontmatter = computed(() => {
  const skill = detail.value
  if (!skill) return []
  return [
    ['id', skill.id],
    ['name', skill.name],
    ['version', skill.version],
    ['description', skill.description],
    ['when_to_use', skill.when_to_use],
    ['output_format', skill.output_format || ''],
  ]
})

async function load() {
  try {
    const data = await listSkills()
    skills.value = data.skills
    issues.value = data.issues
    if (detail.value) {
      detail.value = data.skills.find(item =>
        item.id === detail.value?.id && item.source === detail.value?.source) || null
    }
  } catch (failure) {
    error.value = (failure as Error).message
  }
}

function stageFile(event: Event) {
  const input = event.target as HTMLInputElement
  file.value = input.files?.[0] || null
  previewReady.value = false
  notice.value = ''
  error.value = ''
}

async function preview() {
  if (!file.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  previewReady.value = false
  try {
    notice.value = (await previewSkill(file.value)).message
    previewReady.value = true
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function confirmImport() {
  if (!file.value || !previewReady.value) return
  busy.value = true
  error.value = ''
  try {
    await importSkill(file.value)
    notice.value = '已导入'
    previewReady.value = false
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function toggle(skill: SkillItem) {
  busy.value = true
  error.value = ''
  try {
    await setSkillEnabled(skill.id, skill.source, !skill.enabled)
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function dry(skill: SkillItem) {
  busy.value = true
  error.value = ''
  try {
    dryOutput.value = (await dryRunSkill(skill.id, sample.value)).output
  } catch (failure) {
    dryOutput.value = ''
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

function openEdit(skill: SkillItem) {
  editing.value = skill
  editName.value = skill.name
  editBody.value = skill.body
  editor.value?.showModal()
}

async function saveEdit() {
  if (!editing.value) return
  busy.value = true
  error.value = ''
  try {
    await updateSkill(editing.value.id, editName.value, editBody.value)
    editor.value?.close()
    notice.value = '已保存导入版'
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function copy(skill: SkillItem) {
  busy.value = true
  error.value = ''
  try {
    await saveSkillAsImport(skill.id)
    notice.value = '已另存为导入版'
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

async function remove(skill: SkillItem) {
  busy.value = true
  error.value = ''
  try {
    await deleteSkill(skill.id)
    notice.value = '已恢复内置技能'
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="skills">
    <header class="title">
      <h1>技能</h1>
      <div class="import">
        <label>导入技能 zip
          <input type="file" accept=".zip,application/zip" aria-label="导入技能 zip" @change="stageFile" />
        </label>
        <button type="button" :disabled="busy || !file" @click="preview">预检</button>
        <button type="button" :disabled="busy || !previewReady" @click="confirmImport">确认导入</button>
        <button type="button" :disabled="busy" @click="load">刷新</button>
      </div>
    </header>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-for="issue in issues" :key="issue.dir_path" role="alert">{{ issue.reason }}</p>
    <div class="grid">
      <SkillCard v-for="skill in skills" :key="skill.source + skill.id" :skill="skill"
                 @toggle="toggle(skill)" @detail="detail = skill" @dry="dry(skill)"
                 @edit="openEdit(skill)" @copy="copy(skill)" @remove="remove(skill)" />
    </div>
    <section v-if="detail" class="panel" aria-label="技能详情">
      <h2>详情</h2>
      <dl>
        <template v-for="row in frontmatter" :key="row[0]">
          <dt>{{ row[0] }}</dt>
          <dd>{{ row[1] }}</dd>
        </template>
      </dl>
      <pre class="source">{{ detail.body }}</pre>
      <button type="button" @click="detail = null">关闭详情</button>
    </section>
    <section class="panel" aria-label="试运行">
      <h2>试运行</h2>
      <label>样例输入
        <textarea v-model="sample" aria-label="样例输入" rows="3" />
      </label>
      <pre class="source" aria-label="试运行结果">{{ dryOutput }}</pre>
    </section>
    <dialog ref="editor" class="editor" aria-label="编辑技能">
      <h2>编辑导入版</h2>
      <label>名称
        <input v-model="editName" aria-label="技能名称" />
      </label>
      <label>正文
        <textarea v-model="editBody" aria-label="技能正文" rows="8" />
      </label>
      <footer>
        <button type="button" @click="editor?.close()">取消</button>
        <button type="button" :disabled="busy" @click="saveEdit">保存</button>
      </footer>
    </dialog>
  </section>
</template>

<style scoped>
.skills { display: grid; gap: 16px; text-align: left; max-width: 1120px; margin: 0 auto; min-width: 0; }
.title { justify-content: space-between; align-items: center; gap: 12px; }
.title, .import, .editor footer { display: flex; gap: 8px; align-items: flex-end; flex-wrap: wrap; }
.skills h1 { font-size: 26px; margin-right: auto; }
.import {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 10px 12px;
  box-shadow: 0 1px 2px var(--shadow);
}
.import label, .panel label, .editor label { display: grid; gap: 5px; font-size: 12px; font-weight: 500; color: var(--subtle); }
.import input[type="file"] {
  max-width: 240px; height: 36px; padding: 4px 6px; border: 1px solid var(--line-strong); border-radius: 8px;
  background: var(--surface); color: var(--text-muted); font: inherit; font-size: 12px;
}
.import input[type="file"]::file-selector-button {
  height: 26px; margin-right: 8px; padding: 0 10px; border: 1px solid var(--line);
  border-radius: 6px; background: var(--surface-muted); color: var(--text); font: inherit; font-size: 12px;
  cursor: pointer;
}
.import input[type="file"]::file-selector-button:hover { background: var(--action-soft); color: var(--action); }
.skills .source { min-height: 60px; }
.import button, .panel button, .editor button {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px;
  padding: 7px 12px; font-size: 13px; color: var(--text); min-height: 36px;
}
.import button:not(:disabled):hover, .panel button:not(:disabled):hover, .editor button:not(:disabled):hover {
  background: var(--action-soft); border-color: var(--chip-line); color: var(--action);
}
.import button:disabled, .panel button:disabled, .editor button:disabled { opacity: .5; cursor: default; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; }
.panel {
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 18px;
  display: grid; gap: 10px; min-width: 0; box-shadow: 0 1px 2px var(--shadow);
}
.panel h2 { font-size: 17px; }
.editor {
  border: 1px solid var(--line); border-radius: 14px; padding: 20px; width: min(560px, calc(100% - 32px));
  background: var(--surface); color: var(--text); box-shadow: 0 24px 80px var(--shadow);
}
.editor[open] { display: grid; gap: 10px; }
.panel dl { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 0; font-size: 13px; }
.panel dt { color: var(--subtle); }
.source {
  margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; background: var(--surface-muted);
  border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; max-width: 100%;
  font-size: 13px; line-height: 1.65;
}
textarea, input[type="text"], .editor input {
  width: 100%; font: inherit; font-size: 14px; border: 1px solid var(--line-strong); border-radius: 9px;
  padding: 8px 10px; color: var(--text); background: var(--surface);
}
.editor::backdrop { background: var(--overlay); }
@media (max-width: 768px) {
  .skills { max-width: 100%; }
  .skills h1 { font-size: 22px; }
  .title { align-items: flex-start; flex-direction: column; }
  .import { width: 100%; }
  .import input[type="file"] { max-width: 100%; width: 100%; }
}
</style>
