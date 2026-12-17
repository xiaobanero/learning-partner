<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { BookOpen, Menu, Monitor, Moon, PanelLeftClose,
  PanelLeftOpen, Search, X } from 'lucide-vue-next'
import { groups } from '../router/features'
import { isHealthy } from '../api/client'
import { onboardingStatus } from '../api/onboarding'
import { useAuth } from '../stores/auth'
import { modelStatus, requestSettings } from '../api/settings'
import FeatureIcon from './FeatureIcon.vue'
import LibrarySwitcher from './LibrarySwitcher.vue'

const route = useRoute()
const auth = useAuth()
const modeLabel = computed(() => auth.mode === 'public' ? '公网模式' : '本机模式')
const collapsed = ref(false)
const menuOpen = ref(false)
const menuButton = ref<HTMLButtonElement>()
const closeButton = ref<HTMLButtonElement>()
const content = ref<HTMLElement>()
const offline = ref(false)
const waiting = ref(false)
const narrow = window.matchMedia('(max-width: 959px)')
function resetMenu() { menuOpen.value = false }
async function toggleMenu(open: boolean) {
  menuOpen.value = open
  await nextTick()
  ;(open ? closeButton : menuButton).value?.focus()
}
onMounted(async () => {
  narrow.addEventListener('change', resetMenu)
  offline.value = !(await isHealthy())
  if (!auth.ready) await auth.load().catch(() => undefined)
  if (!offline.value && auth.isAdmin && route.path !== '/settings') {
    void requestSettings().catch(() => undefined)
  }
  if (auth.user?.role === 'member') {
    waiting.value = Boolean((await onboardingStatus().catch(() => null))?.waiting)
  }
})
onUnmounted(() => narrow.removeEventListener('change', resetMenu))
watch(() => route.path, async (_, old) => {
  resetMenu()
  if (old) {
    await nextTick()
    content.value?.focus()
  }
})
</script>

<template>
  <div class="shell" :class="{ compact: collapsed, opened: menuOpen }"
       @keydown.esc="menuOpen && toggleMenu(false)">
    <header :inert="menuOpen">
      <button ref="menuButton" class="small-only" aria-label="打开导航" @click="toggleMenu(true)"><Menu /></button>
      <RouterLink class="brand" to="/">
        <span class="mark"><BookOpen /></span>学习搭子
      </RouterLink>
      <button class="desk" :aria-label="collapsed ? '展开侧栏' : '收起侧栏'"
              :aria-expanded="!collapsed" @click="collapsed = !collapsed">
        <PanelLeftOpen v-if="collapsed" /><PanelLeftClose v-else />
      </button>
      <LibrarySwitcher />
      <button class="command" disabled title="待开发 · 阶段 11"><Search />搜索或跳转<kbd>Ctrl K</kbd></button>
      <RouterLink class="status" to="/settings" :class="{ ready:modelStatus.ready }"
                  :title="modelStatus.title">模型</RouterLink>
      <span class="status" title="待开发 · 阶段 25">微信</span>
      <button disabled aria-label="主题切换，待开发阶段 20" title="待开发 · 阶段 20"><Moon /></button>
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
      <p v-if="waiting">等待管理员完成设置</p>
      <slot />
    </main>
  </div>
</template>
