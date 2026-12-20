<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { BookOpen, Menu, Monitor, PanelLeftClose,
  PanelLeftOpen, Search, X } from 'lucide-vue-next'
import { groups } from '../router/features'
import { api, isHealthy } from '../api/client'
import { searchPalette } from '../api/palette'
import { onboardingStatus } from '../api/onboarding'
import { useAuth } from '../stores/auth'
import { useTheme } from '../stores/theme'
import { modelStatus, requestSettings } from '../api/settings'
import { getWechatStatus } from '../api/wechat'
import CommandPalette from './CommandPalette.vue'
import FeatureIcon from './FeatureIcon.vue'
import LibrarySwitcher from './LibrarySwitcher.vue'
import ThemeSwitcher from './ThemeSwitcher.vue'
import {
  buildRows, confirmOpen, createFocusMemory, createPaletteSearch, matchPages, pageCommands,
  paletteKey, searchHref, shellEscape, shortcutOpens, stepGroup, stepSelection,
  type PaletteDocument, type PaletteRow, type PaletteSnippet,
} from './commandPalette'

const route = useRoute()
const router = useRouter()
const auth = useAuth()
const theme = useTheme()
const modeLabel = computed(() => auth.mode === 'public' ? '公网模式' : '本机模式')
const wechatTitle = computed(() => {
  if (!auth.isAdmin) return '查看我的微信记录'
  const labels: Record<string, string> = {
    CONNECTED: '微信已连接', EXPIRED: '微信会话已过期，请重新扫码', ERROR: '微信连接异常',
    WAITING: '等待扫码确认', SCANED: '已扫码，等待确认',
  }
  return labels[wechatState.value] || '微信未连接'
})
const collapsed = ref(false)
const menuOpen = ref(false)
const menuButton = ref<HTMLButtonElement>()
const closeButton = ref<HTMLButtonElement>()
const railButton = ref<HTMLButtonElement>()
const content = ref<HTMLElement>()
const offline = ref(false)
const wechatState = ref('')
const waiting = ref(false)
const paletteOpen = ref(false)
const paletteQuery = ref('')
const paletteLoading = ref(false)
const paletteActive = ref(0)
const paletteDocuments = ref<PaletteDocument[]>([])
const paletteSnippets = ref<PaletteSnippet[]>([])
const documentError = ref('')
const snippetError = ref('')
const actionError = ref('')
const focusMemory = createFocusMemory()
const narrow = window.matchMedia('(max-width: 959px)')
const visiblePages = computed(() => matchPages(pageCommands(auth.user?.role), paletteQuery.value))
const paletteRows = computed(() => buildRows(
  visiblePages.value, paletteDocuments.value, paletteSnippets.value,
))
const paletteSearch = createPaletteSearch(async (query, signal) => {
  try {
    const data = await searchPalette(query, signal)
    return {
      documents: data.documents,
      snippets: data.snippets,
      documentError: data.document_error || '',
      snippetError: data.snippet_error || '',
    }
  } catch (error) {
    if (signal.aborted) throw error
    const message = error instanceof Error ? error.message : '搜索失败'
    return { documents: [], snippets: [], documentError: message, snippetError: message }
  }
})
function resetMenu() { menuOpen.value = false }
function toggleRail() {
  collapsed.value = !collapsed.value
  void nextTick(() => railButton.value?.focus())
}
async function toggleMenu(open: boolean) {
  menuOpen.value = open
  await nextTick()
  if (menuOpen.value !== open) return
  ;(open ? closeButton : menuButton).value?.focus()
}
function openPalette() {
  const current = document.activeElement
  focusMemory.capture(current instanceof HTMLElement ? current : null)
  paletteOpen.value = true
  paletteQuery.value = ''
  paletteDocuments.value = []
  paletteSnippets.value = []
  documentError.value = ''
  snippetError.value = ''
  actionError.value = ''
  paletteLoading.value = false
  paletteActive.value = 0
}
function closePalette() {
  paletteOpen.value = false
  paletteSearch.close()
  void nextTick(() => focusMemory.restore())
}
function onPaletteInput(value: string) {
  paletteQuery.value = value
  actionError.value = ''
  paletteActive.value = 0
  paletteDocuments.value = []
  paletteSnippets.value = []
  documentError.value = ''
  snippetError.value = ''
  if (!value.trim()) {
    paletteSearch.close()
    paletteLoading.value = false
    return
  }
  paletteLoading.value = true
  paletteSearch.schedule(value.trim(), result => {
    if (!paletteOpen.value) return
    paletteDocuments.value = result.documents
    paletteSnippets.value = result.snippets
    documentError.value = result.documentError
    snippetError.value = result.snippetError
    paletteLoading.value = false
  })
}
async function activate(row?: PaletteRow) {
  if (!row || !paletteOpen.value) return
  const allowed = row.group !== '页面' || pageCommands(auth.user?.role).some(item => item.path === row.href)
  const outcome = await confirmOpen(
    row, allowed, id => api('/api/v1/documents/' + encodeURIComponent(id)),
  )
  if (!paletteOpen.value) return
  if (outcome.error) {
    actionError.value = outcome.error
    return
  }
  closePalette()
  await router.push(outcome.href || row.href)
}
function openInSearch() {
  const href = searchHref(paletteQuery.value.trim())
  closePalette()
  void router.push(href)
}
function onWindowKey(event: KeyboardEvent) {
  if (!paletteOpen.value) {
    if (!shortcutOpens(event, route.path)) return
    event.preventDefault()
    openPalette()
    return
  }
  const action = paletteKey(event)
  if (action === 'ignore') return
  event.preventDefault()
  event.stopPropagation()
  if (action === 'close') {
    closePalette()
    return
  }
  if (action === 'down') {
    paletteActive.value = stepSelection(paletteActive.value, 1, paletteRows.value.length)
  } else if (action === 'up') {
    paletteActive.value = stepSelection(paletteActive.value, -1, paletteRows.value.length)
  } else if (action === 'tab') {
    paletteActive.value = stepGroup(paletteRows.value, paletteActive.value)
  } else if (action === 'enter') {
    void activate(paletteRows.value[paletteActive.value])
  }
}
function onShellEscape(event: KeyboardEvent) {
  if (shellEscape(paletteOpen.value, menuOpen.value) !== 'menu') return
  event.stopPropagation()
  void toggleMenu(false)
}
onMounted(async () => {
  theme.init()
  window.addEventListener('keydown', onWindowKey, true)
  narrow.addEventListener('change', resetMenu)
  offline.value = !(await isHealthy())
  if (!auth.ready) await auth.load().catch(() => undefined)
  if (!offline.value && auth.isAdmin && route.path !== '/settings') {
    void requestSettings().catch(() => undefined)
  }
  if (auth.isAdmin) {
    void getWechatStatus().then(snapshot => {
      wechatState.value = snapshot.state || snapshot.phase || ''
    }).catch(() => undefined)
  }
  if (auth.user?.role === 'member') {
    waiting.value = Boolean((await onboardingStatus().catch(() => null))?.waiting)
  }
})
onUnmounted(() => {
  window.removeEventListener('keydown', onWindowKey, true)
  narrow.removeEventListener('change', resetMenu)
})
watch(() => route.path, async (_, old) => {
  resetMenu()
  if (!old) return
  await nextTick()
  const current = document.activeElement
  if (paletteOpen.value || (current instanceof HTMLElement && current.closest('header'))) return
  content.value?.focus()
})
</script>

