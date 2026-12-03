<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import EntryEditor from '../components/EntryEditor.vue'
import WorkoutCard from '../components/WorkoutCard.vue'

const router = useRouter()
const mediaUrl = (path) => `${import.meta.env.BASE_URL}api/media/${path}`

function getCurrentMonthStr() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

const currentMonth = ref(getCurrentMonthStr())
const firstWeekday = ref(0)
const daysData = ref([])
const streakDays = ref(0)
const filterOptions = ref({ goals: [], people: [] })
const allGoals = ref([])
const allPeople = ref([])

// Filters
const filterGoal = ref('')
const filterPerson = ref('')
const filterHighMood = ref(false)
const filterWinsOnly = ref(false)
const filterWorkoutOnly = ref(false)
const filterPrOnly = ref(false)

// Detail Drawer / Sheet
const selectedDayMeta = ref(null)
const selectedEntry = ref(null)
const detailProseTab = ref('prose')
const isEditingDetail = ref(false)
const isCreatingManual = ref(false)

// Swipe support (scoped to calendar grid only)
let touchStartX = 0
let touchStartY = 0

const monthLabel = computed(() => {
  const [y, m] = currentMonth.value.split('-').map(Number)
  const d = new Date(y, m - 1, 1)
  return d.toLocaleDateString('de-DE', { month: 'long', year: 'numeric' })
})

const isCurrentMonth = computed(() => currentMonth.value === getCurrentMonthStr())

function formatGermanDay(isoStr) {
  try {
    const d = new Date(`${isoStr}T12:00:00`)
    return d.toLocaleDateString('de-DE', { weekday: 'long', day: '2-digit', month: 'short', year: 'numeric' })
  } catch {
    return isoStr
  }
}

async function fetchMetadata() {
  try {
    const [gRes, pRes] = await Promise.all([fetch('/api/goals'), fetch('/api/people')])
    if (gRes.ok) allGoals.value = await gRes.json()
    if (pRes.ok) allPeople.value = await pRes.json()
  } catch {}
}

async function fetchCalendar() {
  try {
    const res = await fetch(`/api/calendar?month=${currentMonth.value}`)
    if (!res.ok) return
    const data = await res.json()
    firstWeekday.value = data.first_weekday || 0
    daysData.value = data.days || []
    streakDays.value = data.streak_days || 0
    filterOptions.value = data.filter_options || { goals: [], people: [] }
  } catch (e) {
    console.error(e)
  }
}

function shiftMonth(delta) {
  const [y, m] = currentMonth.value.split('-').map(Number)
  const d = new Date(y, m - 1 + delta, 1)
  currentMonth.value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
  fetchCalendar()
}

function jumpToCurrentMonth() {
  currentMonth.value = getCurrentMonthStr()
  fetchCalendar()
}

function onGridTouchStart(e) {
  if (selectedDayMeta.value) return
  touchStartX = e.changedTouches[0].clientX
  touchStartY = e.changedTouches[0].clientY
}

function onGridTouchEnd(e) {
  if (selectedDayMeta.value) return
  const dx = e.changedTouches[0].clientX - touchStartX
  const dy = e.changedTouches[0].clientY - touchStartY
  if (Math.abs(dx) > 65 && Math.abs(dx) > Math.abs(dy) * 1.5) {
    shiftMonth(dx < 0 ? 1 : -1)
  }
}

const hasActiveFilter = computed(() =>
  Boolean(
    filterGoal.value ||
    filterPerson.value ||
    filterHighMood.value ||
    filterWinsOnly.value ||
    filterWorkoutOnly.value ||
    filterPrOnly.value
  )
)

