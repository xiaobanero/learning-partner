<script setup lang="ts">
import { ref } from 'vue'
import { api } from '../api/client'

const current = ref('')
const next = ref('')
const error = ref('')
const message = ref('')
const busy = ref(false)

async function submit() {
  error.value = message.value = ''
  busy.value = true
  try {
    await api('/api/v1/auth/password/change', 'POST', {
      current_password: current.value,
      new_password: next.value,
    })
    current.value = next.value = ''
    message.value = '口令已更新，请重新登录'
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form class="settings-card" @submit.prevent="submit">
    <h2>修改口令</h2>
    <div class="form-grid">
      <label>当前口令<input v-model="current" type="password" autocomplete="current-password" required /></label>
      <label>新口令<input v-model="next" type="password" autocomplete="new-password" required /></label>
    </div>
    <div class="actions">
      <div class="feedback" aria-live="polite">
        <p v-if="error" role="alert">{{ error }}</p>
        <span v-else>{{ message }}</span>
      </div>
      <button class="primary" :disabled="busy">{{ busy ? '提交中…' : '更新口令' }}</button>
    </div>
  </form>
</template>
