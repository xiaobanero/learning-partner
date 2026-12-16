<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'

const auth = useAuth()
const router = useRouter()
const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)

onMounted(async () => {
  if (!auth.ready) {
    try { await auth.load() } catch { error.value = '无法读取登录状态' }
  }
})

async function submit() {
  error.value = ''
  busy.value = true
  try {
    await auth.login(username.value.trim(), password.value)
    await router.push('/')
  } catch (failure) {
    error.value = (failure as Error).message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="gate">
    <section v-if="!auth.ready" class="gate-card"><p>正在读取登录状态…</p></section>
    <form v-else-if="auth.mode === 'public'" class="gate-card" @submit.prevent="submit">
      <h1>学习搭子 · 登录</h1>
      <label>用户名<input v-model="username" name="username" autocomplete="username" required /></label>
      <label>口令<input v-model="password" name="password" type="password" autocomplete="current-password" required /></label>
      <p v-if="error" role="alert">{{ error }}</p>
      <button class="gate-submit" :disabled="busy">{{ busy ? '登录中…' : '登录' }}</button>
      <p class="hint">忘记口令？请联系管理员</p>
    </form>
    <section v-else class="gate-card">
      <h1>学习搭子 · 登录</h1>
      <p>这台电脑已经是本机管理员，无需再次登录。</p>
      <RouterLink class="gate-submit" to="/">返回首页</RouterLink>
    </section>
  </main>
</template>
