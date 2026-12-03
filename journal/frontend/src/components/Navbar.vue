<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const usage = ref(null)
const pulsegymUrl = ref('/')
const audioStatus = ref({ active_count: 0, error_count: 0, pending_reviews: [] })
let statusPollTimer = null

async function loadHealth() {
  try {
    const res = await fetch('/health')
    if (res.ok) {
      const data = await res.json()
      if (data?.pulsegym_url) pulsegymUrl.value = data.pulsegym_url
    }
  } catch {}
}

async function loadUsage() {
  try {
    const res = await fetch('/api/usage')
    if (res.ok) usage.value = await res.json()
  } catch {}
}

async function loadAudioStatus() {
  try {
    const res = await fetch('/api/audio-jobs')
    if (res.ok) {
      const data = await res.json()
      audioStatus.value = {
        active_count: data.active_count || 0,
        error_count: data.error_count || 0,
        pending_reviews: data.pending_reviews || [],
      }
      if (audioStatus.value.active_count > 0 && !statusPollTimer) {
        statusPollTimer = setInterval(loadAudioStatus, 4000)
      } else if (audioStatus.value.active_count === 0 && statusPollTimer) {
        clearInterval(statusPollTimer)
        statusPollTimer = null
        loadUsage()
      }
    }
  } catch {}
}

function onJobsChanged() {
  loadAudioStatus()
}

onMounted(() => {
  loadHealth()
  loadUsage()
  loadAudioStatus()
  window.addEventListener('journal-audio-jobs-changed', onJobsChanged)
})

onUnmounted(() => {
  if (statusPollTimer) clearInterval(statusPollTimer)
  window.removeEventListener('journal-audio-jobs-changed', onJobsChanged)
})
</script>

