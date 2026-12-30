import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig({
  base: '/journal/',
  plugins: [
    vue(),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['favicon.svg', 'push-sw.js'],
      workbox: {
        importScripts: ['push-sw.js'],
      },
      manifest: {
        name: 'PulseJournal',
        short_name: 'PulseJournal',
        description: 'Interaktives Lebens-Tagebuch mit Zielen, Menschen und Erfolgs-Pinnwand',
        theme_color: '#090d16',
        background_color: '#090d16',
        display: 'standalone',
        start_url: '/journal/',
        scope: '/journal/',
        icons: [
          {
            src: '/journal/favicon.svg',
            sizes: 'any',
            type: 'image/svg+xml',
            purpose: 'any maskable',
          },
        ],
      },
    }),
  ],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
