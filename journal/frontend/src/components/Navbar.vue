<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { useTheme } from '../composables/useTheme'
import { usePushNotifications } from '../composables/usePushNotifications'
import CommandSearch from './CommandSearch.vue'

const route = useRoute()
const { theme, themes, setTheme, toggleDayNight } = useTheme()
const push = usePushNotifications()
const showSearch = ref(false)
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
      { to: '/notes', emoji: '📝', title: 'Notizen', desc: 'Freie Gedanken, Ideen & Scratchpad', accent: 'text-amber-300' },
      { to: '/people', emoji: '👥', title: 'Menschen', desc: 'Kontakte, Netzwerk & Reconnect-Radar', accent: 'text-pink-300' },
      { to: '/review', emoji: '📖', title: 'Rückblick', desc: 'Wochen- & Monats-Reflexion', accent: 'text-cyan-300' },
    ],
  },
  {
    key: 'ki',
    label: 'KI',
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
      { to: '/notes', emoji: '📝', title: 'Notizen', desc: 'Freie Gedanken & Ideen jederzeit parat', activeBg: 'bg-amber-400/15 border-amber-400/40 text-amber-200' },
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

const isMoreActive = computed(() => ['/wins', '/notes', '/vision', '/people', '/review', '/chat', '/vault'].includes(route.path))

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

watch(showOverviewSheet, (open) => {
  if (open) push.loadStatus()
})

onMounted(() => {
  loadHealth()
  loadUsage()
  loadAudioStatus()
  push.loadStatus()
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
    <div class="max-w-6xl mx-auto px-3.5 sm:px-6 h-14 sm:h-15 flex items-center justify-between gap-3">
      <!-- Left: Minimalist Gradient Circle Logo + Unified Journal | Sport Switcher -->
      <div class="flex items-center gap-2.5 shrink-0">
        <router-link to="/" class="flex items-center gap-2 group shrink-0" aria-label="Journal Startseite">
          <svg width="28" height="28" viewBox="0 0 36 36" fill="none" class="shrink-0 group-hover:scale-105 transition">
            <defs>
              <linearGradient id="journal-orb" x1="3" y1="3" x2="33" y2="33" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stop-color="#d98b5f"/>
                <stop offset="52%" stop-color="#e4b383"/>
                <stop offset="100%" stop-color="#6fa389"/>
              </linearGradient>
              <radialGradient id="journal-orb-sheen" cx="32%" cy="28%" r="60%">
                <stop offset="0%" stop-color="#ffffff" stop-opacity="0.45"/>
                <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>
              </radialGradient>
            </defs>
            <circle cx="18" cy="18" r="16" fill="url(#journal-orb)"/>
            <circle cx="18" cy="18" r="16" fill="url(#journal-orb-sheen)"/>
          </svg>
          <span class="sm:hidden text-sm font-extrabold tracking-tight text-white whitespace-nowrap">Journal</span>
        </router-link>

        <!-- Compact Single-Line App Switcher: Journal | Sport -->
        <div class="hidden sm:inline-flex items-center gap-0.5 rounded-full bg-slate-900/90 border border-slate-800 p-0.5 shrink-0">
          <router-link
            to="/"
            class="px-3 py-1 rounded-full text-xs font-bold bg-amber-400/20 text-amber-200 whitespace-nowrap"
          >
            Journal
          </router-link>
          <a
            :href="pulsegymUrl"
            class="px-3 py-1 rounded-full text-xs font-medium text-slate-400 hover:text-white transition whitespace-nowrap"
            title="Zu Sport wechseln"
          >
            Sport
          </a>
        </div>
      </div>

      <!-- Center: Clean Single-Line Desktop Nav (never wraps) -->
      <nav class="hidden md:flex items-center gap-1 shrink-0" @click.stop>
        <router-link
          to="/"
          class="px-3 py-1.5 rounded-xl text-xs font-semibold transition whitespace-nowrap shrink-0"
          :class="route.path === '/' ? 'bg-sky-500/15 text-sky-400' : 'text-gray-400 hover:text-white hover:bg-gray-900/70'"
        >
          Heute
        </router-link>
        <router-link
          to="/calendar"
          class="px-3 py-1.5 rounded-xl text-xs font-semibold transition whitespace-nowrap shrink-0"
          :class="route.path === '/calendar' ? 'bg-emerald-500/15 text-emerald-400' : 'text-gray-400 hover:text-white hover:bg-gray-900/70'"
        >
          Kalender
        </router-link>

        <!-- Grouped Dropdowns -->
        <div v-for="grp in navGroups" :key="grp.key" class="relative shrink-0">
          <button
            type="button"
            @click="toggleGroup(grp.key)"
            class="px-3 py-1.5 rounded-xl text-xs font-semibold transition inline-flex items-center gap-1 whitespace-nowrap shrink-0"
            :class="isGroupActive(grp) || openGroup === grp.key ? grp.activeClass : 'text-gray-400 hover:text-white hover:bg-gray-900/70'"
          >
            <span>{{ grp.label }}</span>
            <span class="text-[10px] opacity-65 transition-transform" :class="openGroup === grp.key ? 'rotate-180' : ''">▾</span>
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
      </nav>

      <!-- Right: Compact Single-Line Utility Controls -->
      <div class="flex items-center gap-1.5 shrink-0">
        <!-- Background Audio Processing / Ready Badge -->
        <router-link
          v-if="audioStatus.active_count > 0"
          to="/"
          class="px-2.5 py-1 rounded-full text-[11px] font-semibold bg-indigo-500/20 border border-indigo-400/40 text-indigo-200 flex items-center gap-1.5 whitespace-nowrap shrink-0"
          title="Audio wird im Hintergrund verarbeitet"
        >
          <span class="w-2 h-2 rounded-full bg-indigo-400 animate-ping"></span>
          <span>⏳ {{ audioStatus.active_count }}</span>
        </router-link>
        <router-link
          v-else-if="audioStatus.pending_reviews.length > 0"
          :to="{ path: '/', query: { date: audioStatus.pending_reviews[0].entry_date } }"
          class="px-2.5 py-1 rounded-full text-[11px] font-bold bg-amber-400/20 border border-amber-400/45 text-amber-200 hover:bg-amber-400/30 transition flex items-center gap-1 whitespace-nowrap shrink-0"
          title="Verarbeitung fertig – Wins & Co. optional prüfen"
        >
          <span>✨ {{ audioStatus.pending_reviews.length }}</span>
        </router-link>

        <!-- Compact Quick Search Trigger (Ctrl+K / Cmd+K) -->
        <button
          type="button"
          @click="showSearch = true; openGroup = null"
          class="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-semibold border border-slate-800 bg-slate-900/85 text-slate-300 hover:text-white hover:border-amber-400/50 transition whitespace-nowrap shrink-0 min-h-[36px]"
          title="Schnellsuche (Strg+K)"
          aria-label="Schnellsuche öffnen"
        >
          <span>🔍</span>
          <kbd class="hidden lg:inline-block text-[10px] font-mono text-slate-400 px-1 py-0.5 rounded bg-slate-950/70 border border-slate-800">Strg K</kbd>
        </button>

        <!-- Compact Overview Launcher (Desktop) -->
        <button
          type="button"
          @click="showOverviewSheet = true; openGroup = null"
          class="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-semibold border transition whitespace-nowrap shrink-0 min-h-[36px]"
          :class="showOverviewSheet ? 'bg-amber-400/20 border-amber-400/45 text-amber-200' : 'bg-slate-900/80 border-slate-800 text-slate-300 hover:text-white hover:border-slate-700'"
          title="Alle Bereiche & Budget auf einen Blick"
        >
          <span>⊞</span>
          <span class="hidden lg:inline">Menü</span>
        </button>

        <!-- 1-Tap Day/Night Theme Icon Button -->
        <button
          type="button"
          @click="toggleDayNight"
          class="w-9 h-9 rounded-xl border border-slate-800 bg-slate-900/90 text-slate-200 hover:border-amber-400/50 transition flex items-center justify-center shrink-0"
          :title="theme === 'latte' ? 'Zu Warm Espresso (Night Mode) wechseln' : 'Zu Warm Latte (Day Mode) wechseln'"
          aria-label="Design-Modus umschalten"
        >
          <span class="text-sm leading-none">{{ theme === 'latte' ? '☀️' : theme === 'espresso' ? '☕' : '🌙' }}</span>
        </button>

        <!-- Direct 1-tap Chat & Sport Switcher on mobile -->
        <router-link
          to="/chat"
          class="md:hidden w-9 h-9 rounded-xl text-xs font-semibold border transition flex items-center justify-center shrink-0"
          :class="route.path === '/chat' ? 'border-emerald-400/50 bg-emerald-500/20 text-emerald-200' : 'border-slate-800 bg-slate-900/90 text-slate-200'"
          title="Frag dein Journal"
          aria-label="Chat öffnen"
        >
          💬
        </router-link>
        <a
          :href="pulsegymUrl"
          class="sm:hidden px-2.5 py-1.5 rounded-xl text-[11px] font-bold border border-emerald-500/30 bg-emerald-500/10 text-emerald-300 transition flex items-center gap-1 min-h-[36px] whitespace-nowrap shrink-0"
          title="Zu Sport wechseln"
        >
          <span>Sport</span>
        </a>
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
            <h3 class="text-base font-extrabold text-white">⊞ Journal Übersicht</h3>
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

        <!-- Daily Web Push Reminder Settings -->
        <div class="space-y-2.5 pt-2 border-t border-slate-800/80">
          <div class="flex items-center justify-between gap-2 px-1">
            <h4 class="text-[11px] font-bold uppercase tracking-wider text-slate-400">🔔 Tägliche Journal-Erinnerung</h4>
            <span
              v-if="push.settings.value.subscription_count > 0"
              class="text-[10px] font-mono text-emerald-300"
            >
              {{ push.settings.value.subscription_count }} Gerät(e)
            </span>
          </div>

          <div class="p-3.5 rounded-2xl bg-slate-900/85 border border-slate-800 space-y-3 text-xs">
            <div v-if="push.isIos.value && !push.isStandalone.value" class="text-[11px] text-amber-200 leading-relaxed">
              Auf dem iPhone: Tippe in Safari auf <b>Teilen → „Zum Home-Bildschirm“</b> und öffne PulseJournal von dort, um Push-Erinnerungen zu aktivieren.
            </div>

            <div v-else-if="!push.supported.value" class="text-[11px] text-slate-400">
              Dieser Browser unterstützt keine Web-Push-Benachrichtigungen.
            </div>

            <template v-else>
              <div class="flex items-center justify-between gap-3">
                <div class="min-w-0">
                  <div class="font-bold text-white">Sanfter Abend-Ping</div>
                  <div class="text-[11px] text-slate-400">
                    {{ push.subscribed.value ? 'Auf diesem Gerät aktiv' : 'Erinnert dich, falls heute noch kein Eintrag da ist' }}
                  </div>
                </div>
                <button
                  type="button"
                  :disabled="push.loading.value"
                  @click="push.subscribed.value ? push.disablePush() : push.enablePush()"
                  class="px-3.5 py-2 rounded-xl font-bold text-xs border transition shrink-0 min-h-[38px] disabled:opacity-50"
                  :class="push.subscribed.value ? 'bg-emerald-500/20 border-emerald-400/45 text-emerald-200' : 'bg-amber-400 text-gray-950 border-amber-300'"
                >
                  {{ push.loading.value ? '…' : push.subscribed.value ? '✓ Aktiv' : 'Aktivieren' }}
                </button>
              </div>

              <div v-if="push.subscribed.value" class="pt-2.5 border-t border-slate-800/80 space-y-2.5">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <label class="text-[11px] text-slate-300 font-semibold">Uhrzeit</label>
                  <input
                    type="time"
                    :value="push.settings.value.reminder_time"
                    @change="push.updateSettings({ reminder_time: $event.target.value })"
                    class="bg-slate-950 border border-slate-700 rounded-xl px-2.5 py-1.5 text-xs text-white font-mono"
                  />
                </div>

                <label class="flex items-center justify-between gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <span>Nur wenn heute noch kein Eintrag existiert</span>
                  <input
                    type="checkbox"
                    :checked="push.settings.value.only_if_no_entry"
                    @change="push.updateSettings({ only_if_no_entry: $event.target.checked })"
                    class="accent-amber-400 w-4 h-4"
                  />
                </label>

                <div class="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    :disabled="push.testing.value"
                    @click="push.sendTestPush()"
                    class="px-3 py-1.5 rounded-xl bg-slate-950 hover:bg-slate-800 border border-slate-700 text-[11px] font-bold text-amber-200 transition min-h-[34px] disabled:opacity-50"
                  >
                    {{ push.testing.value ? 'Sende…' : '🔔 Test senden' }}
                  </button>
                </div>
              </div>
            </template>

            <div v-if="push.statusMsg.value" class="text-[11px] text-emerald-300 font-semibold">
              {{ push.statusMsg.value }}
            </div>
            <div v-if="push.errMsg.value" class="text-[11px] text-rose-300">
              {{ push.errMsg.value }}
            </div>
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-2 border-t border-slate-800/80">
          <a
            :href="pulsegymUrl"
            class="p-3 rounded-2xl border border-emerald-500/35 bg-emerald-500/10 text-emerald-200 transition flex items-center gap-3 active:scale-[0.98]"
          >
            <span class="text-2xl">🏋️</span>
            <div>
              <div class="text-xs font-bold">Sport ⇄</div>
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

  <!-- Global Mini Search / Command Palette (Strg+K / Cmd+K) -->
  <CommandSearch v-model:open="showSearch" :sport-url="pulsegymUrl" />
</template>