<template>
  <!-- Top Frosted Header (matched to PulseGym) -->
  <header class="border-b border-slate-800/70 bg-[#090d16]/85 backdrop-blur-xl sticky top-0 z-40 pt-safe">
    <div class="max-w-6xl mx-auto px-3.5 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-2">
      <div class="flex items-center gap-2.5 shrink-0">
        <router-link to="/" class="flex items-center gap-2.5 group shrink-0">
          <svg width="34" height="34" viewBox="0 0 64 64" fill="none" class="shrink-0 group-hover:scale-105 transition drop-shadow-[0_0_10px_rgba(16,185,129,0.22)]" aria-label="PulseJournal Logo">
            <defs>
              <linearGradient id="pj-nav-bg" x1="6" y1="4" x2="58" y2="60" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stop-color="#162238"/>
                <stop offset="100%" stop-color="#090f1d"/>
              </linearGradient>
              <linearGradient id="pj-nav-rim" x1="4" y1="4" x2="60" y2="60" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stop-color="#34d399" stop-opacity="0.6"/>
                <stop offset="50%" stop-color="#22d3ee" stop-opacity="0.3"/>
                <stop offset="100%" stop-color="#0ea5e9" stop-opacity="0.55"/>
              </linearGradient>
              <linearGradient id="pj-nav-pulse" x1="16" y1="32" x2="48" y2="32" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stop-color="#34d399"/>
                <stop offset="55%" stop-color="#2dd4bf"/>
                <stop offset="100%" stop-color="#38bdf8"/>
              </linearGradient>
            </defs>
            <rect x="2" y="2" width="60" height="60" rx="16" fill="url(#pj-nav-bg)" stroke="url(#pj-nav-rim)" stroke-width="2"/>
            <path d="M16 5.5H48" stroke="#ffffff" stroke-opacity="0.14" stroke-width="1.2" stroke-linecap="round"/>
            <rect x="14" y="15" width="36" height="34" rx="5.5" stroke="#94a3b8" stroke-opacity="0.35" stroke-width="1.6"/>
            <path d="M21 15.5V48.5" stroke="#cbd5e1" stroke-opacity="0.28" stroke-width="1.5"/>
            <path d="M26 21.5H43" stroke="#94a3b8" stroke-opacity="0.35" stroke-width="1.5" stroke-linecap="round"/>
            <path d="M26 42.5H39" stroke="#94a3b8" stroke-opacity="0.35" stroke-width="1.5" stroke-linecap="round"/>
            <path d="M17 32.5H23.5L27.5 22.5L32.5 41.5L37 28L40 32.5H47" stroke="url(#pj-nav-pulse)" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
          <span class="text-base sm:text-lg font-extrabold tracking-tight text-white">
            <span class="hidden sm:inline">PulseJournal</span>
            <span class="sm:hidden">Journal</span>
          </span>
        </router-link>

        <!-- 1-Click Switcher to PulseGym (Desktop) -->
        <div class="hidden lg:inline-flex items-center gap-0.5 rounded-xl bg-slate-900/90 border border-slate-800 p-0.5">
          <span class="px-2 py-1 rounded-lg text-[11px] font-semibold bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 whitespace-nowrap">
            PulseJournal
          </span>
          <a
            :href="pulsegymUrl"
            class="px-2 py-1 rounded-lg text-[11px] font-medium text-slate-400 hover:text-white hover:bg-slate-800/80 transition whitespace-nowrap"
            title="Zu PulseGym wechseln"
          >
            PulseGym ⇄
          </a>
        </div>
      </div>

      <!-- Desktop Nav -->
      <nav class="hidden md:flex items-center gap-1.5">
        <router-link to="/" class="px-3 py-1.5 rounded-xl text-xs font-semibold transition" :class="route.path === '/' ? 'bg-sky-500/15 text-sky-400 border border-sky-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'">
          🎙️ Einsprechen
        </router-link>
        <router-link to="/calendar" class="px-3 py-1.5 rounded-xl text-xs font-semibold transition" :class="route.path === '/calendar' ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'">
          📅 Kalender
        </router-link>
        <router-link to="/kanban" class="px-3 py-1.5 rounded-xl text-xs font-semibold transition" :class="route.path === '/kanban' ? 'bg-violet-500/15 text-violet-300 border border-violet-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'">
          🗂️ Board
        </router-link>
        <router-link to="/wins" class="px-3 py-1.5 rounded-xl text-xs font-semibold transition" :class="route.path === '/wins' ? 'bg-amber-500/15 text-amber-300 border border-amber-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'">
          📌 Pinnwand
        </router-link>
        <router-link to="/goals" class="px-3 py-1.5 rounded-xl text-xs font-semibold transition" :class="route.path === '/goals' ? 'bg-indigo-500/15 text-indigo-400 border border-indigo-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'">
          🎯 Ziele
        </router-link>
        <router-link to="/people" class="px-3 py-1.5 rounded-xl text-xs font-semibold transition" :class="route.path === '/people' ? 'bg-pink-500/15 text-pink-400 border border-pink-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'">
          👥 Menschen
        </router-link>
        <router-link to="/review" class="px-3 py-1.5 rounded-xl text-xs font-semibold transition" :class="route.path === '/review' ? 'bg-cyan-500/15 text-cyan-400 border border-cyan-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'">
          📖 Rückblick
        </router-link>
      </nav>

      <!-- Mobile Quick Action Pills + Background Status + Budget Pill -->
      <div class="flex items-center gap-1.5 sm:gap-2 min-w-0">
        <!-- Background Audio Processing / Ready Badge -->
        <router-link
          v-if="audioStatus.active_count > 0"
          to="/"
          class="px-2.5 py-1 rounded-full text-[11px] font-semibold bg-indigo-500/20 border border-indigo-400/40 text-indigo-200 flex items-center gap-1.5 shrink-0"
          title="Audio wird im Hintergrund verarbeitet"
        >
          <span class="w-2 h-2 rounded-full bg-indigo-400 animate-ping"></span>
          <span class="hidden sm:inline">Verarbeite ({{ audioStatus.active_count }})</span>
          <span class="sm:hidden">⏳{{ audioStatus.active_count }}</span>
        </router-link>
        <router-link
          v-else-if="audioStatus.pending_reviews.length > 0"
          :to="{ path: '/', query: { date: audioStatus.pending_reviews[0].entry_date } }"
          class="px-2.5 py-1 rounded-full text-[11px] font-bold bg-amber-400/20 border border-amber-400/45 text-amber-200 hover:bg-amber-400/30 transition flex items-center gap-1 shrink-0"
          title="Verarbeitung fertig – Wins & Co. optional prüfen"
        >
          <span>✨</span>
          <span class="hidden sm:inline">{{ audioStatus.pending_reviews.length }} bereit</span>
          <span class="sm:hidden">{{ audioStatus.pending_reviews.length }}</span>
        </router-link>

        <!-- Direct 1-tap PulseGym Switcher + Board & Rückblick pills on mobile -->
        <a
          :href="pulsegymUrl"
          class="lg:hidden px-2.5 py-1.5 rounded-xl text-[11px] font-semibold border border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:text-white transition flex items-center gap-1 min-h-[36px] shrink-0"
          title="Zu PulseGym wechseln"
          aria-label="Zu PulseGym wechseln"
        >
          <span>⇄</span>
          <span class="hidden min-[350px]:inline">PulseGym</span>
        </a>

        <router-link
          to="/kanban"
          class="md:hidden px-2 sm:px-2.5 py-1.5 rounded-xl text-xs font-semibold border transition flex items-center justify-center gap-1 min-w-[36px] min-h-[36px] shrink-0"
          :class="route.path === '/kanban' ? 'bg-violet-500/20 border-violet-500/40 text-violet-200' : 'bg-gray-900/90 border-gray-800 text-gray-300 active:scale-95'"
          title="Board"
          aria-label="Board"
        >
          <span>🗂️</span>
          <span class="hidden min-[480px]:inline">Board</span>
        </router-link>

        <router-link
          to="/review"
          class="md:hidden px-2 sm:px-2.5 py-1.5 rounded-xl text-xs font-semibold border transition flex items-center justify-center gap-1 min-w-[36px] min-h-[36px] shrink-0"
          :class="route.path === '/review' ? 'bg-cyan-500/20 border-cyan-500/40 text-cyan-200' : 'bg-gray-900/90 border-gray-800 text-gray-300 active:scale-95'"
          title="Rückblick"
          aria-label="Rückblick"
        >
          <span>📖</span>
          <span class="hidden min-[480px]:inline">Rückblick</span>
        </router-link>

        <router-link
          v-if="usage"
          to="/review"
          class="hidden min-[460px]:inline-flex items-center px-2.5 py-1 rounded-full text-[11px] font-mono border transition tabular-nums shrink-0"
          :class="usage.status === 'blocked' ? 'bg-rose-500/15 border-rose-500/40 text-rose-300' : usage.status === 'warning' ? 'bg-amber-500/15 border-amber-500/40 text-amber-300' : 'bg-gray-900/90 border-gray-800 text-gray-400 hover:text-white'"
          title="Monatliche KI-Kosten"
        >
          <span class="hidden sm:inline">{{ usage.total_eur.toFixed(2) }}€ / {{ usage.cap_eur.toFixed(0) }}€</span>
          <span class="sm:hidden">{{ usage.total_eur.toFixed(2) }}€</span>
        </router-link>
      </div>
    </div>
  </header>

  <!-- Floating Glass Mobile Bottom Dock (matched to PulseGym) -->
  <nav class="md:hidden fixed bottom-0 inset-x-0 z-40 pb-safe px-2.5 pt-1 pointer-events-none">
    <div class="pointer-events-auto grid grid-cols-5 items-center h-16 max-w-md mx-auto px-1.5 bg-[#0c1220]/95 backdrop-blur-xl border border-slate-800/80 rounded-3xl shadow-[0_-8px_32px_rgba(0,0,0,0.55)]">
      <router-link
        to="/calendar"
        class="flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95"
        :class="route.path === '/calendar' ? 'text-emerald-300 bg-emerald-500/12' : 'text-gray-400'"
      >
        <span class="text-lg leading-none">📅</span>
        <span>Kalender</span>
      </router-link>

      <router-link
        to="/wins"
        class="flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95"
        :class="route.path === '/wins' ? 'text-amber-300 bg-amber-400/12' : 'text-gray-400'"
      >
        <span class="text-lg leading-none">📌</span>
        <span>Pinnwand</span>
      </router-link>

      <!-- Elevated Glowing Center Capture FAB -->
      <router-link to="/" class="flex items-center justify-center -mt-6">
        <div
          class="w-14 h-14 rounded-full flex items-center justify-center text-2xl shadow-xl transition transform active:scale-90 ring-4 ring-[#090d16]"
          :class="route.path === '/'
            ? 'bg-gradient-to-br from-emerald-400 to-cyan-500 text-slate-950 shadow-[0_0_24px_rgba(16,185,129,0.45)]'
            : 'bg-slate-800 border border-slate-700 text-slate-200 hover:text-white'"
        >
          🎙️
        </div>
      </router-link>

      <router-link
        to="/goals"
        class="flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95"
        :class="route.path === '/goals' ? 'text-indigo-300 bg-indigo-500/12' : 'text-gray-400'"
      >
        <span class="text-lg leading-none">🎯</span>
        <span>Ziele</span>
      </router-link>

      <router-link
        to="/people"
        class="flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95"
        :class="route.path === '/people' ? 'text-pink-300 bg-pink-500/12' : 'text-gray-400'"
      >
        <span class="text-lg leading-none">👥</span>
        <span>Menschen</span>
      </router-link>
    </div>
  </nav>
</template>
