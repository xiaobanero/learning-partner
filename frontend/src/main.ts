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
app.use(router).mount('#app')