function matchesFilter(day) {
  if (!hasActiveFilter.value) return true
  if (filterWorkoutOnly.value && !day.has_workout) return false
  if (filterPrOnly.value && !day.has_pr) return false
  const needsEntry = Boolean(filterGoal.value || filterPerson.value || filterHighMood.value || filterWinsOnly.value)
  if (needsEntry && !day.has_entry) return false
  if (filterGoal.value && !day.goals.some((g) => g.goal_id === filterGoal.value)) return false
  if (filterPerson.value && !day.people.some((p) => String(p.id) === String(filterPerson.value))) return false
  if (filterHighMood.value && (day.mood || 0) < 8) return false
  if (filterWinsOnly.value && !day.has_win) return false
  return true
}

function getDayClass(day) {
  const todayStr = new Date().toISOString().slice(0, 10)
  let cls = ''
  if (!day.has_entry) {
    cls = day.has_workout
      ? 'bg-orange-500/[0.06] border-orange-500/25 text-gray-300 hover:border-orange-400/50'
      : 'bg-gray-950/60 border-gray-800/70 text-gray-500 hover:border-gray-700'
  } else if (day.mood >= 8) {
    cls = 'bg-emerald-500/15 border-emerald-500/45 text-emerald-100 hover:border-emerald-400'
  } else if (day.mood >= 6) {
    cls = 'bg-teal-500/10 border-teal-500/35 text-teal-100 hover:border-teal-400'
  } else if (day.mood >= 5) {
    cls = 'bg-gray-800/70 border-gray-700 text-gray-200 hover:border-gray-500'
  } else {
    cls = 'bg-rose-500/15 border-rose-500/45 text-rose-100 hover:border-rose-400'
  }

  if (day.date === todayStr) {
    cls += ' ring-2 ring-sky-400 border-sky-400'
  }
  if (hasActiveFilter.value) {
    cls += matchesFilter(day) ? ' ring-1 ring-amber-400/70' : ' opacity-25'
  }
  return cls
}

function moodPillClass(mood) {
  if (mood >= 8) return 'bg-emerald-500/25 text-emerald-200'
  if (mood >= 6) return 'bg-teal-500/25 text-teal-200'
  if (mood >= 5) return 'bg-gray-700/70 text-gray-200'
  return 'bg-rose-500/25 text-rose-200'
}

function vibeEmoji(vibe) {
  if (vibe > 0) return '😊'
  if (vibe < 0) return '😕'
  return '😐'
}

async function openDay(day) {
  selectedDayMeta.value = day
  selectedEntry.value = null
  isEditingDetail.value = false
  isCreatingManual.value = false
  detailProseTab.value = 'prose'

  const res = await fetch(`/api/entries/${day.date}`)
  if (res.ok) {
    const data = await res.json()
    selectedEntry.value = data
  }
}

async function handleEntrySaved(updated) {
  isEditingDetail.value = false
  isCreatingManual.value = false
  if (updated) {
    selectedEntry.value = { exists: true, ...updated }
  }
  if (selectedDayMeta.value) {
    selectedDayMeta.value = { ...selectedDayMeta.value, has_entry: true }
  }
  await Promise.all([fetchCalendar(), fetchMetadata()])
}

async function handleEntryDeleted() {
  isEditingDetail.value = false
  selectedEntry.value = null
  if (selectedDayMeta.value) {
    selectedDayMeta.value = { ...selectedDayMeta.value, has_entry: false }
  }
  await fetchCalendar()
}

function goToCapture(dt) {
  router.push({ path: '/', query: { date: dt } })
}

onMounted(() => {
  fetchCalendar()
  fetchMetadata()
})
</script>

