<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Download, SlidersHorizontal, Settings2, SunMoon } from 'lucide-vue-next'
import ModelSettingsForm from '../components/ModelSettingsForm.vue'
import PasswordForm from '../components/PasswordForm.vue'
import ThemeSwitcher from '../components/ThemeSwitcher.vue'
import { requestSettings, type Settings } from '../api/settings'
import { requestLibraries, type Library } from '../api/libraries'
import { deleteSample, onboardingStatus } from '../api/onboarding'
import { readCalibration, runCalibration, type QaCalibration } from '../api/qa'
import { reindexLibrary } from '../api/documents'
import { useAuth } from '../stores/auth'

const auth = useAuth()
const tabs = ['模型','检索','联网','微信','系统','数据','成员'] as const
const links: Record<string,string> = { 微信:'/wechat', 数据:'/settings/data', 成员:'/settings/members' }
const tab = ref<string>('模型')
const services = ['llm','embedding','rerank','tavily'] as const
const saved = ref<Settings>()
const retrieval = ref<Settings['retrieval']>()
const system = ref<Settings['system']>()
const error = ref('')
const message = ref('')
const saving = ref(false)
const rebuilding = ref(false)
const sampleReady = ref(false)
const calibration = ref<QaCalibration>()
const calibrating = ref<keyof QaCalibration>()
const semantics = ref<'probability' | 'logits'>('probability')
const thresholdChanged = computed(() => saved.value?.retrieval.threshold !== retrieval.value?.threshold)

async function refreshCalibration() {
  try {
    calibration.value = await readCalibration()
    if (calibration.value.rerank?.semantics === 'logits') semantics.value = 'logits'
  } catch { calibration.value = undefined }
}

async function modelSaved(settings: Settings) {
  saved.value = settings
  await refreshCalibration()
}

