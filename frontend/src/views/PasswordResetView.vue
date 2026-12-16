<script setup lang="ts">
import { computed, ref } from 'vue'
import { api } from '../api/client'

const password = ref('')
const error = ref('')
const done = ref(false)
const busy = ref(false)
const token = computed(() => decodeURIComponent(window.location.hash.replace(/^#/, '')))

async function submit() {
  error.value = ''
  if (!token.value) {
    error.value = '重置链接已失效，请联系管理员重新签发'
    return
  }
  busy.value = true
  try {
    await api('/api/v1/auth/password/reset', 'POST', { token: token.value, password: password.value })
    done.value = true
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="gate">
    <form class="gate-card" @submit.prevent="submit">
      <h1>重置密码</h1>
      <p v-if="done" role="status">口令已更新，请使用新口令登录。</p>
      <template v-else>
        <label>新口令<input v-model="password" type="password" autocomplete="new-password" required /></label>
        <p v-if="error" role="alert">{{ error }}</p>
        <button class="gate-submit" :disabled="busy">{{ busy ? '提交中…' : '更新口令' }}</button>
      </template>
      <RouterLink class="hint" to="/login">返回登录</RouterLink>
    </form>
  </main>
</template>
