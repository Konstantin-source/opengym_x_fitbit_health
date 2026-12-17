<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { useTheme } from '../composables/useTheme'

const route = useRoute()
const { theme, themes, setTheme, toggleDayNight } = useTheme()
const usage = ref(null)
const pulsegymUrl = ref('/')
const audioStatus = ref({ active_count: 0, error_count: 0, pending_reviews: [] })
const showOverviewSheet = ref(false)
const openGroup = ref(null) // 'fokus' | 'leben' | 'ki' | null
let statusPollTimer = null

const navGroups = [
  {
    key: 'fokus',
    label: 'Fokus',
    emoji: '🎯',
    activeClass: 'bg-indigo-500/15 text-indigo-300 border border-indigo-500/35',
    items: [
      { to: '/kanban', emoji: '🗂️', title: 'Kanban-Board', desc: 'Aufgaben, Zeiten & Kategorien', accent: 'text-violet-300' },
      { to: '/goals', emoji: '🎯', title: 'Ziele', desc: 'Wochen-Fortschritt & Fokus-Balance', accent: 'text-indigo-300' },
      { to: '/vision', emoji: '🌟', title: 'Vision Board', desc: 'Jahres-Vision hochladen & freischalten', accent: 'text-amber-300' },
    ],
  },
  {
    key: 'leben',
    label: 'Leben',
    emoji: '✨',
    activeClass: 'bg-amber-500/15 text-amber-300 border border-amber-500/35',
    items: [
      { to: '/wins', emoji: '📌', title: 'Pinnwand', desc: 'Erfolge, Fotos & interaktives Board', accent: 'text-amber-300' },
      { to: '/people', emoji: '👥', title: 'Menschen', desc: 'Kontakte, Netzwerk & Reconnect-Radar', accent: 'text-pink-300' },
      { to: '/review', emoji: '📖', title: 'Rückblick', desc: 'Wochen- & Monats-Reflexion', accent: 'text-cyan-300' },
    ],
  },
  {
    key: 'ki',
    label: 'KI & Raum',
    emoji: '💬',
    activeClass: 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/35',
    items: [
      { to: '/chat', emoji: '💬', title: 'Journal-Chat', desc: 'Frag dein Tagebuch, Training & Schlaf', accent: 'text-emerald-300' },
      { to: '/vault', emoji: '🔒', title: 'Gedankenraum', desc: 'Geschützte Reflexion & Blasen-Karte', accent: 'text-cyan-300' },
    ],
  },
]

const launcherSections = [
  {
    title: 'Alltag & Verlauf',
    items: [
      { to: '/', emoji: '🎙️', title: 'Einsprechen', desc: 'Tageseintrag per Sprache oder Text', activeBg: 'bg-sky-500/15 border-sky-400/40 text-sky-200' },
      { to: '/calendar', emoji: '📅', title: 'Kalender', desc: 'Alle Tage, Stimmung & Workouts', activeBg: 'bg-emerald-500/15 border-emerald-400/40 text-emerald-200' },
    ],
  },
  {
    title: 'Fokus & Vision',
    items: [
      { to: '/kanban', emoji: '🗂️', title: 'Kanban-Board', desc: 'Todos mit Zeiten & Kategorien', activeBg: 'bg-violet-500/15 border-violet-400/40 text-violet-200' },
      { to: '/goals', emoji: '🎯', title: 'Ziele', desc: 'Wochenziele & 30-Tage-Balance', activeBg: 'bg-indigo-500/15 border-indigo-400/40 text-indigo-200' },
      { to: '/vision', emoji: '🌟', title: 'Vision Board', desc: 'Jahres-Vision als PDF/Bild & KI-Analyse', activeBg: 'bg-amber-400/15 border-amber-400/40 text-amber-200' },
    ],
  },
  {
    title: 'Leben & Verbindungen',
    items: [
      { to: '/wins', emoji: '📌', title: 'Pinnwand', desc: 'Erfolge, Polaroids & Vollbild-Board', activeBg: 'bg-amber-400/15 border-amber-400/40 text-amber-200' },
      { to: '/people', emoji: '👥', title: 'Menschen', desc: 'Soziales Netzwerk & Reconnect-Radar', activeBg: 'bg-pink-500/15 border-pink-400/40 text-pink-200' },
      { to: '/review', emoji: '📖', title: 'Rückblick', desc: 'KI-Wochen- & Monats-Auswertung', activeBg: 'bg-cyan-500/15 border-cyan-400/40 text-cyan-200' },
    ],
  },
  {
    title: 'KI & Privater Raum',
    items: [
      { to: '/chat', emoji: '💬', title: 'Journal-Chat', desc: 'Antworten aus deinem ganzen Verlauf', activeBg: 'bg-emerald-500/15 border-emerald-400/40 text-emerald-200' },
      { to: '/vault', emoji: '🔒', title: 'Gedankenraum', desc: 'PIN-geschützte Themen & Blasen-Karte', activeBg: 'bg-cyan-500/15 border-cyan-400/40 text-cyan-200' },
    ],
  },
]

