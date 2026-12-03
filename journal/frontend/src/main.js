import { createApp } from 'vue'
import router from './router'
import './style.css'
import App from './App.vue'

// Prefix relative API/health requests with Vite BASE_URL when served under /journal/
const basePrefix = import.meta.env.BASE_URL.replace(/\/$/, '')
if (basePrefix) {
  const nativeFetch = window.fetch.bind(window)
  window.fetch = (input, init) => {
    if (
      typeof input === 'string' &&
      (input.startsWith('/api/') || input === '/health' || input.startsWith('/health?'))
    ) {
      return nativeFetch(`${basePrefix}${input}`, init)
    }
    return nativeFetch(input, init)
  }
}

const app = createApp(App)
app.use(router)
app.mount('#app')
