<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { CircleAlert } from 'lucide-vue-next'

defineProps<{names:string[]; count:number}>()
const emit = defineEmits<{cancel:[]; confirm:[]}>()
const modal = ref<HTMLDialogElement>()
const checked = ref(false)
onMounted(() => modal.value?.showModal())

function finish(confirmed:boolean) {
  modal.value?.close()
  if (confirmed) emit('confirm')
  else emit('cancel')
}
</script>

<template>
  <dialog ref="modal" class="kb-dialog" aria-label="确认索引变更" @cancel.prevent="finish(false)">
    <h2><CircleAlert />确认索引变更</h2>
    <p>影响 {{ names.length }} 个知识库，共 {{ count }} 篇文档。</p>
    <p class="scope">{{ names.join('、') }}</p>
    <p v-if="!count">预计 0 秒，空库没有需要重新处理的文档。</p>
    <p v-else>耗时取决于文档长度和向量服务速度，暂无历史处理速度可供估算。</p>
    <p>保存后标记为待重建。完成重建前，检索仍使用当前索引参数。</p>
    <label class="check"><input v-model="checked" type="checkbox" />我知道需要重建索引</label>
    <footer>
      <button type="button" autofocus @click="finish(false)">取消</button>
      <button class="kb-primary" type="button" :disabled="!checked" @click="finish(true)">确认保存</button>
    </footer>
  </dialog>
</template>

<style scoped>
h2 svg { color: var(--warning); }
.scope { max-height: 120px; overflow-y:auto; padding: 10px; background: var(--surface-muted); border-radius: 8px; }
.check { display: flex; align-items: center; gap: 6px; font-size: 14px; margin-top: 16px; }
input { accent-color: var(--action); width: 16px; height: 16px; margin:0; }
</style>