function isGroupActive(grp) {
  return grp.items.some((item) => route.path === item.to)
}

function toggleGroup(key) {
  openGroup.value = openGroup.value === key ? null : key
}

const isMoreActive = computed(() => ['/wins', '/vision', '/people', '/review', '/chat', '/vault'].includes(route.path))

watch(
  () => route.path,
  () => {
    showOverviewSheet.value = false
    openGroup.value = null
  }
)

function onDocClick() {
  openGroup.value = null
}

function onKeyDown(e) {
  if (e.key === 'Escape') {
    openGroup.value = null
    showOverviewSheet.value = false
  }
}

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
  window.addEventListener('click', onDocClick)
  window.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  if (statusPollTimer) clearInterval(statusPollTimer)
  window.removeEventListener('journal-audio-jobs-changed', onJobsChanged)
  window.removeEventListener('click', onDocClick)
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <!-- Top Frosted Header (theme-aware) -->
  <header
    class="border-b border-slate-800/70 backdrop-blur-xl sticky top-0 z-40 pt-safe transition-colors duration-200"
    :style="{ backgroundColor: 'var(--pj-header-bg)' }"
  >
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
        <div class="hidden xl:inline-flex items-center gap-0.5 rounded-xl bg-slate-900/90 border border-slate-800 p-0.5">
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

      <!-- Clean Grouped Desktop Nav (5 clear slots + Overview Launcher) -->
      <nav class="hidden md:flex items-center gap-1.5" @click.stop>
        <router-link
          to="/"
          class="px-3 py-1.5 rounded-xl text-xs font-semibold transition"
          :class="route.path === '/' ? 'bg-sky-500/15 text-sky-400 border border-sky-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'"
        >
          🎙️ Heute
        </router-link>
        <router-link
          to="/calendar"
          class="px-3 py-1.5 rounded-xl text-xs font-semibold transition"
          :class="route.path === '/calendar' ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30' : 'text-gray-400 hover:text-white hover:bg-gray-900'"
        >
          📅 Kalender
        </router-link>

        <!-- Grouped Dropdowns -->
        <div v-for="grp in navGroups" :key="grp.key" class="relative">
          <button
            type="button"
            @click="toggleGroup(grp.key)"
            class="px-3 py-1.5 rounded-xl text-xs font-semibold transition flex items-center gap-1.5"
            :class="isGroupActive(grp) || openGroup === grp.key ? grp.activeClass : 'text-gray-400 hover:text-white hover:bg-gray-900'"
          >
            <span>{{ grp.emoji }}</span>
            <span>{{ grp.label }}</span>
            <span class="text-[10px] opacity-70 transition-transform" :class="openGroup === grp.key ? 'rotate-180' : ''">▾</span>
          </button>

          <div
            v-if="openGroup === grp.key"
            class="absolute left-0 top-full mt-2 w-64 rounded-2xl border border-slate-800 shadow-2xl p-1.5 space-y-1 z-50 backdrop-blur-xl"
            :style="{ backgroundColor: 'var(--pj-surface-elevated)' }"
          >
            <router-link
              v-for="item in grp.items"
              :key="item.to"
              :to="item.to"
              class="flex items-start gap-2.5 p-2.5 rounded-xl transition"
              :class="route.path === item.to ? 'bg-slate-800/90 text-white' : 'hover:bg-slate-900 text-slate-200'"
            >
              <span class="text-lg leading-none mt-0.5 shrink-0">{{ item.emoji }}</span>
              <div class="min-w-0">
                <div class="text-xs font-bold" :class="route.path === item.to ? item.accent : 'text-white'">
                  {{ item.title }}
                </div>
                <div class="text-[11px] text-slate-400 leading-snug">{{ item.desc }}</div>
              </div>
            </router-link>
          </div>
        </div>

        <!-- All Features Launcher Button (Desktop) -->
        <button
          type="button"
          @click="showOverviewSheet = true; openGroup = null"
          class="px-3 py-1.5 rounded-xl text-xs font-semibold border transition flex items-center gap-1.5"
          :class="showOverviewSheet ? 'bg-emerald-500/20 border-emerald-400/45 text-emerald-200' : 'bg-slate-900/80 border-slate-800 text-slate-300 hover:text-white hover:border-slate-700'"
          title="Alle Bereiche auf einen Blick"
        >
          <span>⊞</span>
          <span>Übersicht</span>
        </button>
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

        <!-- 1-Tap Day/Night Theme Switcher (Warm Latte <-> Warm Espresso) -->
        <button
          type="button"
          @click="toggleDayNight"
          class="px-2.5 py-1.5 rounded-xl text-[11px] font-semibold border border-slate-800 bg-slate-900/90 text-slate-200 hover:border-amber-400/50 transition flex items-center gap-1.5 min-h-[36px] shrink-0"
          :title="theme === 'latte' ? 'Zu Warm Espresso (Night Mode) wechseln' : 'Zu Warm Latte (Day Mode) wechseln'"
          aria-label="Design-Modus umschalten"
        >
          <span class="text-sm leading-none">{{ theme === 'latte' ? '☀️' : theme === 'espresso' ? '☕' : '🌙' }}</span>
          <span class="hidden lg:inline">{{ theme === 'latte' ? 'Latte' : theme === 'espresso' ? 'Espresso' : 'Night' }}</span>
        </button>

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
          class="xl:hidden px-2.5 py-1.5 rounded-xl text-[11px] font-semibold border border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:text-white transition flex items-center gap-1 min-h-[36px] shrink-0"
          title="Zu PulseGym wechseln"
          aria-label="Zu PulseGym wechseln"
        >
          <span>⇄</span>
          <span class="hidden sm:inline">PulseGym</span>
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

  <!-- Floating Glass Mobile Bottom Dock -->
  <nav class="md:hidden fixed bottom-0 inset-x-0 z-40 pb-safe px-2.5 pt-1 pointer-events-none">
    <div
      class="pointer-events-auto grid grid-cols-5 items-center h-16 max-w-md mx-auto px-1.5 backdrop-blur-xl border border-slate-800/80 rounded-3xl shadow-[0_-8px_32px_rgba(0,0,0,0.35)]"
      :style="{ backgroundColor: 'var(--pj-dock-bg)' }"
    >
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
        to="/goals"
        class="flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95"
        :class="route.path === '/goals' ? 'text-indigo-300 bg-indigo-500/12' : 'text-gray-400'"
      >
        <span class="text-lg leading-none">🎯</span>
        <span>Ziele</span>
      </router-link>

      <button
        type="button"
        @click="showOverviewSheet = !showOverviewSheet"
        class="flex flex-col items-center justify-center gap-0.5 py-1.5 min-h-[44px] rounded-2xl text-[10px] font-semibold transition active:scale-95"
        :class="showOverviewSheet || isMoreActive ? 'text-emerald-300 bg-emerald-500/12' : 'text-gray-400'"
      >
        <span class="text-lg leading-none">⊞</span>
        <span>Übersicht</span>
      </button>
    </div>
  </nav>

  <!-- Unified App-Launcher Overview (Desktop Modal + Mobile Bottom Sheet) -->
  <Teleport to="body">
    <div
      v-if="showOverviewSheet"
      class="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-end md:items-center justify-center p-0 md:p-4 sheet-fade"
      @click.self="showOverviewSheet = false"
    >
      <div
        class="w-full md:max-w-2xl border-t md:border border-slate-800 rounded-t-3xl md:rounded-3xl p-5 sm:p-6 pb-sheet-safe max-h-[88dvh] overflow-y-auto overscroll-contain space-y-5 sheet-up shadow-2xl"
        :style="{ backgroundColor: 'var(--pj-surface-elevated)' }"
      >
        <div class="sheet-handle md:hidden"></div>
        <div class="flex items-center justify-between gap-2">
          <div>
            <h3 class="text-base font-extrabold text-white">⊞ PulseJournal Übersicht</h3>
            <p class="text-xs text-slate-400">Alle Funktionen klar geordnet auf einen Blick</p>
          </div>
          <button
            type="button"
            @click="showOverviewSheet = false"
            class="w-9 h-9 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-300 hover:text-white flex items-center justify-center"
          >
            ✕
          </button>
        </div>

        <div class="space-y-4">
          <div v-for="sec in launcherSections" :key="sec.title" class="space-y-2">
            <h4 class="text-[11px] font-bold uppercase tracking-wider text-slate-400 px-1">{{ sec.title }}</h4>
            <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
              <router-link
                v-for="item in sec.items"
                :key="item.to"
                :to="item.to"
                class="p-3 rounded-2xl border transition flex items-start gap-3 active:scale-[0.98]"
                :class="route.path === item.to ? item.activeBg : 'bg-slate-900/80 border-slate-800 hover:border-slate-700 text-slate-100'"
              >
                <span class="text-xl leading-none mt-0.5 shrink-0">{{ item.emoji }}</span>
                <div class="min-w-0">
                  <div class="text-xs font-bold leading-snug">{{ item.title }}</div>
                  <div class="text-[11px] text-slate-400 leading-snug mt-0.5">{{ item.desc }}</div>
                </div>
              </router-link>
            </div>
          </div>
        </div>

        <!-- Theme Switcher inside Overview -->
        <div class="space-y-2 pt-2 border-t border-slate-800/80">
          <h4 class="text-[11px] font-bold uppercase tracking-wider text-slate-400 px-1">Design &amp; Farben</h4>
          <div class="grid grid-cols-3 gap-2">
            <button
              v-for="t in themes"
              :key="t.id"
              type="button"
              @click="setTheme(t.id)"
              class="p-2.5 rounded-2xl border text-left transition flex flex-col gap-0.5 active:scale-[0.98]"
              :class="theme === t.id ? 'bg-amber-400/15 border-amber-400/50 text-amber-200' : 'bg-slate-900/80 border-slate-800 hover:border-slate-700 text-slate-200'"
            >
              <div class="flex items-center gap-1.5 text-xs font-bold">
                <span>{{ t.emoji }}</span>
                <span>{{ t.short }}</span>
              </div>
              <span class="text-[10px] text-slate-400 leading-tight">{{ t.desc }}</span>
            </button>
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-2 border-t border-slate-800/80">
          <a
            :href="pulsegymUrl"
            class="p-3 rounded-2xl border border-emerald-500/35 bg-emerald-500/10 text-emerald-200 transition flex items-center gap-3 active:scale-[0.98]"
          >
            <span class="text-2xl">🏋️</span>
            <div>
              <div class="text-xs font-bold">PulseGym ⇄</div>
              <div class="text-[11px] text-emerald-300/80">Training, Workouts &amp; Fitbit</div>
            </div>
          </a>

          <router-link
            v-if="usage"
            to="/review"
            class="p-3 rounded-2xl bg-slate-900/90 border border-slate-800 space-y-1.5"
          >
            <div class="flex items-center justify-between text-xs">
              <span class="text-slate-300 font-medium">KI-Budget</span>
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
          </router-link>
        </div>
      </div>
    </div>
  </Teleport>
</template>
