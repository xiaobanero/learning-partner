<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import RebuildDialog from './RebuildDialog.vue'
import { Bot, ChartNoAxesColumn, Check, Eye, EyeOff, Globe, PlugZap, Workflow } from 'lucide-vue-next'
import { requestSettings, localTime, servicePatch, SettingsError,
  type Probe, type Service, type ServiceData, type Settings } from '../api/settings'

const props = defineProps<{service: Service; saved: ServiceData}>()
const emit = defineEmits<{ saved: [settings: Settings] }>()
const labels = {
  llm: { title:'LLM 大模型', icon:Bot, description:'生成回答、讲解和练习题' },
  embedding: { title:'Embedding 向量模型', icon:Workflow, description:'将资料和问题转换为向量，用于知识检索' },
  rerank: { title:'Rerank 重排模型', icon:ChartNoAxesColumn, description:'按相关度对检索结果重新排序，可选' },
  tavily: { title:'Tavily 联网搜索', icon:Globe, description:'仅发送搜索词，不发送资料原文' }
}
const meta = labels[props.service]
const draft = ref({...props.saved})
const key = ref('')
const clear = ref(false)
const visible = ref(false)
const busy = ref<'test'|'save'|null>(null)
const error = ref('')
const success = ref('')
const check = ref<Probe>()
const impact = ref<SettingsError>()
const dirty = computed(() => !!key.value || clear.value ||
  JSON.stringify(draft.value) !== JSON.stringify(props.saved))
const tested = computed(() => check.value?.last_test_at ?? (!dirty.value && props.saved.last_test_at))
const dimension = computed(() => check.value?.dimension ?? (!dirty.value && props.saved.dimension))
const available = computed(() => {
  if (clear.value || !(key.value.trim() || props.saved.api_key)) return false
  return props.service === 'tavily' || Boolean(draft.value.model?.trim() && draft.value.base_url?.trim())
})

watch([draft, key, clear], () => {
  success.value = error.value = ''
  check.value = undefined
  impact.value = undefined
}, {deep:true, flush:'sync'})

async function run(action:'test'|'save', confirmed = false) {
  if (busy.value) return
  impact.value = undefined
  const patch = servicePatch(draft.value, key.value, clear.value)
  busy.value = action
  success.value = error.value = ''
  try {
    if (action === 'test') {
      check.value = undefined
      const result = await requestSettings<Probe>('/test/'+props.service,'POST',patch)
      check.value = result
      success.value = '连接成功'
    } else {
      const data = await requestSettings('', 'PUT', {
        [props.service]: patch, confirm_rebuild:confirmed
      })
      key.value = ''
      clear.value = visible.value = false
      draft.value = { ...data[props.service] }
      emit('saved', data)
      success.value = '已保存'
    }
  } catch (failure) {
    if (failure instanceof SettingsError) {
      if (failure.libraries.length) impact.value = failure
      else error.value = failure.message
    }
  } finally { busy.value = null }
}
</script>

<template>
  <form :id="service" class="settings-card" :aria-label="meta.title" @submit.prevent="run('save')">
    <div class="group-title">
      <span class="service-icon"><component :is="meta.icon" /></span>
      <div><h2>{{ meta.title }}</h2><p>{{ meta.description }}</p></div>
      <span class="state" :class="{ active: saved.api_key }">
        {{ service === 'tavily' ? (saved.enabled ? '联网已开启' : '联网已关闭') : (saved.api_key ? '已配置' : '未配置') }}
      </span>
    </div>
    <fieldset :disabled="!!busy">
      <div class="form-grid">
        <label v-if="service !== 'tavily'" class="wide">Base URL
          <input v-model="draft.base_url" type="url" autocomplete="off" spellcheck="false"
                 placeholder="https://api.example.com/v1" required />
        </label>
        <div class="key-field">
          <div class="key-label">
            <label :for="service+'-key'">API Key</label>
            <button v-if="saved.api_key" type="button" class="text-button"
                    @click="clear = !clear; key = ''">{{ clear ? '撤销清除' : '清除密钥' }}</button>
          </div>
          <div class="key-input">
            <input :id="service+'-key'" v-model="key" :disabled="clear" :type="visible ? 'text' : 'password'"
                   :placeholder="clear ? '保存后清除密钥' : saved.api_key || '请输入密钥'"
                   autocomplete="new-password" spellcheck="false" />
            <button type="button" :disabled="!key" :aria-label="visible ? '隐藏新密钥' : '显示新密钥'"
                    @click="visible = !visible"><EyeOff v-if="visible" /><Eye v-else /></button>
          </div>
        </div>
        <label v-if="service !== 'tavily'">模型名称
          <input v-model="draft.model" placeholder="请输入模型名称" required />
        </label>
      </div>
      <div class="params">
        <template v-if="service === 'llm'">
          <label>温度<input v-model.number="draft.temperature" type="number" min="0" max="2" step="any" required /></label>
          <label>最大输出（tokens）<input v-model.number="draft.max_tokens" type="number" min="1" required /></label>
          <label>超时（秒）<input v-model.number="draft.timeout" type="number" min="1" max="600" required /></label>
          <label class="check"><input v-model="draft.enable_thinking" type="checkbox" />开启思考模式</label>
        </template>
        <template v-else-if="service === 'embedding'">
          <label>批量大小<input v-model.number="draft.batch_size" type="number" min="1" required /></label>
          <label>向量维度<output>{{ dimension ? dimension+' 维' : '测试后自动探测' }}</output></label>
        </template>
        <label v-else-if="service === 'rerank'">保留结果数（Top N）
          <input v-model.number="draft.top_n" type="number" min="1" required />
        </label>
        <template v-else>
          <label>结果数<input v-model.number="draft.max_results" type="number" min="1" max="20" required /></label>
          <label>搜索深度<select v-model="draft.search_depth">
            <option value="basic">基础</option><option value="advanced">深度</option>
          </select></label>
        </template>
      </div>
      <p v-if="check?.rebuild_required?.length" class="warning">
        保存前需确认索引变更，涉及 {{ check.rebuild_required.join('、') }}。
      </p>
    </fieldset>
    <div class="actions">
      <div class="feedback" aria-live="polite">
        <p v-if="error" role="alert">{{ error }}</p>
        <span v-else-if="success" class="ok"><Check />{{ success }}</span>
        <span v-else-if="dirty">有未保存的更改</span>
        <time v-if="tested" :datetime="tested">上次成功 {{ localTime(tested) }}</time>
      </div>
      <button type="button" class="secondary" :disabled="!!busy || !available" @click="run('test')">
        <PlugZap />{{ busy === 'test' ? '测试中…' : '测试连接' }}
      </button>
      <button class="primary" :disabled="!!busy || (!dirty && !check)">
        {{ busy === 'save' ? '保存中…' : '保存' }}
      </button>
    </div>
    <Teleport v-if="impact" to="body">
      <RebuildDialog :names="impact.libraries" :count="impact.count"
        @cancel="impact=undefined" @confirm="run('save',true)" />
    </Teleport>
  </form>
</template>