<template>
  <div class="shell" :class="{ compact: collapsed, opened: menuOpen }" @keydown.esc="onShellEscape">
    <header :inert="menuOpen">
      <button ref="menuButton" class="small-only" aria-label="打开导航" @click="toggleMenu(true)"><Menu /></button>
      <RouterLink class="brand" to="/">
        <span class="mark"><BookOpen /></span>学习搭子
      </RouterLink>
      <button ref="railButton" class="desk" type="button"
              :aria-label="collapsed ? '展开侧栏' : '收起侧栏'"
              :aria-expanded="!collapsed" @click="toggleRail">
        <PanelLeftOpen v-if="collapsed" /><PanelLeftClose v-else />
      </button>
      <LibrarySwitcher />
      <button class="command" type="button" title="搜索或跳转" @click="openPalette">
        <Search />搜索或跳转<kbd>Ctrl K</kbd>
      </button>
      <RouterLink v-if="auth.isAdmin" class="status" to="/settings" :class="{ ready:modelStatus.ready }"
                  :title="modelStatus.title">模型</RouterLink>
      <RouterLink class="channel-status" :class="{ ready: wechatState === 'CONNECTED', failed: wechatState === 'EXPIRED' || wechatState === 'ERROR' }"
                  :to="auth.isAdmin ? '/wechat' : '/qa?channel=wechat'" :title="wechatTitle">微信</RouterLink>
      <ThemeSwitcher compact />
    </header>
    <div v-if="menuOpen" class="shade" @click="toggleMenu(false)" />
    <aside>
      <button ref="closeButton" class="small-only" aria-label="关闭导航" @click="toggleMenu(false)"><X /></button>
      <nav aria-label="主要功能">
        <section v-for="group in groups" :key="group.label">
          <h2>{{ group.label }}</h2>
          <RouterLink v-for="item in group.items" :key="item.path" :to="item.path"
                      :class="{'router-link-active':item.path==='/libraries' && route.name==='知识库详情'}"
                      :title="item.title" :aria-label="item.title" @click="resetMenu">
            <FeatureIcon :path="item.path" /><span>{{ item.title }}</span>
          </RouterLink>
        </section>
      </nav>
      <div class="mode" :title="modeLabel"><Monitor /><span>{{ modeLabel }}</span></div>
    </aside>
    <main ref="content" tabindex="-1" :inert="menuOpen">
      <p v-if="offline" role="alert">本机服务不可用，请检查服务后刷新页面。</p>
      <p v-if="waiting && route.path !== '/onboarding'">等待管理员完成设置</p>
      <slot />
    </main>
    <CommandPalette v-if="paletteOpen" :query="paletteQuery" :loading="paletteLoading"
                    :active="paletteActive" :pages="visiblePages" :documents="paletteDocuments"
                    :snippets="paletteSnippets" :document-error="documentError"
                    :snippet-error="snippetError" :action-error="actionError"
                    @input="onPaletteInput" @activate="activate" @search="openInSearch"
                    @close="closePalette" />
  </div>
</template>

<style scoped>
.channel-status { display: flex; align-items: center; color: var(--subtle); font-size: 13px; gap: 7px; }
.channel-status::before {
  content: ''; width: 7px; height: 7px; border-radius: 50%; background: var(--line-strong);
}
.channel-status.ready::before { background: var(--success); }
.channel-status.failed::before { background: var(--danger); }
@media (max-width: 735px) { .channel-status { display: none; } }
</style>
