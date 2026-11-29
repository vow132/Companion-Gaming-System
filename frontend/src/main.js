/**
 * Vue application entry point.
 */

import { createApp } from 'vue'
import { createPinia } from 'pinia'

import App from './App.vue'
import router from './router'
import { useAuthStore } from './stores/auth'
import { privateStoreIsolation } from './utils/privateSession'
import { startTokenSharing, isNewerRefresh } from './utils/tokenStorage'

// 老板端设计层（.bx 作用域）与展示字体（本地打包，不依赖 Google Fonts）。
// boss.css 必须在 main.css 之前：让 Tailwind 工具类（hidden / md:flex 等）能覆盖 .bx-* 组件类
import '@fontsource/instrument-serif/latin-400.css'
import '@fontsource/instrument-serif/latin-400-italic.css'
import './assets/boss.css'
import './assets/main.css'

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}))
}

// 「未勾选免登录」的令牌在 sessionStorage：应答新标签页的借用请求，
// 只要还有一个标签页开着，新开的标签页就不用重新登录

// Create Vue application
const app = createApp(App)

// Install Pinia
const pinia = createPinia().use(privateStoreIsolation)
app.use(pinia)
const auth = useAuthStore(pinia)
startTokenSharing(({ access, refresh }) => {
  if (isNewerRefresh(auth.refreshToken, refresh)) auth.setTokens(access, refresh)
})

// Install Vue Router
app.use(router)

// Mount application
app.mount('#app')
