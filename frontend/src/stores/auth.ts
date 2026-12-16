import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/client'

export interface Account {
  id: string
  username: string
  role: 'admin' | 'member'
}

interface Status {
  mode: 'local' | 'public'
  authenticated: boolean
  user: Account | null
}

export const useAuth = defineStore('auth', () => {
  const mode = ref<Status['mode'] | ''>('')
  const user = ref<Account | null>(null)
  const ready = ref(false)
  const isAdmin = computed(() => user.value?.role === 'admin')

  async function load() {
    const data = await api<Status>('/api/v1/auth/status')
    mode.value = data.mode
    user.value = data.authenticated ? data.user : null
    ready.value = true
    return data
  }

  async function login(username: string, password: string) {
    const data = await api<{ user: Account }>('/api/v1/auth/login', 'POST', { username, password })
    user.value = data.user
    mode.value = 'public'
    ready.value = true
    return data.user
  }

  async function logout() {
    await api('/api/v1/auth/logout', 'POST', {})
    user.value = null
  }

  return { mode, user, ready, isAdmin, load, login, logout }
})
