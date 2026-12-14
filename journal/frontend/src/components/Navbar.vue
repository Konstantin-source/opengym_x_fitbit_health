<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const usage = ref(null)
const pulsegymUrl = ref('/')
const audioStatus = ref({ active_count: 0, error_count: 0, pending_reviews: [] })
const showOverviewSheet = ref(false)
let statusPollTimer = null

const isMoreActive = computed(() => ['/wins', '/goals', '/people', '/chat', '/vault'].includes(route.path))
watch(
  () => route.path,
  () => {
    showOverviewSheet.value = false
  }
)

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
        <router-link to="/chat" class="px-3 py-1.5 rounded-xl text-xs font-semibold transition" :class="route.path === '/chat' ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'">
          💬 Chat
        </router-link>
        <router-link to="/vault" class="px-3 py-1.5 rounded-xl text-xs font-semibold transition" :class="route.path === '/vault' ? 'bg-cyan-500/15 text-cyan-300 border border-cyan-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'">
          🔒 Reflexion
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

        <!-- Direct 1-tap Chat & PulseGym Switcher on mobile/tablet -->
        <router-link
          to="/chat"
          class="md:hidden px-2.5 py-1.5 rounded-xl text-[11px] font-semibold border transition flex items-center justify-center min-h-[36px] min-w-[36px] shrink-0"
          :class="route.path === '/chat' ? 'border-emerald-400/50 bg-emerald-500/20 text-emerald-200' : 'border-slate-700 bg-slate-900/90 text-slate-200'"
          title="Frag dein Journal"
          aria-label="Chat öffnen"
        >
          💬
        </router-link>
        <a
          :href="pulsegymUrl"
          class="lg:hidden px-2.5 py-1.5 rounded-xl text-[11px] font-semibold border border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:text-white transition flex items-center gap-1 min-h-[36px] shrink-0"
          title="Zu PulseGym wechseln"
          aria-label="Zu PulseGym wechseln"
        >
          <span>⇄</span>
          <span>PulseGym</span>
        </a>

        <router-link
          v-if="usage"
          to="/review"
          class="hidden md:inline-flex items-center px-2.5 py-1 rounded-full text-[11px] font-mono border transition tabular-nums shrink-0"
          :class="usage.status === 'blocked' ? 'bg-rose-500/15 border-rose-500/40 text-rose-300' : usage.status === 'warning' ? 'bg-amber-500/15 border-amber-500/40 text-amber-300' : 'bg-gray-900/90 border-gray-800 text-gray-400 hover:text-white'"
          :title="usage.billing ? `Guthaben frei: ${usage.billing.available_credit_eur.toFixed(2)} € (${usage.billing.source === 'bigquery' ? 'BigQuery' : 'Schätzung'})` : 'Monatliche KI-Kosten'"
        >
          <span>{{ usage.total_eur.toFixed(2) }}€ / {{ usage.cap_eur.toFixed(0) }}€</span>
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
        to="/kanban"
        class="flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95"
        :class="route.path === '/kanban' ? 'text-violet-300 bg-violet-500/12' : 'text-gray-400'"
      >
        <span class="text-lg leading-none">🗂️</span>
        <span>Board</span>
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
        to="/review"
        class="flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95"
        :class="route.path === '/review' ? 'text-cyan-300 bg-cyan-500/12' : 'text-gray-400'"
      >
        <span class="text-lg leading-none">📖</span>
        <span>Rückblick</span>
      </router-link>

      <button
        type="button"
        @click="showOverviewSheet = !showOverviewSheet"
        class="flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95"
        :class="showOverviewSheet || isMoreActive ? 'text-emerald-300 bg-emerald-500/12' : 'text-gray-400'"
      >
        <span class="text-lg leading-none">⊞</span>
        <span>Mehr</span>
      </button>
    </div>
  </nav>

  <!-- Mobile Overview / Mehr Bottom Sheet -->
  <div
    v-if="showOverviewSheet"
    class="md:hidden fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-end sheet-fade"
    @click.self="showOverviewSheet = false"
  >
    <div class="w-full bg-[#0c1220] border-t border-slate-800 rounded-t-3xl p-5 pb-sheet-safe space-y-4 sheet-up">
      <div class="sheet-handle"></div>
      <div class="flex items-center justify-between">
        <div>
          <h3 class="text-sm font-bold text-white">PulseJournal Übersicht</h3>
          <p class="text-[11px] text-slate-400">Alle Bereiche auf einen Tipp</p>
        </div>
        <button
          type="button"
          @click="showOverviewSheet = false"
          class="px-2.5 py-1 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-300"
        >
          ✕
        </button>
      </div>

      <div class="grid grid-cols-2 gap-2.5">
        <router-link
          to="/wins"
          class="p-3.5 rounded-2xl border transition flex items-center gap-3 active:scale-[0.98]"
          :class="route.path === '/wins' ? 'bg-amber-400/15 border-amber-400/40 text-amber-200' : 'bg-slate-900/80 border-slate-800 text-slate-100'"
        >
          <span class="text-2xl">📌</span>
          <div>
            <div class="text-xs font-bold">Pinnwand</div>
            <div class="text-[10px] text-slate-400">Erfolge &amp; Fotos</div>
          </div>
        </router-link>

        <router-link
          to="/goals"
          class="p-3.5 rounded-2xl border transition flex items-center gap-3 active:scale-[0.98]"
          :class="route.path === '/goals' ? 'bg-indigo-500/15 border-indigo-500/40 text-indigo-200' : 'bg-slate-900/80 border-slate-800 text-slate-100'"
        >
          <span class="text-2xl">🎯</span>
          <div>
            <div class="text-xs font-bold">Ziele</div>
            <div class="text-[10px] text-slate-400">Wochen-Fortschritt</div>
          </div>
        </router-link>

        <router-link
          to="/people"
          class="p-3.5 rounded-2xl border transition flex items-center gap-3 active:scale-[0.98]"
          :class="route.path === '/people' ? 'bg-pink-500/15 border-pink-500/40 text-pink-200' : 'bg-slate-900/80 border-slate-800 text-slate-100'"
        >
          <span class="text-2xl">👥</span>
          <div>
            <div class="text-xs font-bold">Menschen</div>
            <div class="text-[10px] text-slate-400">Kontakte &amp; Graph</div>
          </div>
        </router-link>

        <router-link
          to="/vault"
          class="p-3.5 rounded-2xl border transition flex items-center gap-3 active:scale-[0.98]"
          :class="route.path === '/vault' ? 'bg-cyan-500/15 border-cyan-500/40 text-cyan-200' : 'bg-slate-900/80 border-slate-800 text-slate-100'"
        >
          <span class="text-2xl">🔒</span>
          <div class="min-w-0">
            <div class="text-xs font-bold">Gedankenraum</div>
            <div class="text-[10px] text-slate-400 truncate">Problemfelder &amp; Ängste • Geschützt</div>
          </div>
        </router-link>

        <router-link
          to="/chat"
          class="p-3.5 rounded-2xl border transition flex items-center gap-3 active:scale-[0.98] col-span-2"
          :class="route.path === '/chat' ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-200' : 'bg-slate-900/80 border-slate-800 text-slate-100'"
        >
          <span class="text-2xl">💬</span>
          <div>
            <div class="text-xs font-bold">Frag dein Journal (Chat)</div>
            <div class="text-[10px] text-slate-400">Gesundheit, Schlaf, Training &amp; Tagebuch</div>
          </div>
        </router-link>

        <a
          :href="pulsegymUrl"
          class="p-3.5 rounded-2xl border border-emerald-500/35 bg-emerald-500/10 text-emerald-200 transition flex items-center gap-3 active:scale-[0.98]"
        >
          <span class="text-2xl">🏋️</span>
          <div>
            <div class="text-xs font-bold">PulseGym ⇄</div>
            <div class="text-[10px] text-emerald-300/80">Training &amp; Fitbit</div>
          </div>
        </a>
      </div>

      <router-link
        v-if="usage"
        to="/review"
        class="block p-3 rounded-2xl bg-slate-900/90 border border-slate-800 space-y-2"
      >
        <div class="flex items-center justify-between text-xs">
          <span class="text-slate-300 font-medium">
            Monatliche KI-Ausgaben
            <span class="text-[10px] text-slate-500 ml-1">({{ usage.billing?.source === 'bigquery' ? 'BigQuery' : 'Schätzung' }})</span>
          </span>
          <span class="font-mono font-semibold text-white tabular-nums">
            {{ usage.total_eur.toFixed(2) }} € / {{ usage.cap_eur.toFixed(2) }} €
          </span>
        </div>
        <div class="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
          <div
            class="h-full rounded-full transition-all"
            :class="usage.status === 'blocked' ? 'bg-rose-500' : usage.status === 'warning' ? 'bg-amber-400' : 'bg-emerald-400'"
            :style="{ width: `${Math.min(100, (usage.total_eur / Math.max(0.01, usage.cap_eur)) * 100)}%` }"
          ></div>
        </div>
        <div v-if="usage.billing" class="flex items-center justify-between text-[11px] pt-0.5">
          <span class="text-slate-400">Verfügbares Guthaben</span>
          <span class="font-mono font-bold text-emerald-300 tabular-nums">
            {{ usage.billing.available_credit_eur.toFixed(2) }} €
          </span>
        </div>
      </router-link>
    </div>
  </div>
</template>
