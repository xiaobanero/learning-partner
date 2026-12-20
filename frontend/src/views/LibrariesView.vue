<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, BookMarked, Download, FileText, Layers3, Network,
  Pencil, Plus, Trash2, X } from 'lucide-vue-next'
import { requestLibraries, LibraryError, type Library } from '../api/libraries'
import { localTime, requestSettings } from '../api/settings'
import { useAuth } from '../stores/auth'
import { useLibraries } from '../stores/libraries'
import RebuildDialog from '../components/RebuildDialog.vue'
import LibraryDocumentsView from './LibraryDocumentsView.vue'

const store = useLibraries()
const auth = useAuth()
const member = computed(() => auth.user?.role === 'member')
const route = useRoute()
const router = useRouter()
const detail = computed(()=>String(route.params.id || ''))
const shown = computed(()=>store.items.filter(item=>!detail.value || item.id===detail.value))
const mode = ref<'新建'|'编辑'|'删除'>('新建')
const modal = ref<HTMLDialogElement>()
const target = ref<Library>()
const draft = ref({name:'',description:'',chunk_size:1000,overlap:120})
const impact = ref<LibraryError>()
const error = ref('')
const busy = ref(false)
const needsModel = ref(false)
const defaults = ref('')

async function open(action:typeof mode.value, item?:Library) {
  if (busy.value) return
  mode.value = action
  target.value = item
  error.value = defaults.value = store.notice = ''
  needsModel.value = false
  if (item) {
    const {chunk_size, overlap} = item.pending || item.active
    draft.value = {name:item.name, description:item.description, chunk_size, overlap}
  } else {
    busy.value = true
    try {
      const {embedding,retrieval} = await requestSettings()
      needsModel.value = !embedding.dimension || !embedding.api_key
      defaults.value = embedding.model+' · '+embedding.dimension+' 维'
      draft.value = {name:'',description:'',chunk_size:retrieval.chunk_size,overlap:retrieval.overlap}
    } catch (failure) {
      error.value = (failure as Error).message
      needsModel.value = true
    } finally { busy.value = false }
  }
  await nextTick()
  modal.value?.showModal()
}

async function submit(confirmed=false) {
  if (busy.value) return
  const id = target.value?.id || ''
  busy.value = true
  error.value = ''
  impact.value = undefined
  try {
    if (mode.value==='删除') {
      await requestLibraries<null>(id,'DELETE')
      store.forget(id)
      modal.value?.close()
      if (detail.value) await router.replace('/libraries')
    } else {
      const fields = {...draft.value, ...(confirmed ? {confirm_rebuild:true} : {})}
      await requestLibraries<Library>(id,id?'PATCH':'POST',fields)
      modal.value?.close()
      await store.refresh(detail.value)
    }
  } catch (failure) {
    if (failure instanceof LibraryError && failure.names.length) impact.value = failure
    else if (failure instanceof LibraryError && [403,404,410].includes(failure.status)) {
      modal.value?.close()
      await store.refresh(detail.value)
      store.notice = '该知识库已不可用，请选择其他知识库。'
      await router.replace('/libraries')
    } else error.value = (failure as Error).message
  } finally { busy.value = false }
}
</script>

