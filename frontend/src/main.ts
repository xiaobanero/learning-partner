import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import { useTheme } from './stores/theme'
import './styles/base.css'
import './styles/theme.css'

const pinia = createPinia()
const app = createApp(App)
app.use(pinia)
useTheme(pinia).init()
app.use(router)
// Resolve the initial authentication redirect before exposing keyboard navigation.
void router.isReady().then(() => app.mount('#app')).catch(() => {
  const root = document.getElementById('app')
  if (root) root.textContent = '页面加载失败，请检查网络并刷新重试。'
})
