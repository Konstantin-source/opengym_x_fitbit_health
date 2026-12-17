<script setup>
import { ref, computed, onMounted } from 'vue'

const activeTab = ref('week') // 'week' | 'month' | 'insights'
const weekReview = ref(null)
const monthReview = ref(null)
const insights = ref(null)
const memory = ref(null)
const usage = ref(null)
const opengymStatus = ref(null)
const weekLoading = ref(false)
const monthLoading = ref(false)
const weekError = ref('')
const monthError = ref('')
const isRefreshing = ref(false)
const isResetting = ref(false)
const resetMessage = ref('')

function getCurrentIsoWeek() {
  const d = new Date()
  const target = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()))
  const dayNum = target.getUTCDay() || 7
  target.setUTCDate(target.getUTCDate() + 4 - dayNum)
  const yearStart = new Date(Date.UTC(target.getUTCFullYear(), 0, 1))
  const weekNo = Math.ceil(((target - yearStart) / 86400000 + 1) / 7)
  return `${target.getUTCFullYear()}-W${String(weekNo).padStart(2, '0')}`
}

function getCurrentMonthStr() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

function isoWeekToUtcMonday(weekStr) {
  const [yrStr, wkStr] = weekStr.split('-W')
  const year = Number(yrStr)
  const week = Number(wkStr)
  const jan4 = new Date(Date.UTC(year, 0, 4))
  const dayNum = jan4.getUTCDay() || 7
  const week1Monday = new Date(jan4)
  week1Monday.setUTCDate(jan4.getUTCDate() - dayNum + 1)
  week1Monday.setUTCDate(week1Monday.getUTCDate() + (week - 1) * 7)
  return week1Monday
}

function utcDateToIsoWeek(d) {
  const target = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()))
  const dayNum = target.getUTCDay() || 7
  target.setUTCDate(target.getUTCDate() + 4 - dayNum)
  const yearStart = new Date(Date.UTC(target.getUTCFullYear(), 0, 1))
  const weekNo = Math.ceil(((target - yearStart) / 86400000 + 1) / 7)
  return `${target.getUTCFullYear()}-W${String(weekNo).padStart(2, '0')}`
}

const selectedWeek = ref(getCurrentIsoWeek())
const selectedMonth = ref(getCurrentMonthStr())

const weekDisplayLabel = computed(() => {
  const [y, w] = selectedWeek.value.split('-W')
  return `KW ${Number(w)} • ${y}`
})

const monthDisplayLabel = computed(() => {
  const [y, m] = selectedMonth.value.split('-').map(Number)
  return new Date(y, m - 1, 1).toLocaleDateString('de-DE', { month: 'long', year: 'numeric' })
})

function shiftWeek(delta) {
  const mon = isoWeekToUtcMonday(selectedWeek.value)
  mon.setUTCDate(mon.getUTCDate() + delta * 7)
  selectedWeek.value = utcDateToIsoWeek(mon)
  loadWeek(false)
}

function shiftMonth(delta) {
  const [y, m] = selectedMonth.value.split('-').map(Number)
  const d = new Date(y, m - 1 + delta, 1)
  selectedMonth.value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
  loadMonth(false)
}

async function loadWeek(force = false) {
  weekLoading.value = true
  weekError.value = ''
  if (force) isRefreshing.value = true
  try {
    const url = force
      ? `/api/review/week/refresh?week=${selectedWeek.value}`
      : `/api/review/week?week=${selectedWeek.value}`
    const res = await fetch(url, { method: force ? 'POST' : 'GET' })
    if (res.ok) {
      weekReview.value = await res.json()
    } else {
      const err = await res.json().catch(() => ({}))
      weekError.value = err.detail || `Wochenrückblick konnte nicht geladen werden (HTTP ${res.status}).`
    }
  } catch (err) {
    weekError.value = err?.message || 'Wochenrückblick konnte nicht geladen werden.'
  } finally {
    weekLoading.value = false
    isRefreshing.value = false
  }
}

async function loadMonth(force = false) {
  monthLoading.value = true
  monthError.value = ''
  if (force) isRefreshing.value = true
  try {
    const url = force
      ? `/api/review/month/refresh?month=${selectedMonth.value}`
      : `/api/review/month?month=${selectedMonth.value}`
    const res = await fetch(url, { method: force ? 'POST' : 'GET' })
    if (res.ok) {
      monthReview.value = await res.json()
    } else {
      const err = await res.json().catch(() => ({}))
      monthError.value = err.detail || `Monatsrückblick konnte nicht geladen werden (HTTP ${res.status}).`
    }
  } catch (err) {
    monthError.value = err?.message || 'Monatsrückblick konnte nicht geladen werden.'
  } finally {
    monthLoading.value = false
    isRefreshing.value = false
  }
}

function selectTab(tab) {
  activeTab.value = tab
  if (tab === 'month' && !monthReview.value && !monthLoading.value) {
    loadMonth(false)
  } else if (tab === 'week' && !weekReview.value && !weekLoading.value) {
    loadWeek(false)
  }
}

