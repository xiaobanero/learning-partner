<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { cancelDocument, STATUS_LABEL } from '../api/documents'

const props = defineProps<{ id: string; status: string }>()
const emit = defineEmits<{ done: [] }>()
const label = ref(STATUS_LABEL[props.status] || props.status)
let source: EventSource | undefined
const terminal = new Set(['indexed', 'indexed_partial', 'failed'])

function listen() {
  source?.close()
  label.value = STATUS_LABEL[props.status] || props.status
  if (terminal.has(props.status) || typeof EventSource === 'undefined') return
  source = new EventSource(`/api/v1/documents/${encodeURIComponent(props.id)}/progress`)
  source.addEventListener('meta', event => {
    const data = JSON.parse((event as MessageEvent).data)
    label.value = STATUS_LABEL[data.status] || data.status
    if (terminal.has(data.status)) emit('done')
  })
  source.addEventListener('error', () => emit('done'))
}

async function cancel() {
  await cancelDocument(props.id)
  emit('done')
}

onMounted(listen)
watch(() => [props.id, props.status], listen)
onBeforeUnmount(() => source?.close())
</script>

<template>
  <span class="ingest-progress">
    {{ label }}
    <button v-if="!terminal.has(status)" type="button" @click="cancel">取消</button>
  </span>
</template>
