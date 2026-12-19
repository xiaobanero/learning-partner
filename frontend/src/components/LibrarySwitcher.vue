<script setup lang="ts">
import { onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronDown, LibraryBig } from 'lucide-vue-next'
import { useLibraries } from '../stores/libraries'

const store = useLibraries()
const route = useRoute()
const router = useRouter()

async function sync() {
  const id = route.name==='知识库详情' ? String(route.params.id) : undefined
  if (await store.refresh(id) === false) await router.replace('/libraries')
}
function change(event:Event) {
  const id = (event.target as HTMLSelectElement).value
  if (route.path === '/') {
    store.select(id)
    return
  }
  void router.push('/libraries/'+id)
}
watch(()=>route.path,sync,{immediate:true})
onMounted(()=>window.addEventListener('focus',sync))
onUnmounted(()=>window.removeEventListener('focus',sync))
</script>

<template>
  <label class="library">
    <LibraryBig />
    <select :value="store.current?.id || ''" aria-label="切换知识库" :disabled="!store.items.length"
      @change="change">
      <option value="" disabled>{{ store.error ? '读取失败' : '选择知识库' }}</option>
      <option v-for="item in store.items" :key="item.id" :value="item.id">{{ item.name }}</option>
    </select>
    <ChevronDown />
  </label>
</template>

<style scoped>
.library { display:flex; align-items:center; position:relative; min-width:0; color:var(--action); }
select {
  appearance:none; background:var(--action-soft); border:1px solid var(--chip-line); color:var(--chip-text);
  font:inherit; font-size:14px; height:36px; padding:0 30px 0 37px; border-radius:8px;
  width:clamp(154px,14vw,215px); min-width:0; text-overflow:ellipsis; cursor:pointer;
}
select:disabled { color:var(--subtle); cursor:default; }
select:focus-visible { outline:2px solid var(--action); }
svg { position:absolute; left:10px; pointer-events:none; }
svg:last-child { left:auto; right:10px; }
@media (max-width:735px) { select { width:min(154px,42vw) } }
</style>