<template>
  <div class="space-y-4 sm:space-y-5">
    <!-- Header & Month Stepper -->
    <div class="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3">
      <div>
        <h1 class="text-2xl font-extrabold text-white tracking-tight">Kalender</h1>
        <p class="text-xs text-gray-400">
          Farbe = Stimmung • 🔥 Streak: <b class="text-amber-300 tabular-nums">{{ streakDays }} Tage</b>
        </p>
      </div>

      <div class="flex items-center gap-2 w-full sm:w-auto justify-between sm:justify-end">
        <div class="flex items-center gap-1.5 bg-gray-900/90 border border-gray-800 rounded-2xl p-1 flex-1 sm:flex-none justify-between">
          <button
            type="button"
            @click="shiftMonth(-1)"
            class="w-10 h-10 rounded-xl hover:bg-gray-800 text-gray-200 font-bold text-lg active:scale-95 transition"
            aria-label="Vorheriger Monat"
          >‹</button>
          <span class="px-3 text-sm font-bold text-white capitalize text-center">{{ monthLabel }}</span>
          <button
            type="button"
            @click="shiftMonth(1)"
            class="w-10 h-10 rounded-xl hover:bg-gray-800 text-gray-200 font-bold text-lg active:scale-95 transition"
            aria-label="Nächster Monat"
          >›</button>
        </div>

        <button
          v-if="!isCurrentMonth"
          type="button"
          @click="jumpToCurrentMonth"
          class="px-3 py-2.5 rounded-2xl bg-sky-500/15 border border-sky-500/35 text-xs font-bold text-sky-300 min-h-[44px] shrink-0"
        >
          Heute
        </button>
      </div>
    </div>

    <!-- Horizontal Touch Filter Strip -->
    <div class="flex items-center gap-2 overflow-x-auto no-scrollbar sm:flex-wrap bg-gray-900/75 border border-gray-800 rounded-2xl p-2.5 text-xs">
      <select v-model="filterPerson" class="bg-gray-950 border border-gray-800 rounded-xl px-2.5 py-2 text-gray-200 shrink-0 min-h-[38px]">
        <option value="">👥 Alle Menschen</option>
        <option v-for="p in filterOptions.people" :key="p.id" :value="p.id">{{ p.name }}</option>
      </select>

      <select v-model="filterGoal" class="bg-gray-950 border border-gray-800 rounded-xl px-2.5 py-2 text-gray-200 shrink-0 min-h-[38px]">
        <option value="">🎯 Alle Ziele</option>
        <option v-for="g in filterOptions.goals" :key="g.goal_id" :value="g.goal_id">{{ g.emoji }} {{ g.title }}</option>
      </select>

      <button
        @click="filterHighMood = !filterHighMood"
        class="px-3 py-2 rounded-xl border font-semibold transition shrink-0 min-h-[38px]"
        :class="filterHighMood ? 'bg-emerald-500/20 border-emerald-500/40 text-emerald-300' : 'bg-gray-950 border-gray-800 text-gray-400'"
      >
        ★ ≥ 8
      </button>

      <button
        @click="filterWinsOnly = !filterWinsOnly"
        class="px-3 py-2 rounded-xl border font-semibold transition shrink-0 min-h-[38px]"
        :class="filterWinsOnly ? 'bg-amber-400/20 border-amber-400/40 text-amber-300' : 'bg-gray-950 border-gray-800 text-gray-400'"
      >
        📌 Mit Wins
      </button>

      <button
        @click="filterWorkoutOnly = !filterWorkoutOnly"
        class="px-3 py-2 rounded-xl border font-semibold transition shrink-0 min-h-[38px]"
        :class="filterWorkoutOnly ? 'bg-orange-500/20 border-orange-500/40 text-orange-300' : 'bg-gray-950 border-gray-800 text-gray-400'"
      >
        🏋️ Training
      </button>

      <button
        @click="filterPrOnly = !filterPrOnly"
        class="px-3 py-2 rounded-xl border font-semibold transition shrink-0 min-h-[38px]"
        :class="filterPrOnly ? 'bg-amber-500/20 border-amber-500/40 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-400'"
      >
        🏆 Mit PR
      </button>

      <button
        v-if="hasActiveFilter"
        @click="filterGoal = ''; filterPerson = ''; filterHighMood = false; filterWinsOnly = false; filterWorkoutOnly = false; filterPrOnly = false"
        class="text-gray-300 hover:text-white px-2.5 py-2 shrink-0 min-h-[38px]"
      >
        ✕ Reset
      </button>
    </div>

    <!-- Calendar Grid (swipe scoped here only) -->
    <div
      class="glass-card rounded-3xl p-2.5 sm:p-5 shadow-2xl"
      @touchstart="onGridTouchStart"
      @touchend="onGridTouchEnd"
    >
      <div class="grid grid-cols-7 gap-1 sm:gap-2.5 text-center mb-2 text-[11px] font-bold uppercase text-gray-500">
        <span>Mo</span><span>Di</span><span>Mi</span><span>Do</span><span>Fr</span><span>Sa</span><span>So</span>
      </div>

      <div class="grid grid-cols-7 gap-1 sm:gap-2.5">
        <div v-for="n in firstWeekday" :key="'e-' + n" class="min-h-[60px] sm:min-h-[98px] rounded-xl sm:rounded-2xl bg-gray-950/20"></div>

        <button
          v-for="d in daysData"
          :key="d.date"
          type="button"
          @click="openDay(d)"
          class="min-h-[60px] sm:min-h-[98px] rounded-xl sm:rounded-2xl p-1 sm:p-2.5 flex flex-col justify-between border text-left transition transform active:scale-95 overflow-hidden"
          :class="getDayClass(d)"
        >
          <!-- Top row -->
          <div class="flex justify-between items-center w-full text-[11px] font-bold leading-none">
            <span class="tabular-nums">{{ d.day_number }}</span>
            <span class="flex items-center gap-0.5">
              <span v-if="d.has_pr" class="text-[10px]" title="Persönliche Bestleistung (PR)">🏆</span>
              <span v-else-if="d.has_workout" class="text-[10px]" :title="d.workout_names?.join(', ') || 'Training'">🏋️</span>
              <span v-if="d.has_win" class="text-[10px]" title="Win an diesem Tag">📌</span>
              <span v-if="d.mood" class="hidden sm:inline font-mono text-[10px] tabular-nums">★{{ d.mood }}</span>
            </span>
          </div>

          <!-- Mobile compact mood pill (prevents collision with day number on 360px screens) -->
          <div v-if="d.has_entry && d.mood" class="sm:hidden flex justify-center my-0.5">
            <span
              class="px-1.5 py-0.5 rounded-md text-[10px] font-mono font-bold tabular-nums leading-none"
              :class="moodPillClass(d.mood)"
            >
              {{ d.mood }}
            </span>
          </div>

          <!-- Desktop title preview -->
          <div v-if="d.title" class="hidden sm:block text-[11px] font-medium leading-tight line-clamp-2 opacity-90 my-1">
            {{ d.title }}
          </div>

          <!-- Bottom Dots: Goals + People -->
          <div class="flex items-center justify-between gap-0.5 w-full min-h-[10px]">
            <div class="flex items-center gap-0.5 flex-wrap">
              <span
                v-for="g in d.goals.slice(0, 3)"
                :key="g.goal_id"
                class="w-1.5 h-1.5 sm:w-2 sm:h-2 rounded-full"
                :style="{ backgroundColor: g.color }"
                :title="g.title"
              ></span>
            </div>

            <!-- Mobile people indicator -->
            <div v-if="d.people.length" class="sm:hidden flex items-center">
              <span
                class="w-2 h-2 rounded-full ring-1 ring-gray-900"
                :style="{ backgroundColor: d.people[0].color }"
              ></span>
            </div>

            <!-- Desktop people initials -->
            <div class="hidden sm:flex -space-x-1">
              <span
                v-for="p in d.people.slice(0, 2)"
                :key="p.id"
                class="w-4 h-4 rounded-full text-[8px] font-bold flex items-center justify-center text-gray-950 ring-1 ring-gray-900"
                :style="{ backgroundColor: p.color }"
                :title="p.name"
              >
                {{ p.initials }}
              </span>
            </div>
          </div>
        </button>
      </div>
    </div>

    <!-- Day Detail Bottom-Sheet / Drawer -->
    <div
      v-if="selectedDayMeta"
      class="fixed inset-0 bg-black/75 backdrop-blur-sm z-50 flex items-end md:items-stretch md:justify-end sheet-fade"
      @click.self="selectedDayMeta = null"
    >
      <div class="bg-gray-900 border-t md:border-t-0 md:border-l border-white/10 w-full md:max-w-lg rounded-t-3xl md:rounded-none p-4 sm:p-6 pb-sheet-safe max-h-[90vh] md:max-h-full overflow-y-auto overscroll-contain space-y-5 sheet-up">
        <div class="sheet-handle md:hidden"></div>

        <div class="flex items-start justify-between gap-3 border-b border-gray-800 pb-3">
          <div class="min-w-0">
            <span class="text-xs font-mono text-gray-400">{{ formatGermanDay(selectedDayMeta.date) }}</span>
            <h2 class="text-lg sm:text-xl font-extrabold text-white truncate">
              {{ isCreatingManual ? 'Neuer Eintrag' : (selectedEntry?.exists ? (selectedEntry.title || 'Tageseintrag') : 'Kein Eintrag') }}
            </h2>
          </div>
          <button
            @click="selectedDayMeta = null"
            class="w-10 h-10 rounded-xl bg-gray-800 text-gray-300 font-bold shrink-0"
            aria-label="Schließen"
          >✕</button>
        </div>

        <!-- Empty Day -->
        <div v-if="!selectedDayMeta.has_entry">
          <EntryEditor
            v-if="isCreatingManual"
            :entry-date="selectedDayMeta.date"
            :is-new="true"
            :all-goals="allGoals"
            :all-people="allPeople"
            @saved="handleEntrySaved"
            @cancel="isCreatingManual = false"
          />

          <div v-else class="py-6 text-center space-y-4">
            <p class="text-sm text-gray-400">Für diesen Tag gibt es noch keinen Eintrag.</p>
            <div class="flex flex-col sm:flex-row items-stretch sm:items-center justify-center gap-2.5">
              <button
                @click="goToCapture(selectedDayMeta.date)"
                class="px-5 py-3 rounded-2xl bg-gradient-to-r from-sky-500 to-emerald-500 text-white text-xs font-bold min-h-[46px]"
              >
                🎙️ Für diesen Tag einsprechen
              </button>
              <button
                @click="isCreatingManual = true"
                class="px-5 py-3 rounded-2xl bg-gray-800 border border-gray-700 text-white text-xs font-bold min-h-[46px]"
              >
                ✍️ Direkt schreiben
              </button>
            </div>

            <div v-if="selectedEntry?.workouts?.length || selectedEntry?.bodyweight" class="pt-3 border-t border-gray-800">
              <WorkoutCard
                :workouts="selectedEntry.workouts || []"
                :bodyweight="selectedEntry.bodyweight || null"
                :entry-date="selectedDayMeta.date"
                @win-pinned="openDay(selectedDayMeta); fetchCalendar()"
              />
            </div>

            <div v-if="selectedEntry?.done_tasks?.length" class="text-left pt-3 border-t border-gray-800 space-y-2">
              <span class="text-xs font-bold uppercase tracking-wider text-emerald-300">✅ Erledigte Tickets</span>
              <div class="flex flex-wrap gap-2">
                <div
                  v-for="t in selectedEntry.done_tasks"
                  :key="t.id"
                  class="flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-gray-950 border border-emerald-500/30 text-xs"
                >
                  <span
                    v-if="t.label_name"
                    class="px-1.5 py-0.5 rounded text-[10px] font-bold text-gray-950"
                    :style="{ backgroundColor: t.label_color }"
                  >{{ t.label_name }}</span>
                  <span class="text-gray-200">{{ t.title }}</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- Filled Day: Full Editor -->
        <EntryEditor
          v-else-if="selectedEntry?.exists && isEditingDetail"
          :entry-date="selectedEntry.entry_date"
          :entry="selectedEntry"
          :all-goals="allGoals"
          :all-people="allPeople"
          @saved="handleEntrySaved"
          @deleted="handleEntryDeleted"
          @cancel="isEditingDetail = false"
        />

        <!-- Filled Day: Read Mode -->
        <div v-else-if="selectedEntry?.exists" class="space-y-5">
          <!-- Action Pills -->
          <div class="flex items-center gap-2">
            <button
              type="button"
              @click="isEditingDetail = true"
              class="flex-1 px-4 py-2.5 rounded-xl bg-sky-500/15 border border-sky-500/35 text-sky-200 text-xs font-bold min-h-[42px]"
            >
              ✏️ Bearbeiten
            </button>
            <button
              type="button"
              @click="goToCapture(selectedEntry.entry_date)"
              class="flex-1 px-4 py-2.5 rounded-xl bg-gray-800 border border-gray-700 text-gray-200 text-xs font-bold min-h-[42px]"
            >
              🎙️ Nachtrag einsprechen
            </button>
          </div>

          <!-- Mood / Energy / Sleep Pills -->
          <div class="flex flex-wrap gap-2 text-xs font-mono">
            <span class="px-3 py-1 rounded-full bg-sky-500/15 text-sky-300 border border-sky-500/30">★ Stimmung {{ selectedEntry.mood }}/10</span>
            <span class="px-3 py-1 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">⚡ Energie {{ selectedEntry.energy }}/10</span>
            <span v-if="selectedEntry.sleep_hours" class="px-3 py-1 rounded-full bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">😴 {{ selectedEntry.sleep_hours }}h</span>
          </div>

          <!-- Emotions -->
          <div v-if="selectedEntry.emotions?.length" class="flex flex-wrap gap-1.5">
            <span
              v-for="emo in selectedEntry.emotions"
              :key="emo"
              class="px-2.5 py-1 rounded-full bg-gray-950 border border-gray-800 text-[11px] font-semibold text-gray-300"
            >
              {{ emo }}
            </span>
          </div>

          <!-- Prose vs Original -->
          <div class="space-y-2">
            <div class="inline-flex rounded-xl bg-gray-950 p-1 border border-gray-800 text-xs">
              <button @click="detailProseTab = 'prose'" class="px-3 py-1.5 rounded-lg font-semibold" :class="detailProseTab === 'prose' ? 'bg-sky-500/20 text-sky-300' : 'text-gray-400'">✨ Prosa</button>
              <button @click="detailProseTab = 'transcript'" class="px-3 py-1.5 rounded-lg font-semibold" :class="detailProseTab === 'transcript' ? 'bg-gray-800 text-white' : 'text-gray-400'">🎙️ Original</button>
            </div>
            <p class="text-sm text-gray-200 leading-relaxed whitespace-pre-line bg-gray-950 p-4 rounded-2xl border border-gray-800/80">
              {{ detailProseTab === 'prose' ? selectedEntry.prose : selectedEntry.raw_transcript }}
            </p>
          </div>

          <!-- Highlights & Lowlights -->
          <div v-if="selectedEntry.highlights?.length || selectedEntry.lowlights?.length" class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
            <div v-if="selectedEntry.highlights?.length" class="p-3 rounded-2xl bg-emerald-500/10 border border-emerald-500/25 space-y-1">
              <span class="font-bold text-emerald-300 block">✨ Highlights</span>
              <ul class="list-disc pl-4 space-y-0.5 text-gray-200">
                <li v-for="h in selectedEntry.highlights" :key="h">{{ h }}</li>
              </ul>
            </div>
            <div v-if="selectedEntry.lowlights?.length" class="p-3 rounded-2xl bg-rose-500/10 border border-rose-500/25 space-y-1">
              <span class="font-bold text-rose-300 block">🌧️ Lowlights</span>
              <ul class="list-disc pl-4 space-y-0.5 text-gray-200">
                <li v-for="l in selectedEntry.lowlights" :key="l">{{ l }}</li>
              </ul>
            </div>
          </div>

          <!-- Original Audio Clips Player -->
          <div v-if="selectedEntry.audio_clips?.length" class="space-y-2">
            <span class="text-xs font-bold uppercase tracking-wider text-gray-400">🎙️ Original-Sprachnotizen</span>
            <div v-for="(clip, idx) in selectedEntry.audio_clips" :key="clip.id" class="bg-gray-950 p-2.5 rounded-xl border border-gray-800 space-y-1">
              <span class="text-[11px] text-gray-400 font-mono">Aufnahme #{{ idx + 1 }}</span>
              <audio controls :src="mediaUrl(clip.path)" class="w-full h-9"></audio>
            </div>
          </div>

          <!-- Goals (live from selectedEntry.goal_logs) -->
          <div v-if="selectedEntry.goal_logs?.length" class="space-y-1.5">
            <span class="text-xs font-bold uppercase tracking-wider text-gray-400">🎯 Ziele</span>
            <div class="flex flex-wrap gap-2">
              <span v-for="g in selectedEntry.goal_logs" :key="g.goal_id" class="px-3 py-1.5 rounded-xl bg-gray-950 border border-gray-800 text-xs">
                {{ g.emoji }} {{ g.title }}
                <b class="text-sky-400 ml-1">{{ g.hours !== null && g.hours !== undefined ? `${g.hours}h` : `${g.count ?? 1}×` }}</b>
                <span v-if="g.note" class="text-gray-400 ml-1">({{ g.note }})</span>
              </span>
            </div>
          </div>

          <!-- openGym Workouts -->
          <WorkoutCard
            v-if="selectedEntry.workouts?.length || selectedEntry.bodyweight"
            :workouts="selectedEntry.workouts || []"
            :bodyweight="selectedEntry.bodyweight || null"
            :entry-date="selectedEntry.entry_date"
            :existing-wins="selectedEntry.wins || []"
            @win-pinned="openDay(selectedDayMeta); fetchCalendar()"
          />

          <!-- Done Kanban Tasks -->
          <div v-if="selectedEntry.done_tasks?.length" class="space-y-1.5">
            <span class="text-xs font-bold uppercase tracking-wider text-emerald-300">✅ Erledigte Tickets</span>
            <div class="flex flex-wrap gap-2">
              <div
                v-for="t in selectedEntry.done_tasks"
                :key="t.id"
                class="flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-gray-950 border border-emerald-500/30 text-xs"
              >
                <span
                  v-if="t.label_name"
                  class="px-1.5 py-0.5 rounded text-[10px] font-bold text-gray-950"
                  :style="{ backgroundColor: t.label_color }"
                >{{ t.label_name }}</span>
                <span class="text-gray-200">{{ t.title }}</span>
              </div>
            </div>
          </div>

          <!-- People -->
          <div v-if="selectedEntry.interactions?.length" class="space-y-1.5">
            <span class="text-xs font-bold uppercase tracking-wider text-gray-400">👥 Menschen</span>
            <div class="space-y-1.5">
              <div v-for="i in selectedEntry.interactions" :key="i.id || i.name" class="p-2.5 rounded-xl bg-gray-950 border border-gray-800 text-xs flex items-center justify-between gap-2">
                <span>
                  <b class="text-white">{{ i.name }}</b>
                  <span class="text-gray-400"> ({{ i.kind }})</span>
                  <span v-if="i.summary"> — {{ i.summary }}</span>
                </span>
                <span class="shrink-0">{{ vibeEmoji(i.vibe) }}</span>
              </div>
            </div>
          </div>

          <!-- Wins -->
          <div v-if="selectedEntry.wins?.length" class="space-y-1.5">
            <span class="text-xs font-bold uppercase tracking-wider text-amber-300">📌 Wins</span>
            <div v-for="w in selectedEntry.wins" :key="w.id" class="p-2.5 rounded-xl bg-amber-400/10 border border-amber-400/30 text-xs text-amber-100 font-semibold">
              {{ w.emoji }} {{ w.title }}
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
