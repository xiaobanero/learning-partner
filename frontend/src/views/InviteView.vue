<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api/client'
import { useAuth } from '../stores/auth'

const router = useRouter()
const auth = useAuth()
const username = ref('')
const password = ref('')
const status = ref('')
const error = ref('')
const busy = ref(false)
const token = computed(() => decodeURIComponent(window.location.hash.replace(/^#/, '')))
const usable = computed(() => status.value === 'usable')
const dead = computed(() => ['used', 'revoked', 'expired'].includes(status.value))

onMounted(async () => {
  if (!token.value) {
    error.value = '请联系管理员重新发出邀请'
    return
  }
  try {
    const data = await api<{ status: string }>('/api/v1/auth/invites/preview', 'POST', { token: token.value })
    status.value = data.status
    if (data.status === 'library_gone') error.value = '请联系管理员重新发出邀请'
  } catch {
    error.value = '请联系管理员重新发出邀请'
  }
})

async function submit() {
  error.value = ''
  busy.value = true
  try {
    await api('/api/v1/auth/invites/redeem', 'POST', {
      token: token.value, username: username.value.trim(), password: password.value,
    })
    await auth.load()
    await router.push('/libraries')
  } catch (failure) {
    error.value = (failure as Error).message || '请联系管理员重新发出邀请'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="gate">
    <form class="gate-card" @submit.prevent="submit">
      <h1>接受邀请</h1>
      <p>为你的账号设置用户名与口令</p>
      <p v-if="dead" role="status">失效</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <template v-if="usable">
        <label>用户名<input v-model="username" autocomplete="username" required /></label>
        <label>口令<input v-model="password" type="password" autocomplete="new-password" required /></label>
        <button class="gate-submit" :disabled="busy">{{ busy ? '激活中…' : '激活并进入' }}</button>
      </template>
    </form>
  </main>
</template>
