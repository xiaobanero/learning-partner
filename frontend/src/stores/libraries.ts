import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { requestLibraries, type Library } from '../api/libraries'
import { useAuth } from './auth'

const key = 'study-buddy.libraryId'

export const useLibraries = defineStore('libraries', () => {
  const items = ref<Library[]>([])
  const selected = ref('')
  const current = computed(() => items.value.find(item=>item.id===selected.value))
  const loading = ref(true)
  const error = ref('')
  const notice = ref('')
  const denied = ref(false)
  let version = 0

  function select(id:string) {
    selected.value = id
    if (id) localStorage.setItem(key,id)
    else localStorage.removeItem(key)
  }

  async function refresh(requested?:string) {
    const ticket = ++version
    const auth = useAuth()
    if (!auth.ready) await auth.load().catch(() => { auth.ready = true })
    try {
      const rows = await requestLibraries()
      if (ticket !== version) return
      items.value = rows
      error.value = ''
      denied.value = false
      const id = requested || localStorage.getItem(key) || ''
      if (id && !rows.some(row => row.id===id)) {
        if (auth.mode === 'public' && auth.user?.role !== 'admin') {
          notice.value = '访问受限'
          denied.value = true
        } else notice.value = '该知识库已不可用，请选择其他知识库。'
        select('')
        return false
      }
      select(id)
      if (requested) notice.value = ''
      return true
    } catch (failure) {
      if (ticket !== version) return
      items.value = []
      error.value = (failure as Error).message
    } finally {
      if (ticket === version) loading.value = false
    }
  }
  function forget(id:string) {
    ++version
    items.value = items.value.filter(item=>item.id!==id)
    if (selected.value===id) select('')
  }
  return { items, current, loading, error, notice, denied, select, refresh, forget }
})