async function calibrate(kind: keyof QaCalibration) {
  if (calibrating.value || saving.value || thresholdChanged.value) return
  calibrating.value = kind
  error.value = message.value = ''
  try {
    const result = await runCalibration(kind, kind === 'vector' ? 'probability' : semantics.value)
    await refreshCalibration()
    if (result.validated) message.value = '已通过 ' + result.sample_count + ' 个样本的校准'
    else error.value = '验证集未通过，当前评分不可用。请检查模型、评分格式与阈值。'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally { calibrating.value = undefined }
}
const sampleNote = ref('')
const zones = ['Asia/Shanghai','UTC','Asia/Tokyo','Asia/Hong_Kong','Europe/London','America/New_York']
const advanced = computed(() => tab.value==='检索')
watch([system,retrieval,tab], () => { error.value = message.value = '' }, { deep:true, flush:'sync' })

function calibrationText(value?: QaCalibration) {
  if (!value) return '评分验证状态暂不可用'
  const parts: string[] = []
  const vector = value.vector
  if (vector?.validated) parts.push('向量评分已验证')
  else if (vector) parts.push('向量评分验证失效' + (vector.reason ? '：' + vector.reason : ''))
  else parts.push('向量评分尚未校准')
  const rerank = value.rerank
  if (rerank?.validated) parts.push('重排评分已验证')
  else if (rerank) parts.push('重排评分验证失效' + (rerank.reason ? '：' + rerank.reason : ''))
  else parts.push('重排评分尚未校准')
  return parts.join(' · ')
}

async function load() {
  error.value = ''
  try {
    const data = await requestSettings()
    saved.value = data
    retrieval.value = {...data.retrieval}
    system.value = {...data.system}
    sampleReady.value = Boolean((await onboardingStatus()).sample)
    await refreshCalibration()
  } catch (failure) { error.value = (failure as Error).message }
}

async function removeSample() {
  error.value = ''
  sampleNote.value = ''
  try {
    await deleteSample()
    sampleReady.value = false
    sampleNote.value = '已删除示例库'
  } catch (failure) { error.value = (failure as Error).message }
}

async function rebuildNow() {
  if (!saved.value || rebuilding.value) return
  rebuilding.value = true
  error.value = message.value = ''
  try {
    const libraries = await requestLibraries<Library[]>()
    const names = new Set(saved.value.rebuild_required)
    for (const item of libraries) {
      if (names.has(item.name)) await reindexLibrary(item.id)
    }
    message.value = '已开始重建'
    await load()
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    rebuilding.value = false
  }
}

async function saveOptions() {
  if (!retrieval.value || !system.value || saving.value) return
  error.value = message.value = ''
  if (advanced.value) {
    const { threshold, chunk_size, overlap } = retrieval.value
    if (!(threshold >= .1 && threshold <= .9)) {
      error.value = '相关度阈值应为 0.10 到 0.90'
      return
    }
    if (!(chunk_size > overlap)) {
      error.value = '切块长度必须大于重叠长度'
      return
    }
  }
  const threshold = Number(system.value.mastery_threshold)
  if (!Number.isInteger(threshold) || threshold < 1 || threshold > 10) {
    error.value = '连对次数应为 1–10 的整数'
    return
  }
  saving.value = true
  try {
    const patch = advanced.value ? { retrieval: retrieval.value } : { system: system.value }
    saved.value = await requestSettings('', 'PUT', patch)
    if (advanced.value) {
      await refreshCalibration()
    }
    message.value = '已保存'
  } catch (failure) { error.value = (failure as Error).message }
  finally { saving.value = false }
}

onMounted(async () => {
  if (!auth.ready) await auth.load().catch(() => undefined)
  if (auth.isAdmin) await load()
})
</script>

<template>
  <div class="page settings">
    <div class="page-heading">
      <h1>系统设置</h1>
      <div v-if="auth.ready && auth.isAdmin" class="page-actions">
        <RouterLink to="/onboarding">重新打开向导</RouterLink>
        <button v-if="sampleReady" type="button" @click="removeSample">删除示例库</button>
        <a v-if="saved" class="secondary" href="/api/v1/settings/export" download="settings.json"
           title="仅导出已保存的非敏感参数，不含密钥和服务地址"><Download />导出配置</a>
      </div>
    </div>
    <section class="settings-card theme-card" aria-labelledby="theme-heading">
      <div class="group-title">
        <span class="service-icon"><SunMoon /></span>
        <div>
          <h2 id="theme-heading">外观主题</h2>
          <p>默认跟随系统，手动选择会记忆在此浏览器，并与顶栏主题按钮同步。</p>
        </div>
      </div>
      <ThemeSwitcher />
    </section>
    <template v-if="auth.ready && !auth.isAdmin">
      <p role="alert">成员不能修改模型设置。</p>
      <PasswordForm v-if="auth.mode === 'public'" />
    </template>
    <template v-else>
    <p v-if="sampleNote" role="status">{{ sampleNote }}</p>
    <div v-if="!saved" aria-live="polite">
      <template v-if="error"><p role="alert">{{ error }}</p><button @click="load">重新加载</button></template>
      <p v-else>正在读取设置…</p>
    </div>
    <template v-else-if="retrieval && system">
      <div class="setting-tabs">
        <template v-for="name in tabs" :key="name">
          <RouterLink v-if="links[name]" :to="links[name]">{{ name }}</RouterLink>
          <button v-else :disabled="saving || !!calibrating" :aria-pressed="tab === name" @click="tab=name">{{ name }}</button>
        </template>
      </div>
      <p v-if="saved.rebuild_required.length" class="warning">
        待重建索引 · {{ saved.rebuild_required.join('、') }}。当前仍使用原索引参数。
        <button type="button" :disabled="rebuilding" @click="rebuildNow">立即重建</button>
      </p>
      <ModelSettingsForm v-for="service in services" :key="service"
        v-show="tab === (service === 'tavily' ? '联网' : '模型')"
        :service="service" :saved="saved[service]" @saved="modelSaved" />
      <form v-if="advanced || tab==='系统'" class="settings-card" novalidate @submit.prevent="saveOptions">
        <fieldset :disabled="saving || !!calibrating">
          <template v-if="advanced">
            <div class="group-title">
              <span class="service-icon"><SlidersHorizontal /></span>
              <div><h2>检索参数</h2><p>设置新知识库的切块默认值和问答检索规则。</p></div>
            </div>
            <div class="form-grid">
              <label>相关度阈值<input v-model.number="retrieval.threshold" type="number" step="any" required /></label>
              <label>融合排序参数（RRF k）<input v-model.number="retrieval.rrf_k" type="number" min="1" required /></label>
              <label>切块长度（字符）<input v-model.number="retrieval.chunk_size" type="number" min="1" required /></label>
              <label>重叠长度（字符）<input v-model.number="retrieval.overlap" type="number" min="0" required /></label>
              <label class="check"><input type="checkbox" v-model="retrieval.bm25" />启用 BM25 关键词检索</label>
              <label class="check"><input type="checkbox" v-model="retrieval.vector_only" />仅向量模式</label>
            </div>
            <p class="hint" role="status">当前阈值 {{ saved.retrieval.threshold.toFixed(2) }} · 评分验证：{{ calibrationText(calibration) }}</p>
            <p class="hint">校准会将 6 组内置示例发送至已保存的模型，可能产生调用费用。优先使用已验证的重排评分，未配置重排时请校准向量。</p>
            <p v-if="thresholdChanged" class="warning">请先保存新阈值，再重新校准。</p>
            <div class="calibration-actions">
              <button type="button" :disabled="thresholdChanged" @click="calibrate('vector')">
                {{ calibrating === 'vector' ? '正在校准向量…' : '校准向量评分' }}
              </button>
              <label>重排返回格式
                <select v-model="semantics">
                  <option value="probability">概率（0–1）</option>
                  <option value="logits">原始分数（logits）</option>
                </select>
              </label>
              <button type="button" :disabled="thresholdChanged" @click="calibrate('rerank')">
                {{ calibrating === 'rerank' ? '正在校准重排…' : '校准重排评分' }}
              </button>
            </div>
          </template>
          <template v-else>
            <div class="group-title">
              <span class="service-icon"><Settings2 /></span>
              <div><h2>系统偏好</h2><p>导出和微信使用设置时区，页面时间跟随浏览器。</p></div>
            </div>
            <div class="form-grid">
              <label>时区（IANA）<input list="zones" v-model.trim="system.timezone" required /></label>
              <datalist id="zones"><option v-for="zone in zones" :key="zone">{{ zone }}</option></datalist>
              <label>语言<select v-model="system.language"><option value="zh-CN">简体中文</option><option value="en-US">English</option></select></label>
              <label>日志级别<select v-model="system.log_level">
                <option v-for="level in ['DEBUG','INFO','WARNING','ERROR']" :key="level">{{ level }}</option>
              </select></label>
              <label>上传大小上限（MB）<input v-model.number="system.upload_limit_mb" type="number" min="1" required /></label>
              <label class="check"><input type="checkbox" v-model="system.suggest_tags" />使用模型补充标签</label>
              <label>错题掌握所需连对次数
                <input v-model.number="system.mastery_threshold" type="number" min="1" max="10" required aria-label="错题掌握所需连对次数" />
              </label>
            </div>
            <p class="hint">当前时区 {{ saved.system.timezone }} · 主题偏好保存在此浏览器</p>
          </template>
        </fieldset>
        <div class="actions">
          <div class="feedback" aria-live="polite">
            <p v-if="error" role="alert">{{ error }}</p><span v-else class="ok">{{ message }}</span>
          </div>
          <button class="primary" :disabled="saving || !!calibrating">{{ saving ? '保存中…' : '保存' }}</button>
        </div>
      </form>
      <PasswordForm v-if="auth.mode === 'public' && auth.user" />
    </template>
    </template>
  </div>
</template>

<style>
.settings { max-width: 1040px; }
.settings .calibration-actions { display: flex; align-items: end; flex-wrap: wrap; gap: 12px; margin-top: 12px; }
.settings .page-heading, .settings .page-actions, .settings .group-title, .settings .actions, .settings .key-label,
.settings .feedback, .settings .ok, .settings .check, .setting-tabs {
  display: flex; align-items: center;
}
.settings .page-heading, .settings .key-label { justify-content: space-between; }
.settings .page-heading { margin-bottom: 20px; }
.settings .page-actions { gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.settings .theme-card { padding-bottom: 22px; }
.settings .theme-card .group-title { margin-bottom: 16px; }
.settings .primary, .settings .secondary {
  border: 1px solid var(--line-strong); background: var(--surface); border-radius: 8px; gap: 7px;
  font-size: 14px; padding: 0 15px; justify-content: center; height: 38px;
  color: var(--text); white-space: nowrap; font-weight: 500;
}
.settings .primary { background: var(--action); border-color: var(--action); color: var(--on-action); min-width: 84px; }
.settings .primary:not(:disabled):hover { background: var(--action-hover); color: var(--on-action); }
.settings .secondary:not(:disabled):hover { background: var(--action-soft); border-color: var(--focus); }
.settings button:disabled { opacity: .6; cursor: not-allowed; }
.settings .secondary svg, .settings .key-input svg, .settings .ok svg { width: 16px; height: 16px; }
.setting-tabs { margin: 0 0 22px; border-bottom: 1px solid var(--line); gap: clamp(12px, 3vw, 40px); }
.setting-tabs :is(button,a) {
  font-size: 15px; color: var(--subtle); padding: 9px 5px 13px; margin-bottom: -1px;
  border-radius: 0; border-bottom: 3px solid transparent;
}
.setting-tabs [aria-pressed=true], .setting-tabs a:hover { border-color: var(--action); color: var(--action); font-weight: 600; }
.settings-card {
  background: var(--surface); border-radius: 14px; border: 1px solid var(--line);
  margin-bottom: 20px; padding: 24px 28px 20px; box-shadow: 0 2px 4px var(--shadow);
}
.settings .group-title { gap: 13px; margin-bottom: 22px; }
.settings h2 { font-size: 18px; line-height: 1.5; }
.settings .group-title p, .settings .hint, .settings .feedback {
  font-size: 13px; color: var(--subtle); margin-top: 3px; line-height: 1.65;
}
.settings .service-icon { display: grid; place-items: center; flex: none; width: 43px; height: 43px; background: var(--action-soft); color: var(--action); border-radius: 11px; }
.settings .service-icon svg { width: 23px; height: 23px; }
#embedding .service-icon { background: var(--teal-bg); color: var(--teal); }
#rerank .service-icon { background: var(--purple-bg); color: var(--purple); }
.settings .state { margin-left: auto; background: var(--surface-muted); color: var(--subtle); font-size: 12px; padding: 4px 10px; border-radius: 15px; white-space: nowrap; }
.settings .active { background: var(--success-bg); color: var(--success); }
.settings fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
.settings .form-grid, .settings .params { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); align-items: end; gap: 17px 22px; }
.settings .params { margin-top: 17px; }
.settings .wide { grid-column: 1 / -1; }
#llm .params { grid-template-columns: repeat(3,minmax(0,1fr)) auto; }
.settings label, .settings .key-field { display: grid; gap: 7px; font-size: 14px; line-height: 20px; min-width: 0; color: var(--text); font-weight: 500; }
.settings input:not([type=checkbox]):not([type=radio]), .settings select, .settings output {
  display: block; padding: 0 12px; height: 40px; font: inherit; line-height: 38px; font-weight: 400;
  width: 100%; min-width: 0; border: 1px solid var(--line-strong); border-radius: 8px; color: var(--text); background: var(--surface);
}
.settings input::placeholder { color: var(--placeholder); }
.settings :is(input,select):focus { outline: 2px solid var(--focus); outline-offset: 1px; }
.settings input:disabled, .settings output { background: var(--surface-muted); color: var(--subtle); }
.settings .check { flex-direction: row; min-height: 40px; cursor: pointer; }
.settings .check input { width: 16px; height: 16px; accent-color: var(--action); margin: 0; flex: none; }
.settings .key-input { position: relative; }
.settings .key-input input:not([type=checkbox]) { padding-right: 42px; }
.settings .key-input button { position: absolute; top: 4px; right: 4px; }
.settings .text-button { font-size: 12px; line-height: 20px; padding: 0 4px; color: var(--danger); }
.settings .actions { justify-content: flex-end; flex-wrap: wrap; margin-top: 20px; padding-top: 16px; gap: 10px; border-top: 1px solid var(--line-soft); }
.settings .feedback { margin-right: auto; display: flex; gap: 10px; flex-wrap: wrap; margin-top: 0; }
.settings .feedback p { margin-bottom: 0; }
.settings .ok { gap: 4px; color: var(--success); }
.settings .hint { margin-top: 18px; }
.settings .warning { font-size: 14px; padding: 12px; color: var(--warning); background: var(--warning-bg); margin: 16px 0; border-radius: 8px; }
@media(max-width: 730px) {
  .settings-card { padding: 18px; }
  .settings .form-grid { grid-template-columns: minmax(0,1fr); }
  #llm .params, .settings #llm .params, .settings .params { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 14px; }
  .setting-tabs { justify-content: space-between; gap: 0; }
  .setting-tabs :is(button,a) { padding: 8px 2px; font-size: 14px; }
  .settings .feedback { width: 100%; }
  .settings .group-title { flex-wrap: wrap; gap: 8px; }
  .settings .group-title p { display: none; }
  .settings .service-icon { width: 32px; height: 32px; }
  .settings h2 { font-size: 16px; }
}
</style>