async function loadInsightsAndUsage() {
  const [iRes, mRes, uRes, ogRes] = await Promise.all([
    fetch('/api/insights'),
    fetch('/api/on-this-day'),
    fetch('/api/usage'),
    fetch('/api/opengym/status'),
  ])
  if (iRes.ok) insights.value = await iRes.json()
  if (mRes.ok) memory.value = (await mRes.json()).memory
  if (uRes.ok) usage.value = await uRes.json()
  if (ogRes.ok) opengymStatus.value = await ogRes.json()
}

function fmtVol(val, decimals = 0) {
  if (val === null || val === undefined) return '0'
  return Number(val).toLocaleString('de-DE', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })
}

async function resetAllData() {
  if (!confirm('Wirklich ALLE Tagebucheinträge, Ziele, Menschen, Wins und Fotos unwiderruflich löschen?')) return
  isResetting.value = true
  resetMessage.value = ''
  try {
    const res = await fetch('/api/system/reset', { method: 'POST' })
    if (res.ok) {
      resetMessage.value = '✓ Alle Daten wurden zurückgesetzt. Du startest komplett sauber!'
      await Promise.all([loadWeek(false), loadMonth(false), loadInsightsAndUsage()])
    }
  } finally {
    isResetting.value = false
  }
}

onMounted(() => {
  loadWeek(false)
  loadInsightsAndUsage()
})
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3">
      <div>
        <h1 class="text-2xl font-extrabold text-white tracking-tight">Rückblick & Insights</h1>
        <p class="text-xs text-gray-400">Lokale Muster-Erkennung & gecachte Wochen-/Monatskompasse</p>
      </div>

      <!-- Full-width segmented tab bar on mobile -->
      <div class="grid grid-cols-3 sm:inline-flex rounded-2xl bg-gray-900 p-1 border border-gray-800 text-xs w-full sm:w-auto">
        <button @click="selectTab('week')" class="px-3 py-2 rounded-xl font-semibold transition" :class="activeTab === 'week' ? 'bg-cyan-500/20 text-cyan-300' : 'text-gray-400'">Woche</button>
        <button @click="selectTab('month')" class="px-3 py-2 rounded-xl font-semibold transition" :class="activeTab === 'month' ? 'bg-cyan-500/20 text-cyan-300' : 'text-gray-400'">Monat</button>
        <button @click="selectTab('insights')" class="px-3 py-2 rounded-xl font-semibold transition" :class="activeTab === 'insights' ? 'bg-cyan-500/20 text-cyan-300' : 'text-gray-400'">Insights</button>
      </div>
    </div>

    <!-- On This Day Card -->
    <div v-if="memory" class="p-4 rounded-2xl bg-gradient-to-r from-amber-500/10 to-sky-500/10 border border-amber-500/25 flex items-center gap-4">
      <span class="text-3xl shrink-0">{{ memory.emoji }}</span>
      <div class="text-xs space-y-0.5 min-w-0">
        <span class="text-amber-300 font-bold uppercase tracking-wider text-[10px]">✨ Erinnerung vom {{ memory.date }}</span>
        <h3 class="text-sm font-bold text-white">{{ memory.title }}</h3>
        <p v-if="memory.quote" class="text-gray-300 italic">{{ memory.quote }}</p>
      </div>
    </div>

    <!-- WEEK TAB -->
    <div v-if="activeTab === 'week'" class="space-y-4 sm:space-y-5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-1.5 bg-gray-900/90 border border-gray-800 rounded-2xl p-1">
          <button type="button" @click="shiftWeek(-1)" class="w-10 h-10 rounded-xl hover:bg-gray-800 text-gray-200 font-bold text-lg active:scale-95">‹</button>
          <span class="px-3 text-xs sm:text-sm font-bold text-white font-mono tabular-nums">{{ weekDisplayLabel }}</span>
          <button type="button" @click="shiftWeek(1)" class="w-10 h-10 rounded-xl hover:bg-gray-800 text-gray-200 font-bold text-lg active:scale-95">›</button>
        </div>

        <div class="flex items-center gap-2">
          <button
            v-if="selectedWeek !== getCurrentIsoWeek()"
            type="button"
            @click="selectedWeek = getCurrentIsoWeek(); loadWeek(false)"
            class="px-3 py-2 rounded-xl bg-cyan-500/15 border border-cyan-500/35 text-xs font-bold text-cyan-200 min-h-[42px]"
          >
            Aktuell
          </button>
          <button @click="loadWeek(true)" :disabled="isRefreshing || weekLoading" class="px-3.5 py-2 rounded-xl bg-gray-900 border border-gray-800 text-xs font-semibold text-gray-300 hover:text-white disabled:opacity-50 min-h-[42px]">
            {{ isRefreshing ? 'Analysiere…' : '🔄 Neu analysieren' }}
          </button>
        </div>
      </div>

      <!-- Loading / Error States -->
      <div v-if="weekLoading && !weekReview" class="bg-gray-900 border border-gray-800 rounded-3xl p-6 text-center space-y-2">
        <p class="text-sm font-bold text-white animate-pulse">⏳ Lade Wochenkompass…</p>
        <p class="text-xs text-gray-400">Bei neuen Einträgen erstellt Gemini gerade deine Zusammenfassung.</p>
      </div>

      <div v-else-if="weekError && !weekReview" class="bg-rose-500/10 border border-rose-500/30 rounded-3xl p-5 flex flex-wrap items-center justify-between gap-3">
        <div class="text-xs text-rose-200 space-y-1">
          <p class="font-bold text-sm text-rose-300">Wochenrückblick konnte nicht geladen werden</p>
          <p>{{ weekError }}</p>
        </div>
        <button @click="loadWeek(false)" class="px-4 py-2 rounded-xl bg-rose-500/20 border border-rose-500/40 text-xs font-bold text-rose-200 min-h-[42px]">
          🔄 Erneut versuchen
        </button>
      </div>

      <template v-else-if="weekReview">
        <div v-if="weekError" class="rounded-2xl bg-rose-500/10 border border-rose-500/30 px-4 py-2.5 text-xs text-rose-200 flex items-center justify-between gap-2">
          <span>{{ weekError }}</span>
          <button @click="loadWeek(false)" class="underline font-semibold shrink-0">Erneut laden</button>
        </div>

      <!-- Metrics -->
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div class="bg-gray-900 border border-gray-800 rounded-2xl p-4">
          <span class="text-[11px] text-gray-400">Erfasste Tage</span>
          <p class="text-xl font-extrabold text-white mt-1 tabular-nums">{{ weekReview.days_logged }} / 7</p>
        </div>
        <div class="bg-gray-900 border border-gray-800 rounded-2xl p-4">
          <span class="text-[11px] text-gray-400">Ø Stimmung</span>
          <p class="text-xl font-extrabold text-sky-400 mt-1 tabular-nums">{{ weekReview.avg_mood ?? '--' }}/10</p>
        </div>
        <div class="bg-gray-900 border border-gray-800 rounded-2xl p-4">
          <span class="text-[11px] text-gray-400">Ø Energie</span>
          <p class="text-xl font-extrabold text-emerald-400 mt-1 tabular-nums">{{ weekReview.avg_energy ?? '--' }}/10</p>
        </div>
        <div class="bg-gray-900 border border-gray-800 rounded-2xl p-4">
          <span class="text-[11px] text-gray-400">Ø Schlaf</span>
          <p class="text-xl font-extrabold text-indigo-400 mt-1 tabular-nums">{{ weekReview.avg_sleep ?? '--' }}h</p>
        </div>
      </div>

      <!-- Mood Bars Mo..So -->
      <div class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-5 space-y-3">
        <span class="text-xs font-bold uppercase tracking-wider text-gray-400">Stimmungsverlauf (Mo–So)</span>
        <div class="grid grid-cols-7 gap-1.5 sm:gap-2 items-end h-28 pt-2">
          <div v-for="d in weekReview.mood_series" :key="d.date" class="flex flex-col items-center gap-1 h-full justify-end">
            <span class="text-[10px] leading-none" v-if="d.has_pr" title="Training mit PR">🏆</span>
            <span class="text-[10px] leading-none" v-else-if="d.has_workout" title="Trainingstag">🏋️</span>
            <span class="text-[10px] font-mono text-gray-400 tabular-nums">{{ d.mood ?? '' }}</span>
            <div
              class="w-full rounded-t-lg transition-all"
              :style="{ height: d.mood ? `${d.mood * 10}%` : '6%' }"
              :class="d.mood >= 8 ? 'bg-emerald-500' : d.mood >= 6 ? 'bg-sky-500' : d.mood ? 'bg-rose-500' : 'bg-gray-800'"
            ></div>
            <span class="text-[10px] font-mono text-gray-500 tabular-nums">{{ d.date.slice(8, 10) }}</span>
          </div>
        </div>
      </div>

      <!-- openGym Weekly Training Summary -->
      <div v-if="weekReview.training?.sessions > 0" class="bg-orange-500/10 border border-orange-500/30 rounded-3xl p-4 sm:p-5 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="text-sm font-extrabold text-orange-200">🏋️ Trainings-Woche (openGym)</h2>
          <span
            v-if="weekReview.training.volume_delta_pct !== null && weekReview.training.volume_delta_pct !== undefined"
            class="px-2.5 py-0.5 rounded-full text-[11px] font-mono font-bold tabular-nums"
            :class="weekReview.training.volume_delta_pct >= 0 ? 'bg-emerald-500/20 text-emerald-300' : 'bg-rose-500/20 text-rose-300'"
          >
            {{ weekReview.training.volume_delta_pct >= 0 ? '+' : '' }}{{ fmtVol(weekReview.training.volume_delta_pct, 1) }}% Vol. vs. Vorwoche
          </span>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
          <div class="p-3 rounded-xl bg-gray-950/80 border border-white/10">
            <span class="text-gray-400 block text-[11px]">Einheiten</span>
            <b class="text-base font-extrabold text-white tabular-nums">{{ weekReview.training.sessions }}×</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950/80 border border-white/10">
            <span class="text-gray-400 block text-[11px]">Gesamtvolumen</span>
            <b class="text-base font-extrabold text-orange-300 tabular-nums">{{ fmtVol(weekReview.training.total_volume) }} {{ weekReview.training.unit }}</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950/80 border border-white/10">
            <span class="text-gray-400 block text-[11px]">Trainingszeit</span>
            <b class="text-base font-extrabold text-sky-300 tabular-nums">{{ weekReview.training.total_duration_min }} min</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950/80 border border-white/10">
            <span class="text-gray-400 block text-[11px]">Bestleistungen</span>
            <b class="text-base font-extrabold text-amber-300 tabular-nums">🏆 {{ weekReview.training.pr_count }}</b>
          </div>
        </div>

        <div v-if="weekReview.training.muscles && Object.keys(weekReview.training.muscles).length" class="flex flex-wrap gap-1.5">
          <span
            v-for="(cnt, muscle) in weekReview.training.muscles"
            :key="muscle"
            class="px-2.5 py-1 rounded-lg bg-gray-950/75 border border-gray-800 text-[11px] text-gray-200"
          >
            {{ muscle }} · {{ cnt }} Sätze
          </span>
        </div>

        <div v-if="weekReview.training.prs?.length" class="space-y-1.5 pt-1">
          <span class="text-[11px] font-bold uppercase tracking-wider text-amber-300">Wochen-PRs</span>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <div
              v-for="pr in weekReview.training.prs"
              :key="pr.date + pr.exercise_id + pr.summary"
              class="p-2.5 rounded-xl bg-amber-400/10 border border-amber-400/30 text-xs"
            >
              <span class="font-bold text-amber-200 block truncate">🏆 {{ pr.exercise_name }}</span>
              <span class="text-[11px] text-gray-300 font-mono">{{ pr.date }} • {{ pr.summary }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- AI Compass -->
      <div class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-6 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <h2 class="text-base font-extrabold text-white">🧭 Wochenkompass</h2>
            <span
              v-if="weekReview.is_active_week"
              class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-sky-500/15 border border-sky-500/30 text-sky-300"
            >
              Aktive Woche
            </span>
          </div>
          <span v-if="!weekReview.ai_pending" class="text-[10px] font-mono text-gray-500">
            {{ weekReview.cached ? (weekReview.needs_refresh ? 'Aus Cache · neue Einträge vorhanden' : 'Aus Cache (0 €)') : 'Frisch erstellt' }}
          </span>
        </div>

        <!-- Active week without manual analysis yet -->
        <div v-if="weekReview.ai_pending || !weekReview.ai" class="p-4 sm:p-5 rounded-2xl bg-gray-950/70 border border-dashed border-gray-800 text-center space-y-3">
          <div class="text-2xl">🧭</div>
          <div class="space-y-1">
            <p class="text-sm font-bold text-white">Die Woche läuft noch</p>
            <p class="text-xs text-gray-400 max-w-md mx-auto">
              Dein KI-Wochenkompass wird automatisch am Ende der Woche erstellt, sobald sie abgeschlossen ist. Wenn du schon jetzt einen Zwischenstand möchtest, starte die Analyse einfach manuell.
            </p>
          </div>
          <button
            type="button"
            @click="loadWeek(true)"
            :disabled="isRefreshing || weekLoading"
            class="px-4 py-2.5 rounded-2xl bg-sky-500 text-white text-xs font-extrabold min-h-[42px] disabled:opacity-50"
          >
            {{ isRefreshing ? '⏳ Analysiere…' : '✨ Jetzt analysieren' }}
          </button>
        </div>

        <template v-else>
          <div
            v-if="weekReview.is_active_week && weekReview.needs_refresh"
            class="p-3 rounded-2xl bg-amber-500/10 border border-amber-500/30 flex flex-wrap items-center justify-between gap-2 text-xs"
          >
            <span class="text-amber-200">Seit der letzten Analyse kamen neue Einträge hinzu.</span>
            <button
              type="button"
              @click="loadWeek(true)"
              :disabled="isRefreshing || weekLoading"
              class="px-3 py-1.5 rounded-xl bg-amber-400/20 border border-amber-400/40 text-amber-200 font-bold"
            >
              {{ isRefreshing ? 'Analysiere…' : '🔄 Aktualisieren' }}
            </button>
          </div>
          <div class="space-y-3 text-sm text-gray-200 leading-relaxed">
            <p v-for="(p, idx) in weekReview.ai.reflection_paragraphs" :key="idx">{{ p }}</p>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs pt-2">
            <div class="p-3.5 rounded-2xl bg-emerald-500/10 border border-emerald-500/25">
              <span class="font-bold text-emerald-300 block mb-1">✨ Lichtblick</span>
              <p class="text-gray-200">{{ weekReview.ai.highlight }}</p>
            </div>
            <div class="p-3.5 rounded-2xl bg-amber-500/10 border border-amber-500/25">
              <span class="font-bold text-amber-300 block mb-1">⚖️ Spannungsfeld</span>
              <p class="text-gray-200">{{ weekReview.ai.tension }}</p>
            </div>
          </div>
          <div class="space-y-1.5 pt-2">
            <span class="text-xs font-bold uppercase tracking-wider text-sky-300">Impulse für nächste Woche</span>
            <ul class="space-y-1 text-xs text-gray-300 list-disc pl-5">
              <li v-for="imp in weekReview.ai.impulses" :key="imp">{{ imp }}</li>
            </ul>
          </div>
          <div class="p-3.5 rounded-2xl bg-indigo-500/10 border border-indigo-500/25 text-xs text-indigo-200">
            💭 <b>Frage an dich:</b> {{ weekReview.ai.question }}
          </div>
        </template>
      </div>
      </template>
    </div>

    <!-- MONTH TAB -->
    <div v-if="activeTab === 'month'" class="space-y-4 sm:space-y-5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-1.5 bg-gray-900/90 border border-gray-800 rounded-2xl p-1">
          <button type="button" @click="shiftMonth(-1)" class="w-10 h-10 rounded-xl hover:bg-gray-800 text-gray-200 font-bold text-lg active:scale-95">‹</button>
          <span class="px-3 text-xs sm:text-sm font-bold text-white capitalize">{{ monthDisplayLabel }}</span>
          <button type="button" @click="shiftMonth(1)" class="w-10 h-10 rounded-xl hover:bg-gray-800 text-gray-200 font-bold text-lg active:scale-95">›</button>
        </div>

        <div class="flex items-center gap-2">
          <button
            v-if="selectedMonth !== getCurrentMonthStr()"
            type="button"
            @click="selectedMonth = getCurrentMonthStr(); loadMonth(false)"
            class="px-3 py-2 rounded-xl bg-cyan-500/15 border border-cyan-500/35 text-xs font-bold text-cyan-200 min-h-[42px]"
          >
            Aktuell
          </button>
          <button @click="loadMonth(true)" :disabled="isRefreshing || monthLoading" class="px-3.5 py-2 rounded-xl bg-gray-900 border border-gray-800 text-xs font-semibold text-gray-300 min-h-[42px] disabled:opacity-50">
            {{ isRefreshing ? 'Analysiere…' : '🔄 Neu analysieren' }}
          </button>
        </div>
      </div>

      <div v-if="monthLoading && !monthReview" class="bg-gray-900 border border-gray-800 rounded-3xl p-6 text-center space-y-2">
        <p class="text-sm font-bold text-white animate-pulse">⏳ Lade Monatskompass…</p>
        <p class="text-xs text-gray-400">Bei neuen Einträgen erstellt Gemini gerade deine Monats-Übersicht.</p>
      </div>

      <div v-else-if="monthError && !monthReview" class="bg-rose-500/10 border border-rose-500/30 rounded-3xl p-5 flex flex-wrap items-center justify-between gap-3">
        <div class="text-xs text-rose-200 space-y-1">
          <p class="font-bold text-sm text-rose-300">Monatsrückblick konnte nicht geladen werden</p>
          <p>{{ monthError }}</p>
        </div>
        <button @click="loadMonth(false)" class="px-4 py-2 rounded-xl bg-rose-500/20 border border-rose-500/40 text-xs font-bold text-rose-200 min-h-[42px]">
          🔄 Erneut versuchen
        </button>
      </div>

      <template v-else-if="monthReview">
        <div v-if="monthError" class="rounded-2xl bg-rose-500/10 border border-rose-500/30 px-4 py-2.5 text-xs text-rose-200 flex items-center justify-between gap-2">
          <span>{{ monthError }}</span>
          <button @click="loadMonth(false)" class="underline font-semibold shrink-0">Erneut laden</button>
        </div>

      <!-- openGym Monthly Summary -->
      <div v-if="monthReview.training?.sessions > 0" class="bg-orange-500/10 border border-orange-500/30 rounded-3xl p-4 sm:p-5 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="text-sm font-extrabold text-orange-200">🏋️ Trainings-Monat (openGym)</h2>
          <span
            v-if="monthReview.training.bodyweight_latest"
            class="px-2.5 py-1 rounded-xl bg-gray-950/80 border border-orange-500/25 text-[11px] font-mono text-gray-200 tabular-nums"
          >
            ⚖️ {{ fmtVol(monthReview.training.bodyweight_latest.weight, 1) }} {{ monthReview.training.unit }}
            <span v-if="monthReview.training.bodyweight_delta !== null && monthReview.training.bodyweight_delta !== undefined" class="text-gray-400 ml-1">
              ({{ monthReview.training.bodyweight_delta > 0 ? '+' : '' }}{{ fmtVol(monthReview.training.bodyweight_delta, 1) }})
            </span>
          </span>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
          <div class="p-3 rounded-xl bg-gray-950/80 border border-white/10">
            <span class="text-gray-400 block text-[11px]">Einheiten</span>
            <b class="text-base font-extrabold text-white tabular-nums">{{ monthReview.training.sessions }}×</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950/80 border border-white/10">
            <span class="text-gray-400 block text-[11px]">Tonnage</span>
            <b class="text-base font-extrabold text-orange-300 tabular-nums">{{ fmtVol(monthReview.training.total_volume / 1000, 1) }} t</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950/80 border border-white/10">
            <span class="text-gray-400 block text-[11px]">Ø Dauer</span>
            <b class="text-base font-extrabold text-sky-300 tabular-nums">
              {{ monthReview.training.sessions ? Math.round(monthReview.training.total_duration_min / monthReview.training.sessions) : 0 }} min
            </b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950/80 border border-white/10">
            <span class="text-gray-400 block text-[11px]">PRs im Monat</span>
            <b class="text-base font-extrabold text-amber-300 tabular-nums">🏆 {{ monthReview.training.pr_count }}</b>
          </div>
        </div>
      </div>

      <div class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-6 space-y-4">
        <h2 class="text-lg font-extrabold text-white">Dein Monat {{ monthDisplayLabel }} in 5 Sätzen</h2>
        <ol class="space-y-2 text-sm text-gray-200 list-decimal pl-5 leading-relaxed">
          <li v-for="(s, idx) in monthReview.ai.five_sentences" :key="idx">{{ s }}</li>
        </ol>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs pt-2">
          <div class="p-3.5 rounded-2xl bg-amber-400/10 border border-amber-400/30">
            <span class="font-bold text-amber-300 block mb-1">🏆 Größter Win</span>
            <p class="text-gray-200">{{ monthReview.ai.biggest_win }}</p>
          </div>
          <div class="p-3.5 rounded-2xl bg-pink-500/10 border border-pink-500/30">
            <span class="font-bold text-pink-300 block mb-1">👥 Soziales</span>
            <p class="text-gray-200">{{ monthReview.ai.social_note }}</p>
          </div>
        </div>
        <div class="p-3.5 rounded-2xl bg-sky-500/10 border border-sky-500/30 text-xs text-sky-200">
          🚀 <b>Fokus für nächsten Monat:</b> {{ monthReview.ai.next_month_focus }}
        </div>
      </div>
      </template>
    </div>

    <!-- INSIGHTS & USAGE TAB -->
    <div v-if="activeTab === 'insights'" class="space-y-5">
      <!-- Local 3-Pillar Insights -->
      <div v-if="insights" class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-6 space-y-5">
        <div>
          <h2 class="text-base font-extrabold text-white">🔍 Was tut mir gut?</h2>
          <p class="text-xs text-gray-400">Rein lokal aus deinen {{ insights.entries_count }} Einträgen berechnet (0,00 €)</p>
        </div>

        <!-- Pillar 1: Habits & measurable routines -->
        <div class="space-y-2.5">
          <h3 class="text-xs font-bold uppercase tracking-wider text-sky-300">⚡ Gewohnheiten &amp; Faktoren</h3>
          <div v-if="!insights.habits_ready" class="p-3.5 rounded-2xl bg-gray-950/80 border border-gray-800 text-xs text-gray-400">
            Ab {{ insights.min_required }} Einträgen (aktuell {{ insights.entries_count }}/{{ insights.min_required }}) berechnen wir verlässliche Gewohnheits-Trends – damit einzelne Ausreißer nichts verzerren.
          </div>
          <div v-else-if="!insights.habits?.length" class="p-3.5 rounded-2xl bg-gray-950/80 border border-gray-800 text-xs text-gray-400">
            Noch kein klares Muster über mindestens 4 Vergleichstage hinweg.
          </div>
          <div v-else class="space-y-2">
            <div
              v-for="f in insights.habits"
              :key="f.label"
              class="p-3.5 rounded-2xl bg-gray-950 border border-gray-800 flex items-center justify-between gap-3 text-xs"
            >
              <div class="min-w-0">
                <span class="font-bold text-white block">{{ f.label }}</span>
                <span class="text-gray-400">
                  Mit: Ø {{ f.avg_with }} ★ vs. Ohne: Ø {{ f.avg_without }} ★ · Basis: {{ f.sample_with }} Tage ({{ f.confidence }})
                </span>
              </div>
              <span
                class="px-2.5 py-1 rounded-full font-mono font-bold shrink-0 tabular-nums"
                :class="f.delta >= 0 ? 'bg-emerald-500/15 text-emerald-300' : 'bg-rose-500/15 text-rose-300'"
              >
                {{ f.delta >= 0 ? '+' : '' }}{{ f.delta }} ★
              </span>
            </div>
          </div>
        </div>

        <!-- Pillar 2: People & Support (based on interaction vibe) -->
        <div v-if="insights.people_vibes?.length" class="space-y-2.5">
          <div>
            <h3 class="text-xs font-bold uppercase tracking-wider text-pink-300">💛 Menschen &amp; Rückhalt</h3>
            <p class="text-[11px] text-gray-500">Bewertet nach deinem Begegnungs-Gefühl – nicht nach der Tagesstimmung.</p>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <div
              v-for="p in insights.people_vibes"
              :key="p.person_id"
              class="p-3 rounded-2xl bg-gray-950 border border-gray-800 flex items-center justify-between gap-2 text-xs"
            >
              <div class="flex items-center gap-2.5 min-w-0">
                <span class="w-2.5 h-2.5 rounded-full shrink-0" :style="{ backgroundColor: p.color || '#ec4899' }"></span>
                <div class="min-w-0">
                  <span class="font-bold text-white block truncate">{{ p.name }}</span>
                  <span class="text-[11px] text-gray-400">{{ p.positive }}/{{ p.total }} positiv</span>
                </div>
              </div>
              <span
                class="px-2.5 py-1 rounded-full text-[11px] font-semibold shrink-0 border"
                :class="
                  p.tone === 'support'
                    ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                    : p.tone === 'positive'
                      ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                      : p.tone === 'draining'
                        ? 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                        : 'bg-gray-800/80 text-gray-300 border-gray-700'
                "
              >
                {{ p.label }}
              </span>
            </div>
          </div>
        </div>

        <!-- Pillar 3: Energizers & Stressors (topics instead of people) -->
        <div v-if="insights.energizers?.length || insights.stressors?.length" class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div v-if="insights.energizers?.length" class="p-3.5 rounded-2xl bg-emerald-500/5 border border-emerald-500/20 space-y-2">
            <h3 class="text-xs font-bold text-emerald-300">✨ Was dir zuletzt Energie gab</h3>
            <ul class="space-y-1.5 text-xs text-gray-200">
              <li v-for="(item, idx) in insights.energizers" :key="idx" class="flex items-start gap-2">
                <span class="font-mono text-[10px] text-emerald-400/80 shrink-0 pt-0.5">{{ item.date.slice(8, 10) }}.{{ item.date.slice(5, 7) }}.</span>
                <span class="leading-snug">{{ item.text }}</span>
              </li>
            </ul>
          </div>

          <div v-if="insights.stressors?.length" class="p-3.5 rounded-2xl bg-rose-500/5 border border-rose-500/20 space-y-2">
            <h3 class="text-xs font-bold text-rose-300">🌧️ Was dich zuletzt belastet hat</h3>
            <ul class="space-y-1.5 text-xs text-gray-200">
              <li v-for="(item, idx) in insights.stressors" :key="idx" class="flex items-start gap-2">
                <span class="font-mono text-[10px] text-rose-400/80 shrink-0 pt-0.5">{{ item.date.slice(8, 10) }}.{{ item.date.slice(5, 7) }}.</span>
                <span class="leading-snug">{{ item.text }}</span>
              </li>
            </ul>
          </div>
        </div>
      </div>

      <!-- AI Usage & Cap -->
      <div v-if="usage" class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-6 space-y-4">
        <div class="flex items-center justify-between">
          <div>
            <h2 class="text-base font-extrabold text-white">💶 KI-Kosten &amp; Guthaben ({{ usage.month }})</h2>
            <p class="text-xs text-gray-400">
              Monats-Cap: {{ usage.cap_eur.toFixed(2) }} € · Quelle:
              <span class="font-semibold" :class="usage.billing?.source === 'bigquery' ? 'text-emerald-300' : 'text-slate-300'">
                {{ usage.billing?.source === 'bigquery' ? 'BigQuery Live' : 'Lokale Schätzung' }}
              </span>
            </p>
          </div>
          <span class="text-lg font-mono font-extrabold text-sky-400 tabular-nums">{{ usage.total_eur.toFixed(4) }} €</span>
        </div>

        <div class="w-full h-3 rounded-full bg-gray-950 overflow-hidden border border-gray-800">
          <div
            class="h-full transition-all"
            :class="usage.status === 'blocked' ? 'bg-rose-500' : usage.status === 'warning' ? 'bg-amber-400' : 'bg-emerald-500'"
            :style="{ width: `${Math.min(100, (usage.total_eur / usage.cap_eur) * 100)}%` }"
          ></div>
        </div>

        <div v-if="usage.billing" class="grid grid-cols-3 gap-2 text-xs">
          <div class="p-3 rounded-xl bg-gray-950 border border-gray-800">
            <span class="text-gray-400 block">Verfügbares Guthaben</span>
            <b class="text-emerald-300 text-sm font-mono tabular-nums">{{ usage.billing.available_credit_eur.toFixed(2) }} €</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950 border border-gray-800">
            <span class="text-gray-400 block">Guthaben gesamt</span>
            <b class="text-white text-sm font-mono tabular-nums">{{ usage.billing.total_credits_granted_eur.toFixed(2) }} €</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950 border border-gray-800">
            <span class="text-gray-400 block">Bisher genutzt</span>
            <b class="text-amber-300 text-sm font-mono tabular-nums">{{ usage.billing.total_credits_used_eur.toFixed(2) }} €</b>
          </div>
        </div>
        <div
          v-if="usage.billing?.by_service?.length && (usage.billing.month_account_gross_eur > usage.total_eur + 0.01)"
          class="rounded-xl bg-gray-950/80 border border-gray-800 px-3 py-2 text-[11px] text-gray-300 space-y-1"
        >
          <div class="flex items-center justify-between text-gray-400">
            <span>GCP-Konto gesamt (BigQuery)</span>
            <span class="font-mono text-gray-200">{{ usage.billing.month_account_gross_eur.toFixed(2) }} €</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <span
              v-for="svc in usage.billing.by_service"
              :key="svc.service"
              class="px-2 py-0.5 rounded-lg bg-gray-900 border border-gray-800 text-[10px] text-gray-300"
            >
              {{ svc.service }}: <b class="font-mono text-white">{{ svc.gross_eur.toFixed(2) }} €</b>
            </span>
          </div>
        </div>
        <p v-if="usage.billing?.error" class="text-[11px] text-amber-300/90">
          ℹ️ {{ usage.billing.error }}
        </p>

        <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
          <div v-for="(val, key) in usage.by_purpose" :key="key" class="p-3 rounded-xl bg-gray-950 border border-gray-800">
            <span class="text-gray-400 block font-mono truncate">{{ key }}</span>
            <b class="text-white tabular-nums">{{ val.calls }}× • {{ val.cost_eur.toFixed(4) }}€</b>
          </div>
        </div>
      </div>

      <!-- openGym Connection Status -->
      <div v-if="opengymStatus" class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-6 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-base font-extrabold text-white">🏋️ openGym Verbindung</h2>
            <p class="text-xs text-gray-400">Automatischer Read-Only-Abgleich von Workouts, PRs & Körpergewicht</p>
          </div>
          <span
            class="px-3 py-1 rounded-full text-xs font-bold"
            :class="opengymStatus.connected ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/35' : 'bg-gray-800 text-gray-400 border border-gray-700'"
          >
            {{ opengymStatus.connected ? 'Verbunden ✓' : 'Nicht verbunden' }}
          </span>
        </div>

        <div v-if="opengymStatus.connected" class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
          <div class="p-3 rounded-xl bg-gray-950 border border-gray-800">
            <span class="text-gray-400 block text-[11px]">Profil</span>
            <b class="text-white truncate block">{{ opengymStatus.profile_name }}</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950 border border-gray-800">
            <span class="text-gray-400 block text-[11px]">Workouts</span>
            <b class="text-orange-300 tabular-nums">{{ opengymStatus.workout_count }}</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950 border border-gray-800">
            <span class="text-gray-400 block text-[11px]">Letztes Training</span>
            <b class="text-white font-mono">{{ opengymStatus.latest_workout_date || '—' }}</b>
          </div>
          <div class="p-3 rounded-xl bg-gray-950 border border-gray-800">
            <span class="text-gray-400 block text-[11px]">Einheit</span>
            <b class="text-white uppercase">{{ opengymStatus.unit }}</b>
          </div>
        </div>

        <p v-else class="text-xs text-gray-400 leading-relaxed">
          {{ opengymStatus.error || 'Binde den openGym data-Ordner per Read-Only Docker-Volume (:ro) ein und setze OPENGYM_DATA_DIR=/opengym-data.' }}
        </p>
      </div>

      <!-- Data Management -->
      <div class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-6 space-y-3">
        <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 class="text-base font-extrabold text-white">🗄️ Datenverwaltung</h2>
            <p class="text-xs text-gray-400">Alle Einträge, Ziele, Menschen und Wins löschen, um komplett neu zu starten.</p>
          </div>
          <button
            type="button"
            @click="resetAllData"
            :disabled="isResetting"
            class="px-4 py-2.5 rounded-xl bg-rose-500/15 border border-rose-500/35 text-rose-300 hover:bg-rose-500/25 text-xs font-bold shrink-0 disabled:opacity-50 min-h-[44px]"
          >
            {{ isResetting ? 'Lösche…' : '🗑️ Alle Daten zurücksetzen' }}
          </button>
        </div>
        <p v-if="resetMessage" class="text-xs text-emerald-300">{{ resetMessage }}</p>
      </div>
    </div>
  </div>
</template>