<template>
  <div class="page libraries">
    <div v-if="!detail" class="heading">
      <div>
        <h1>知识库</h1>
        <p v-if="store.items.length">共 {{ store.items.length }} 个知识库</p>
      </div>
      <button v-if="!member" class="kb-primary" :disabled="busy" @click="open('新建')"><Plus />新建知识库</button>
    </div>
    <RouterLink v-else class="return" to="/libraries"><ArrowLeft />全部知识库</RouterLink>
    <p v-if="store.notice === '访问受限'" role="alert">
      访问受限
      <button type="button" @click="store.notice = ''">返回知识库</button>
    </p>
    <p v-else-if="store.notice" role="alert">{{ store.notice }}</p>
    <div v-if="store.error" role="alert">
      {{ store.error }}<button @click="store.refresh(detail)">重新加载</button>
    </div>
    <p v-else-if="store.loading || (detail && !shown.length)" role="status">正在读取知识库…</p>
    <section v-else-if="!shown.length" class="empty">
      <svg viewBox="0 0 200 125" aria-hidden="true" stroke-linejoin="round" stroke-linecap="round">
        <ellipse cx="100" cy="107" rx="87" ry="8" fill="#e3edfe"/>
        <g stroke="#3970d7" stroke-width="2">
          <rect x="43" y="28" width="29" height="74" rx="5" fill="#c6dbff"/>
          <rect x="72" y="16" width="32" height="86" rx="5" fill="#6495ef"/>
          <path d="M50 40h15m-15 5h15m-15 44h15" />
          <path d="M80 28h16M80 86h16m-16 6h16" stroke="white"/>
          <g transform="rotate(-17 131 71)">
            <rect x="117" y="33" width="28" height="70" rx="4" fill="#fff"/>
            <path d="M123 44h16m-16 47h16"/>
            <path d="M126 53h10v18l-5-4-5 4Z" fill="#ffbc52" stroke="#efa130"/>
          </g>
          <path d="M33 102h134M163 27v14m-7-7h14M24 59v8m-4-4h8"/>
        </g>
      </svg>
      <h2>{{ member ? '暂无可访问的知识库' : '还没有知识库' }}</h2>
      <p v-if="member">请联系管理员授予知识库。</p>
      <p v-else>按学习主题新建知识库，每个库都有独立的资料和索引。</p>
    </section>
    <div v-else class="catalog" :class="{detail}">
      <article v-for="item in shown" :key="item.id" :aria-label="item.name"
        :class="{chosen:!detail && store.current?.id===item.id}">
        <div class="row">
          <span class="cover"><BookMarked /></span>
          <component :is="detail ? 'h1' : 'h2'" :title="item.name">{{ item.name }}</component>
          <span v-if="!detail && store.current?.id===item.id" class="current">当前</span>
          <span class="state" :class="{pending:item.pending, ready:!item.pending && item.doc_count > 0}">
            {{ item.pending ? '待重建' : (item.doc_count > 0 ? '已就绪' : '空库') }}
          </span>
        </div>
        <p class="description">{{ item.description || '暂无说明' }}</p>
        <div class="stats">
          <span><FileText />文档<strong>{{ item.doc_count }}</strong></span>
          <span><Layers3 />片段<strong>{{ item.chunk_count }}</strong></span>
          <span><Network />实体<strong>{{ item.entity_count }}</strong></span>
        </div>
        <template v-if="detail">
          <template v-for="(config,i) in [item.active,item.pending]" :key="i">
            <section v-if="config" class="snapshot" :class="{future:i}">
              <h3>{{ i ? '待重建参数' : '当前生效参数' }}</h3>
              <dl>
                <div><dt>向量模型</dt><dd>{{ config.embedding_model }}</dd></div>
                <div><dt>配置版本</dt><dd>{{ config.provider_version }}</dd></div>
                <div><dt>向量维度</dt><dd>{{ config.dimension }} 维</dd></div>
                <div><dt>切块长度</dt><dd>{{ config.chunk_size }} 字符</dd></div>
                <div><dt>重叠长度</dt><dd>{{ config.overlap }} 字符</dd></div>
              </dl>
            </section>
          </template>
        </template>
        <footer>
          <time :datetime="item.updated_at">更新于 {{ localTime(item.updated_at).slice(0,16) }}</time>
          <button @click="open('编辑',item)"><Pencil />编辑</button>
          <RouterLink v-if="!member" class="export-link" :to="'/settings/data?kb='+item.id"
            title="导出该知识库"><Download />导出</RouterLink>
          <button v-else disabled title="仅管理员可导出"><Download />导出</button>
          <button class="delete" @click="open('删除',item)"><Trash2 />删除</button>
          <RouterLink v-if="!detail" :to="'/libraries/'+item.id">进入<ArrowRight /></RouterLink>
        </footer>
      </article>
      <LibraryDocumentsView v-if="detail" :library-id="detail" :can-edit="!member" />
    </div>

    <dialog ref="modal" class="kb-dialog" :aria-label="mode+'知识库'"
      @cancel="busy && $event.preventDefault()">
      <form @submit.prevent="submit()">
        <h2>{{ mode }}知识库</h2>
        <p v-if="mode==='删除'">确认删除「{{ target?.name }}」？删除后将无法从列表或原链接访问该知识库。</p>
        <template v-else-if="needsModel">
          <p>新建前，请先在系统设置中测试并保存向量模型。</p>
        </template>
        <template v-else>
          <label>知识库名称
            <input v-model.trim="draft.name" autofocus required maxlength="100" placeholder="例如，考研英语" />
          </label>
          <label>说明（选填）
            <textarea v-model="draft.description" rows="3" maxlength="1000" placeholder="简要说明收录的资料或学习目标" />
          </label>
          <div class="sizes">
            <label>切块长度（字符）<input v-model.number="draft.chunk_size" type="number" min="1" required /></label>
            <label>重叠长度（字符）<input v-model.number="draft.overlap" type="number" min="0" required /></label>
          </div>
          <p>{{ target ? '修改切块参数需要重建索引。' : '向量模型 · '+defaults }}</p>
        </template>
        <p v-if="error" role="alert">{{ error }}</p>
        <footer>
          <button type="button" :autofocus="mode==='删除'" :disabled="busy" @click="modal?.close()">取消</button>
          <RouterLink v-if="needsModel" class="kb-primary" to="/settings">前往系统设置</RouterLink>
          <button v-else class="kb-primary" :class="{danger:mode==='删除'}"
            :disabled="busy || (mode!=='删除' && !draft.name.trim())">
            {{ mode==='删除' ? '确认删除' : mode==='编辑' ? '保存' : '创建' }}
          </button>
        </footer>
        <button v-if="mode!=='删除'" class="close" type="button" aria-label="关闭"
          :disabled="busy" @click="modal?.close()"><X /></button>
      </form>
    </dialog>
    <RebuildDialog v-if="impact" :names="impact.names" :count="impact.count"
      @cancel="impact=undefined" @confirm="submit(true)" />
  </div>
