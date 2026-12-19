<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { requestLibraries, type Library } from '../api/libraries'
import { importUrl, uploadDocuments } from '../api/documents'
import { finishOnboarding, importSample, onboardingStatus } from '../api/onboarding'
import { requestSettings } from '../api/settings'
import { useAuth } from '../stores/auth'

const auth = useAuth()
const router = useRouter()
const loading = ref(true)
const waiting = ref(false)
const step = ref(1)
const libraries = ref<Library[]>([])
const name = ref('')
const description = ref('')
const chunkSize = ref(1000)
const overlap = ref(120)
const pageUrl = ref('')
const error = ref('')
const notice = ref('')
const busy = ref('')
const importFailed = ref(false)
const passed = reactive({ llm: false, embedding: false })
const skipped = reactive({ rerank: false, tavily: false })
const draft = reactive({
  llm: { base_url: '', model: '', api_key: '' },
  embedding: { base_url: '', model: '', api_key: '' },
})
const nextButton = ref<HTMLButtonElement>()
const modelsReady = computed(() => passed.llm && passed.embedding)
const libraryId = computed(() => libraries.value[0]?.id || '')

function failureText(failure: unknown) {
  return failure instanceof Error ? failure.message : '请求失败'
}

async function focusNext() {
  await nextTick()
  nextButton.value?.focus()
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    if (!auth.ready) await auth.load()
    const status = await onboardingStatus()
    waiting.value = status.waiting
    if (auth.user?.role === 'member') return
    const current = await requestSettings()
    chunkSize.value = current.retrieval.chunk_size
    overlap.value = current.retrieval.overlap
    passed.llm = Boolean(current.llm.last_test_at && current.llm.api_key)
    passed.embedding = Boolean(current.embedding.last_test_at && current.embedding.dimension)
    draft.llm.base_url = current.llm.base_url || ''
    draft.llm.model = current.llm.model || ''
    draft.embedding.base_url = current.embedding.base_url || ''
    draft.embedding.model = current.embedding.model || ''
    libraries.value = await requestLibraries()
    if (libraries.value.length) notice.value = `已创建${libraries.value[0].name}`
  } catch (failure) {
    error.value = failureText(failure)
  } finally {
    loading.value = false
  }
}

async function testModel(service: 'llm' | 'embedding') {
  if (busy.value) return
  busy.value = service
  error.value = ''
  passed[service] = false
  const fields = draft[service]
  try {
    const patch = {
      base_url: fields.base_url.trim(),
      model: fields.model.trim(),
      api_key: fields.api_key.trim(),
    }
    await requestSettings('/test/' + service, 'POST', patch)
    await requestSettings('', 'PUT', { [service]: patch })
    passed[service] = true
    if (modelsReady.value) await focusNext()
  } catch (failure) {
    error.value = failureText(failure)
  } finally {
    busy.value = ''
  }
}

async function createLibrary() {
  if (busy.value) return
  error.value = ''
  if (!name.value.trim()) {
    error.value = '请填写知识库名称'
    return
  }
  if (!(chunkSize.value > overlap.value)) {
    error.value = '切块长度必须大于重叠长度'
    return
  }
  busy.value = 'library'
  try {
    const created = await requestLibraries<Library>('', 'POST', {
      name: name.value.trim(),
      description: description.value.trim(),
      chunk_size: chunkSize.value,
      overlap: overlap.value,
    })
    libraries.value = [created, ...libraries.value.filter(item => item.id !== created.id)]
    notice.value = `已创建${created.name}`
    await focusNext()
  } catch (failure) {
    error.value = failureText(failure)
  } finally {
    busy.value = ''
  }
}

async function complete(target: string) {
  await finishOnboarding()
  await router.push(target)
}

async function addFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || busy.value) return
  if (!libraryId.value) {
    error.value = '请先创建知识库'
    return
  }
  busy.value = 'upload'
  error.value = ''
  try {
    const uploaded = await uploadDocuments(libraryId.value, [file])
    const failed = uploaded.data.find(item => item.status === 'failed')
    if (failed) {
      error.value = failed.error || '文件导入失败'
      return
    }
    await complete(`/libraries/${libraryId.value}`)
  } catch (failure) {
    error.value = failureText(failure)
  } finally {
    busy.value = ''
    input.value = ''
  }
}

async function addPage() {
  if (busy.value) return
  if (!libraryId.value) {
    error.value = '请先创建知识库'
    return
  }
  if (!pageUrl.value.trim()) {
    error.value = '请填写网页地址'
    return
  }
  busy.value = 'url'
  error.value = ''
  try {
    const saved = await importUrl(libraryId.value, pageUrl.value.trim())
    if (saved.data.status === 'failed') {
      error.value = saved.data.error || '网页导入失败'
      return
    }
    await complete(`/libraries/${libraryId.value}`)
  } catch (failure) {
    error.value = failureText(failure)
  } finally {
    busy.value = ''
  }
}

async function bringSample() {
  if (busy.value) return
  busy.value = 'import'
  error.value = ''
  importFailed.value = false
  try {
    const sample = await importSample()
    await complete(`/libraries/${sample.id}`)
  } catch (failure) {
    importFailed.value = true
    error.value = failureText(failure)
  } finally {
    busy.value = ''
  }
}

async function skip() {
  if (busy.value) return
  busy.value = 'skip'
  error.value = ''
  try {
    await complete('/libraries')
  } catch (failure) {
    error.value = failureText(failure)
  } finally {
    busy.value = ''
  }
}

onMounted(load)
</script>