</template>

<style scoped>
.libraries { overflow-wrap: anywhere; }
.heading, .row, article footer, article footer > *, .stats span, .stats, .sizes {
  display: flex; align-items: center;
}
.heading { justify-content: space-between; margin-bottom: 26px; }
.heading p, .description, .documents p, .empty p { font-size: 14px; color: var(--subtle); margin-top: 7px; line-height: 1.7; }
.return { color: var(--action); gap: 7px; font-size: 14px; width: fit-content; margin-bottom: 20px; }
.catalog { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 22px; }
.detail { grid-template-columns: minmax(0,1fr); }
article, .documents, .empty {
  background: var(--surface); padding: 24px; border-radius: 16px; border: 1px solid var(--line);
  box-shadow: 0 3px 9px var(--shadow);
}
article { display:flex; flex-direction:column; padding-bottom: 14px; }
.chosen { border-color:var(--focus); box-shadow:0 4px 14px var(--shadow); }
.row { gap: 12px; }
.row h2, .empty h2 { font-size:19px; }
.cover { display:grid; place-items:center; flex:none; width:44px; height:44px; background:var(--action-soft); color:var(--action); border-radius:12px; }
.cover svg { width:24px; height:24px; }
article:nth-child(3n+2) .cover { color:var(--teal); background:var(--teal-bg); }
article:nth-child(3n) .cover { color:var(--purple); background:var(--purple-bg); }
.current, .state { font-size:12px; padding:4px 9px; border-radius:20px; white-space:nowrap; }
.current { color:var(--action); background:var(--action-soft); }
.state { color:var(--subtle); background:var(--surface-muted); margin-left:auto; }
.pending { color:var(--warning); background:var(--warning-bg); }
.ready { color:var(--success); background:var(--success-bg); }
.description { margin:16px 0 20px; white-space:pre-wrap; }
.catalog:not(.detail) :is(.description,h2) { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.stats { margin-top:auto; justify-content:space-evenly; background:var(--surface-muted); padding:18px 0; border-radius:10px; }
.stats span { justify-content:center; gap:7px; width:33%; color:var(--subtle); font-size:14px; }
.stats span + span { border-left:1px solid var(--line); }
.stats svg, article footer svg, .documents button svg { width:16px; height:16px; }
.stats strong { color:var(--text); font-size:18px; margin-left:3px; }
article footer { margin-top:14px; gap:6px; flex-wrap:wrap; }
article footer > * { gap:5px; }
article footer button:disabled { color:var(--text-muted); opacity:.85; }
article footer time { color:var(--subtle); font-size:12px; margin-right:auto; }
article footer a { color:var(--action); font-size:14px; font-weight:600; padding:8px; border-radius:8px; }
article footer a:hover { background:var(--action-soft); }
.delete:hover { color:var(--danger); background:var(--danger-bg); }
.snapshot { margin-top:22px; padding:8px; }
.snapshot h3 { font-size:15px; }
.future h3 { color:var(--warning); }
dl { display:grid; grid-template-columns:1.5fr 1.25fr repeat(3,1fr); gap:14px; margin:14px 0 0; }
dt { color:var(--subtle); font-size:13px; }
dd { margin:6px 0 0; font-size:15px; }
.empty, .documents { text-align:center; }
.empty { padding:68px 24px 88px; }
.empty svg { width:186px; margin-bottom:18px; }
.documents { padding-bottom:42px; }
.documents button { gap:7px; margin-left:auto; background:var(--surface-muted); color:var(--text-muted); }
.documents > svg { margin-top:14px; width:42px; height:42px; color:var(--text-muted); }
.kb-dialog label { display:grid; gap:8px; font-size:14px; color:var(--text); margin-top:15px; flex:1; min-width:0; }
.kb-dialog input, .kb-dialog textarea {
  padding:10px 12px; width:100%; min-width:0; border:1px solid var(--line-strong); border-radius:8px; font:inherit;
  color:var(--text); resize:vertical;
}
.kb-dialog :is(input,textarea):focus { outline:2px solid var(--focus); outline-offset:1px; }
.kb-dialog .close { position:absolute; top:20px; right:18px; }
.sizes { gap:15px; }
.danger, .danger:not(:disabled):hover { background:var(--danger); }
@media (max-width:1150px) {
  .catalog { grid-template-columns:minmax(0,1fr); }
}
@media (min-width:1151px) and (max-width:1260px) {
  article footer time { width:100%; }
  article footer a { margin-left:auto; }
}
@media (max-width:670px) {
  article, .documents { padding:16px; }
  .row { gap:7px; }
  .stats svg { display:none; }
  .stats span { gap:3px; }
  article footer time { width:100%; }
  article footer a { margin-left:auto; }
  dl { grid-template-columns:repeat(2,minmax(0,1fr)); }
}
</style>