<template>
  <div class="wizard">
    <p v-if="loading">正在读取设置…</p>
    <section v-else-if="auth.user?.role === 'member'">
      <h1>首启向导</h1>
      <p v-if="waiting">等待管理员完成设置</p>
      <p v-else>请从已授权的知识库开始学习。</p>
      <RouterLink v-if="!waiting" to="/libraries">查看知识库</RouterLink>
    </section>
    <template v-else>
      <h1>首启向导</h1>
      <p class="lead">先确认模型，再建立第一个知识库，最后导入资料。</p>
      <ol class="steps">
        <li :aria-current="step === 1 ? 'step' : undefined">模型</li>
        <li :aria-current="step === 2 ? 'step' : undefined">建库</li>
        <li :aria-current="step === 3 ? 'step' : undefined">导入内容</li>
      </ol>

      <div v-if="step === 1" class="stack">
        <fieldset aria-label="LLM">
          <h2>LLM</h2>
          <label>Base URL<input v-model="draft.llm.base_url" autocomplete="off" spellcheck="false" /></label>
          <label>API Key<input v-model="draft.llm.api_key" type="password" autocomplete="new-password" /></label>
          <label>模型名称<input v-model="draft.llm.model" /></label>
          <p v-if="passed.llm" role="status">通过</p>
          <p v-if="error && busy !== 'embedding'" role="alert">{{ error }}</p>
          <button type="button" :disabled="!!busy" @click="testModel('llm')">
            {{ busy === 'llm' ? '测试中' : '测试' }}
          </button>
        </fieldset>
        <fieldset aria-label="Embedding">
          <h2>Embedding</h2>
          <label>Base URL<input v-model="draft.embedding.base_url" autocomplete="off" spellcheck="false" /></label>
          <label>API Key<input v-model="draft.embedding.api_key" type="password" autocomplete="new-password" /></label>
          <label>模型名称<input v-model="draft.embedding.model" /></label>
          <p v-if="passed.embedding" role="status">通过</p>
          <p v-if="error && busy !== 'llm' && !passed.embedding" role="alert">{{ error }}</p>
          <button type="button" :disabled="!!busy" @click="testModel('embedding')">
            {{ busy === 'embedding' ? '测试中' : '测试' }}
          </button>
        </fieldset>
        <fieldset aria-label="Rerank">
          <h2>Rerank（可选）</h2>
          <button type="button" @click="skipped.rerank = true">跳过</button>
          <p v-if="skipped.rerank" role="status">已跳过</p>
        </fieldset>
        <fieldset aria-label="Tavily">
          <h2>Tavily（可选）</h2>
          <button type="button" @click="skipped.tavily = true">跳过</button>
          <p v-if="skipped.tavily" role="status">已跳过</p>
        </fieldset>
        <button ref="nextButton" type="button" class="primary" :disabled="!modelsReady" @click="step = 2">下一步</button>
      </div>

      <div v-else-if="step === 2" class="stack">
        <p v-if="notice" role="status">{{ notice }}</p>
        <template v-if="!libraries.length">
          <label>知识库名称<input v-model="name" required /></label>
          <label>说明<textarea v-model="description" rows="3"></textarea></label>
          <label>切块长度<input v-model.number="chunkSize" type="number" min="1" /></label>
          <label>重叠长度<input v-model.number="overlap" type="number" min="0" /></label>
          <p v-if="error" role="alert">{{ error }}</p>
          <button type="button" class="primary" :disabled="!!busy" @click="createLibrary">
            {{ busy === 'library' ? '创建中' : '创建知识库' }}
          </button>
        </template>
        <div class="actions">
          <button type="button" @click="step = 1">上一步</button>
          <button ref="nextButton" type="button" class="primary" :disabled="!libraries.length" @click="step = 3">下一步</button>
        </div>
      </div>

      <div v-else class="stack">
        <label>上传文件<input type="file" :disabled="!!busy" @change="addFile" /></label>
        <label>网页地址<input v-model="pageUrl" :disabled="!!busy" /></label>
        <p v-if="error" role="alert">{{ error }}</p>
        <div class="actions">
          <button type="button" :disabled="!!busy" @click="addPage">
            {{ busy === 'url' ? '导入中' : '导入网页' }}
          </button>
          <button type="button" class="primary" :disabled="!!busy" @click="bringSample">
            {{ busy === 'import' ? '导入中' : (importFailed ? '重试' : '导入示例库') }}
          </button>
          <button type="button" :disabled="!!busy" @click="skip">稍后再说</button>
          <button type="button" @click="step = 2">上一步</button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.wizard { max-width: 880px; }
.lead, .wizard p { color: var(--subtle); line-height: 1.7; }
.steps { display: flex; flex-wrap: wrap; gap: 8px 18px; margin: 18px 0; padding: 0; list-style: none; }
.steps li { color: var(--subtle); }
.steps [aria-current='step'] { color: var(--action); font-weight: 700; }
.stack { display: grid; gap: 14px; }
fieldset { border: 1px solid var(--line); border-radius: 12px; background: var(--surface); padding: 16px; min-width: 0; }
h2 { font-size: 16px; margin-bottom: 10px; }
label { display: grid; gap: 6px; margin-bottom: 10px; font-size: 14px; font-weight: 600; }
input, textarea { width: 100%; max-width: 100%; border: 1px solid var(--line-strong); border-radius: 8px; padding: 8px 10px; font: inherit; font-weight: 400; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; }
.primary { background: var(--action); color: var(--on-action); }
.wizard [role='alert'] { color: var(--danger); }
</style>
