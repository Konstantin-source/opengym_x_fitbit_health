<script setup>
import { ref, computed, watch } from 'vue'

const props = defineProps({
  entryDate: { type: String, required: true },
  entry: { type: Object, default: null },
  allGoals: { type: Array, default: () => [] },
  allPeople: { type: Array, default: () => [] },
  isNew: { type: Boolean, default: false },
  inSheet: { type: Boolean, default: false },
})

const emit = defineEmits(['saved', 'deleted', 'cancel'])
const mediaUrl = (path) => `${import.meta.env.BASE_URL}api/media/${path}`

const textTab = ref('prose') // 'prose' | 'transcript'
const title = ref('')
const prose = ref('')
const rawTranscript = ref('')
const mood = ref(7)
const energy = ref(7)
const sleepEnabled = ref(false)
const sleepHours = ref(7.5)
const emotions = ref([])
const highlights = ref([])
const lowlights = ref([])
const goalLogs = ref([])
const interactions = ref([])
const deleteClipIds = ref([])

const newEmotion = ref('')
const newHighlight = ref('')
const newLowlight = ref('')
const selectedNewPersonId = ref('')
const customPersonName = ref('')
const customPersonCircle = ref('Freunde')

const isSaving = ref(false)
const isDeleting = ref(false)
const confirmDeleteStep = ref(false)
const errorMsg = ref('')

const emotionPresets = ['glücklich', 'fokussiert', 'dankbar', 'müde', 'entspannt', 'gestresst', 'stolz', 'motiviert']
const interactionKinds = ['persönlich', 'Call', 'Nachricht', 'Gruppe']
const circles = ['Partner·in', 'Enge Freunde', 'Familie', 'Freunde', 'Kolleg·innen']

function hydrateFromEntry() {
  const e = props.entry
  title.value = e?.title || ''
  prose.value = e?.prose || ''
  rawTranscript.value = e?.raw_transcript || ''
  mood.value = e?.mood ?? 7
  energy.value = e?.energy ?? 7
  const hasSleep = e?.sleep_hours !== null && e?.sleep_hours !== undefined
  sleepEnabled.value = hasSleep
  sleepHours.value = hasSleep ? Number(e.sleep_hours) : 7.5
  emotions.value = [...(e?.emotions || [])]
  highlights.value = [...(e?.highlights || [])]
  lowlights.value = [...(e?.lowlights || [])]
  goalLogs.value = (e?.goal_logs || []).map((gl) => ({
    goal_id: gl.goal_id,
    hours: gl.hours ?? null,
    count: gl.count ?? null,
    note: gl.note || '',
  }))
  interactions.value = (e?.interactions || []).map((i) => ({
    matched_person_id: i.person_id ?? null,
    name: i.name || '',
    circle: i.circle || 'Freunde',
    color: i.color || '#10b981',
    kind: i.kind || 'persönlich',
    summary: i.summary || '',
    vibe: i.vibe ?? 1,
  }))
  deleteClipIds.value = []
  confirmDeleteStep.value = false
  errorMsg.value = ''
  textTab.value = 'prose'
}

watch(
  () => [props.entry, props.entryDate, props.isNew],
  () => hydrateFromEntry(),
  { immediate: true }
)

function getGoalMeta(gid) {
  const fromList = props.allGoals.find((g) => g.goal_id === gid)
  if (fromList) return fromList
  const fromEntry = (props.entry?.goal_logs || []).find((g) => g.goal_id === gid)
  return fromEntry || { goal_id: gid, title: gid, emoji: '🎯', kind: 'hours', color: '#38bdf8' }
}

const availableGoals = computed(() => {
  const used = new Set(goalLogs.value.map((g) => g.goal_id))
  return props.allGoals.filter((g) => !used.has(g.goal_id))
})

const availablePeople = computed(() => {
  const usedIds = new Set(interactions.value.map((i) => i.matched_person_id).filter(Boolean))
  const usedNames = new Set(interactions.value.map((i) => i.name.toLowerCase()))
  return props.allPeople.filter((p) => !usedIds.has(p.id) && !usedNames.has(p.name.toLowerCase()))
})

function addEmotion(val) {
  const clean = (val || newEmotion.value).trim()
  if (!clean || emotions.value.length >= 6) return
  if (!emotions.value.some((x) => x.toLowerCase() === clean.toLowerCase())) {
    emotions.value.push(clean)
  }
  if (!val) newEmotion.value = ''
}

function removeEmotion(idx) {
  emotions.value.splice(idx, 1)
}

function addHighlight() {
  const clean = newHighlight.value.trim()
  if (!clean || highlights.value.length >= 5) return
  highlights.value.push(clean)
  newHighlight.value = ''
}

function addLowlight() {
  const clean = newLowlight.value.trim()
  if (!clean || lowlights.value.length >= 5) return
  lowlights.value.push(clean)
  newLowlight.value = ''
}

function addGoalLog(gid) {
  if (!gid) return
  if (goalLogs.value.some((g) => g.goal_id === gid)) return
  const meta = getGoalMeta(gid)
  goalLogs.value.push({
    goal_id: gid,
    hours: meta.kind === 'hours' ? 1.0 : null,
    count: meta.kind === 'count' ? 1 : null,
    note: '',
  })
}

function stepGoalValue(gl, delta) {
  const meta = getGoalMeta(gl.goal_id)
  if (meta.kind === 'count') {
    gl.count = Math.max(0, Math.min(20, (Number(gl.count) || 0) + delta))
  } else {
    const next = Math.round(((Number(gl.hours) || 0) + delta) * 2) / 2
    gl.hours = Math.max(0, Math.min(24, next))
  }
}

function addExistingPerson(pid) {
  if (!pid) return
  const p = props.allPeople.find((x) => String(x.id) === String(pid))
  if (!p) return
  interactions.value.push({
    matched_person_id: p.id,
    name: p.name,
    circle: p.circle || 'Freunde',
    color: p.color || '#10b981',
    kind: 'persönlich',
    summary: '',
    vibe: 1,
  })
  selectedNewPersonId.value = ''
}

function addCustomPerson() {
  const name = customPersonName.value.trim()
  if (!name) return
  const existing = props.allPeople.find((p) => p.name.toLowerCase() === name.toLowerCase())
  if (existing) {
    if (!interactions.value.some((i) => i.matched_person_id === existing.id)) {
      addExistingPerson(existing.id)
    }
  } else if (!interactions.value.some((i) => i.name.toLowerCase() === name.toLowerCase())) {
    interactions.value.push({
      matched_person_id: null,
      name,
      circle: customPersonCircle.value,
      color: '#ec4899',
      kind: 'persönlich',
      summary: '',
      vibe: 1,
    })
  }
  customPersonName.value = ''
}

function toggleClipDelete(clipId) {
  if (deleteClipIds.value.includes(clipId)) {
    deleteClipIds.value = deleteClipIds.value.filter((id) => id !== clipId)
  } else {
    deleteClipIds.value = [...deleteClipIds.value, clipId]
  }
}

async function saveChanges() {
  errorMsg.value = ''
  const cleanProse = prose.value.trim()
  const cleanTranscript = rawTranscript.value.trim()
  if (props.isNew && !cleanProse && !title.value.trim()) {
    errorMsg.value = 'Bitte gib mindestens einen Titel oder Text ein.'
    return
  }

  isSaving.value = true
  try {
    const cleanGoals = goalLogs.value.map((gl) => {
      const meta = getGoalMeta(gl.goal_id)
      return {
        goal_id: gl.goal_id,
        hours: meta.kind === 'hours' ? Number(gl.hours || 0) : null,
        count: meta.kind === 'count' ? Number(gl.count || 0) : null,
        note: (gl.note || '').trim(),
      }
    })

    const cleanPeople = interactions.value
      .filter((i) => i.name.trim())
      .map((i) => ({
        name: i.name.trim(),
        matched_person_id: i.matched_person_id ?? null,
        circle: i.circle || 'Freunde',
        kind: i.kind || 'persönlich',
        summary: (i.summary || '').trim(),
        vibe: Number(i.vibe ?? 1),
        create_if_new: true,
      }))

    const cleanEmotions = emotions.value.map((x) => x.trim()).filter(Boolean)
    const cleanHighlights = highlights.value.map((x) => x.trim()).filter(Boolean)
    const cleanLowlights = lowlights.value.map((x) => x.trim()).filter(Boolean)

    if (props.isNew) {
      const res = await fetch(`/api/entries/${props.entryDate}/confirm`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: title.value.trim() || 'Tageseintrag',
          prose: cleanProse || title.value.trim(),
          raw_transcript: cleanTranscript || cleanProse || title.value.trim(),
          mood: Number(mood.value),
          energy: Number(energy.value),
          sleep_hours: sleepEnabled.value ? Number(sleepHours.value) : null,
          emotions: cleanEmotions,
          highlights: cleanHighlights,
          lowlights: cleanLowlights,
          goal_logs: cleanGoals,
          people: cleanPeople,
          accepted_wins: [],
          accepted_new_goals: [],
        }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || 'Eintrag konnte nicht gespeichert werden.')
      }
      const entryRes = await fetch(`/api/entries/${props.entryDate}`)
      const savedEntry = entryRes.ok ? await entryRes.json() : null
      emit('saved', savedEntry)
    } else {
      const res = await fetch(`/api/entries/${props.entryDate}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: title.value.trim() || 'Tageseintrag',
          prose: prose.value,
          raw_transcript: rawTranscript.value,
          mood: Number(mood.value),
          energy: Number(energy.value),
          sleep_hours: sleepEnabled.value ? Number(sleepHours.value) : null,
          clear_sleep_hours: !sleepEnabled.value,
          emotions: cleanEmotions,
          highlights: cleanHighlights,
          lowlights: cleanLowlights,
          goal_logs: cleanGoals,
          people: cleanPeople,
          delete_audio_clip_ids: deleteClipIds.value,
        }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || 'Änderungen konnten nicht gespeichert werden.')
      }
      const updated = await res.json()
      emit('saved', updated)
    }
  } catch (err) {
    errorMsg.value = err.message || 'Fehler beim Speichern.'
  } finally {
    isSaving.value = false
  }
}

async function deleteEntry() {
  if (props.isNew) return
  isDeleting.value = true
  errorMsg.value = ''
  try {
    const res = await fetch(`/api/entries/${props.entryDate}`, { method: 'DELETE' })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Eintrag konnte nicht gelöscht werden.')
    }
    emit('deleted', props.entryDate)
  } catch (err) {
    errorMsg.value = err.message
  } finally {
    isDeleting.value = false
  }
}
</script>

<template>
  <div class="space-y-5">
    <!-- Title -->
    <div class="space-y-1.5">
      <label class="text-[11px] font-bold uppercase tracking-wider text-gray-400 block">Tagestitel</label>
      <input
        v-model="title"
        placeholder="z. B. Produktiver Lerntag & Abend mit Freunden"
        class="w-full bg-gray-950 border border-gray-800 focus:border-sky-500 rounded-2xl px-3.5 py-2.5 text-sm sm:text-base font-bold text-white focus:outline-none min-h-[44px]"
      />
    </div>

    <!-- Prose / Original Transcript Tabs -->
    <div class="space-y-2">
      <div class="flex items-center justify-between gap-2">
        <div class="inline-flex rounded-xl bg-gray-950 p-1 border border-gray-800 text-xs">
          <button
            type="button"
            @click="textTab = 'prose'"
            class="px-3 py-1.5 rounded-lg font-semibold transition"
            :class="textTab === 'prose' ? 'bg-sky-500/20 text-sky-300' : 'text-gray-400 hover:text-white'"
          >
            ✨ Prosa
          </button>
          <button
            type="button"
            @click="textTab = 'transcript'"
            class="px-3 py-1.5 rounded-lg font-semibold transition"
            :class="textTab === 'transcript' ? 'bg-gray-800 text-white' : 'text-gray-400 hover:text-white'"
          >
            🎙️ Original-Transkript
          </button>
        </div>
        <span class="text-[11px] text-gray-500">Beide Tabs editierbar</span>
      </div>

      <textarea
        v-if="textTab === 'prose'"
        v-model="prose"
        rows="6"
        placeholder="Wie war dein Tag?"
        class="w-full bg-gray-950 border border-gray-800 focus:border-sky-500 rounded-2xl p-3.5 text-sm text-gray-100 leading-relaxed focus:outline-none"
      ></textarea>
      <textarea
        v-else
        v-model="rawTranscript"
        rows="6"
        placeholder="Wörtliches Transkript der Sprachnotiz…"
        class="w-full bg-gray-950 border border-gray-800 focus:border-sky-500 rounded-2xl p-3.5 text-sm text-gray-300 leading-relaxed focus:outline-none"
      ></textarea>
    </div>

    <!-- Mood, Energy, Sleep -->
    <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
      <!-- Mood -->
      <div class="bg-gray-950 border border-gray-800/90 rounded-2xl p-3.5 space-y-2.5">
        <div class="flex items-center justify-between text-xs">
          <span class="font-semibold text-gray-300">★ Stimmung</span>
          <span class="font-mono font-bold text-sky-400 tabular-nums">{{ mood }}/10</span>
        </div>
        <div class="flex items-center gap-2">
          <button
            type="button"
            @click="mood = Math.max(1, mood - 1)"
            class="w-9 h-9 rounded-xl bg-gray-900 border border-gray-800 text-gray-200 font-bold active:scale-95 shrink-0"
          >−</button>
          <input type="range" v-model.number="mood" min="1" max="10" class="flex-1 text-sky-500" />
          <button
            type="button"
            @click="mood = Math.min(10, mood + 1)"
            class="w-9 h-9 rounded-xl bg-gray-900 border border-gray-800 text-gray-200 font-bold active:scale-95 shrink-0"
          >+</button>
        </div>
      </div>

      <!-- Energy -->
      <div class="bg-gray-950 border border-gray-800/90 rounded-2xl p-3.5 space-y-2.5">
        <div class="flex items-center justify-between text-xs">
          <span class="font-semibold text-gray-300">⚡ Energie</span>
          <span class="font-mono font-bold text-emerald-400 tabular-nums">{{ energy }}/10</span>
        </div>
        <div class="flex items-center gap-2">
          <button
            type="button"
            @click="energy = Math.max(1, energy - 1)"
            class="w-9 h-9 rounded-xl bg-gray-900 border border-gray-800 text-gray-200 font-bold active:scale-95 shrink-0"
          >−</button>
          <input type="range" v-model.number="energy" min="1" max="10" class="flex-1 text-emerald-500" />
          <button
            type="button"
            @click="energy = Math.min(10, energy + 1)"
            class="w-9 h-9 rounded-xl bg-gray-900 border border-gray-800 text-gray-200 font-bold active:scale-95 shrink-0"
          >+</button>
        </div>
      </div>

      <!-- Sleep -->
      <div class="bg-gray-950 border border-gray-800/90 rounded-2xl p-3.5 space-y-2.5">
        <div class="flex items-center justify-between text-xs">
          <span class="font-semibold text-gray-300">😴 Schlaf</span>
          <button
            type="button"
            @click="sleepEnabled = !sleepEnabled"
            class="text-[11px] font-mono font-bold px-2 py-0.5 rounded-lg border transition"
            :class="sleepEnabled ? 'bg-indigo-500/15 border-indigo-500/40 text-indigo-300' : 'bg-gray-900 border-gray-800 text-gray-400'"
          >
            {{ sleepEnabled ? `${sleepHours} h ✕` : '+ Erfassen' }}
          </button>
        </div>
        <div v-if="sleepEnabled" class="flex items-center gap-2">
          <button
            type="button"
            @click="sleepHours = Math.max(3, Math.round((sleepHours - 0.5) * 2) / 2)"
            class="w-9 h-9 rounded-xl bg-gray-900 border border-gray-800 text-gray-200 font-bold active:scale-95 shrink-0"
          >−</button>
          <input type="range" v-model.number="sleepHours" min="3" max="12" step="0.5" class="flex-1 text-indigo-500" />
          <button
            type="button"
            @click="sleepHours = Math.min(12, Math.round((sleepHours + 0.5) * 2) / 2)"
            class="w-9 h-9 rounded-xl bg-gray-900 border border-gray-800 text-gray-200 font-bold active:scale-95 shrink-0"
          >+</button>
        </div>
        <p v-else class="text-[11px] text-gray-500 pt-1">Nicht erfasst</p>
      </div>
    </div>

    <!-- Emotions -->
    <div class="space-y-2">
      <div class="flex items-center justify-between">
        <span class="text-[11px] font-bold uppercase tracking-wider text-gray-400">💭 Emotionen (max. 6)</span>
      </div>

      <div v-if="emotions.length" class="flex flex-wrap gap-1.5">
        <span
          v-for="(emo, idx) in emotions"
          :key="emo + idx"
          class="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-sky-500/15 border border-sky-500/30 text-xs font-semibold text-sky-200"
        >
          {{ emo }}
          <button type="button" @click="removeEmotion(idx)" class="text-sky-300/70 hover:text-white ml-0.5">✕</button>
        </span>
      </div>

      <div class="flex items-center gap-2">
        <input
          v-model="newEmotion"
          @keyup.enter="addEmotion()"
          placeholder="Emotion hinzufügen…"
          class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-sky-500 min-h-[42px]"
        />
        <button
          type="button"
          @click="addEmotion()"
          :disabled="!newEmotion.trim() || emotions.length >= 6"
          class="px-3.5 py-2 rounded-xl bg-gray-800 text-white text-xs font-bold min-h-[42px] disabled:opacity-40 shrink-0"
        >
          +
        </button>
      </div>

      <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-0.5">
        <button
          v-for="preset in emotionPresets"
          :key="preset"
          type="button"
          @click="addEmotion(preset)"
          :disabled="emotions.includes(preset) || emotions.length >= 6"
          class="px-2.5 py-1 rounded-full bg-gray-950 border border-gray-800 text-[11px] text-gray-400 hover:text-white shrink-0 disabled:opacity-30 transition"
        >
          + {{ preset }}
        </button>
      </div>
    </div>

    <!-- Highlights & Lowlights -->
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
      <!-- Highlights -->
      <div class="bg-gray-950/80 border border-emerald-500/20 rounded-2xl p-3.5 space-y-2.5">
        <span class="text-[11px] font-bold uppercase tracking-wider text-emerald-300 block">✨ Highlights</span>
        <div class="space-y-1.5">
          <div v-for="(h, idx) in highlights" :key="idx" class="flex items-center gap-1.5">
            <input
              v-model="highlights[idx]"
              class="flex-1 bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-1.5 text-xs text-gray-100 focus:outline-none focus:border-emerald-500 min-h-[38px]"
            />
            <button type="button" @click="highlights.splice(idx, 1)" class="w-8 h-8 rounded-lg bg-gray-900 text-gray-400 hover:text-rose-400 shrink-0">✕</button>
          </div>
        </div>
        <div v-if="highlights.length < 5" class="flex items-center gap-1.5">
          <input
            v-model="newHighlight"
            @keyup.enter="addHighlight"
            placeholder="+ Highlight…"
            class="flex-1 bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-1.5 text-xs text-white focus:outline-none min-h-[40px]"
          />
          <button type="button" @click="addHighlight" :disabled="!newHighlight.trim()" class="px-3 py-1.5 rounded-xl bg-emerald-500/20 text-emerald-300 font-bold text-xs min-h-[40px] disabled:opacity-40">+</button>
        </div>
      </div>

      <!-- Lowlights -->
      <div class="bg-gray-950/80 border border-rose-500/20 rounded-2xl p-3.5 space-y-2.5">
        <span class="text-[11px] font-bold uppercase tracking-wider text-rose-300 block">🌧️ Lowlights</span>
        <div class="space-y-1.5">
          <div v-for="(l, idx) in lowlights" :key="idx" class="flex items-center gap-1.5">
            <input
              v-model="lowlights[idx]"
              class="flex-1 bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-1.5 text-xs text-gray-100 focus:outline-none focus:border-rose-500 min-h-[38px]"
            />
            <button type="button" @click="lowlights.splice(idx, 1)" class="w-8 h-8 rounded-lg bg-gray-900 text-gray-400 hover:text-rose-400 shrink-0">✕</button>
          </div>
        </div>
        <div v-if="lowlights.length < 5" class="flex items-center gap-1.5">
          <input
            v-model="newLowlight"
            @keyup.enter="addLowlight"
            placeholder="+ Lowlight…"
            class="flex-1 bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-1.5 text-xs text-white focus:outline-none min-h-[40px]"
          />
          <button type="button" @click="addLowlight" :disabled="!newLowlight.trim()" class="px-3 py-1.5 rounded-xl bg-rose-500/20 text-rose-300 font-bold text-xs min-h-[40px] disabled:opacity-40">+</button>
        </div>
      </div>
    </div>

    <!-- Goals -->
    <div class="space-y-2.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-[11px] font-bold uppercase tracking-wider text-gray-400">🎯 Ziele für diesen Tag</span>
        <select
          v-if="availableGoals.length"
          @change="(e) => { addGoalLog(e.target.value); e.target.value = '' }"
          class="bg-gray-950 border border-gray-800 rounded-xl px-2.5 py-1.5 text-xs text-gray-200 min-h-[38px]"
        >
          <option value="">+ Ziel hinzufügen</option>
          <option v-for="g in availableGoals" :key="g.goal_id" :value="g.goal_id">
            {{ g.emoji }} {{ g.title }}
          </option>
        </select>
      </div>

      <div v-if="goalLogs.length" class="space-y-2">
        <div
          v-for="(gl, idx) in goalLogs"
          :key="gl.goal_id"
          class="bg-gray-950 border border-gray-800 rounded-2xl p-3 space-y-2"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-bold text-white truncate">
              {{ getGoalMeta(gl.goal_id).emoji }} {{ getGoalMeta(gl.goal_id).title }}
            </span>

            <div class="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                @click="stepGoalValue(gl, getGoalMeta(gl.goal_id).kind === 'count' ? -1 : -0.5)"
                class="w-8 h-8 rounded-lg bg-gray-900 border border-gray-800 text-gray-200 font-bold active:scale-95"
              >−</button>
              <span class="min-w-[44px] text-center font-mono text-xs font-bold text-sky-300 tabular-nums">
                {{ getGoalMeta(gl.goal_id).kind === 'count' ? `${gl.count ?? 1}×` : `${gl.hours ?? 0}h` }}
              </span>
              <button
                type="button"
                @click="stepGoalValue(gl, getGoalMeta(gl.goal_id).kind === 'count' ? 1 : 0.5)"
                class="w-8 h-8 rounded-lg bg-gray-900 border border-gray-800 text-gray-200 font-bold active:scale-95"
              >+</button>
              <button
                type="button"
                @click="goalLogs.splice(idx, 1)"
                class="w-8 h-8 rounded-lg bg-gray-900 text-gray-400 hover:text-rose-400 ml-1"
                title="Entfernen"
              >✕</button>
            </div>
          </div>

          <input
            v-model="gl.note"
            placeholder="Kurze Notiz zum Ziel (optional)…"
            class="w-full bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-1.5 text-xs text-gray-300 focus:outline-none"
          />
        </div>
      </div>
      <p v-else class="text-xs text-gray-500">Keine Ziele für diesen Tag erfasst.</p>
    </div>

    <!-- People / Interactions -->
    <div class="space-y-2.5">
      <span class="text-[11px] font-bold uppercase tracking-wider text-gray-400 block">👥 Menschen & Kontakte</span>

      <div v-if="interactions.length" class="space-y-2">
        <div
          v-for="(inter, idx) in interactions"
          :key="idx"
          class="bg-gray-950 border border-gray-800 rounded-2xl p-3 space-y-2.5"
        >
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <span
                class="w-7 h-7 rounded-full flex items-center justify-center text-[10px] font-black text-gray-950 shrink-0"
                :style="{ backgroundColor: inter.color || '#10b981' }"
              >
                {{ inter.name.slice(0, 2).toUpperCase() }}
              </span>
              <span class="text-xs font-bold text-white truncate">{{ inter.name }}</span>
              <span v-if="!inter.matched_person_id" class="px-1.5 py-0.5 rounded bg-pink-500/20 text-pink-300 text-[10px] font-semibold">Neu</span>
            </div>

            <div class="flex items-center gap-1 shrink-0">
              <button
                v-for="v in [{ val: 1, icon: '😊' }, { val: 0, icon: '😐' }, { val: -1, icon: '😕' }]"
                :key="v.val"
                type="button"
                @click="inter.vibe = v.val"
                class="w-8 h-8 rounded-lg text-sm flex items-center justify-center border transition"
                :class="inter.vibe === v.val ? 'bg-gray-800 border-sky-400' : 'bg-gray-900 border-gray-800 opacity-55'"
              >{{ v.icon }}</button>
              <button
                type="button"
                @click="interactions.splice(idx, 1)"
                class="w-8 h-8 rounded-lg bg-gray-900 text-gray-400 hover:text-rose-400 ml-1"
              >✕</button>
            </div>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <select
              v-model="inter.kind"
              class="bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-1.5 text-xs text-gray-200 min-h-[38px]"
            >
              <option v-for="k in interactionKinds" :key="k" :value="k">{{ k }}</option>
            </select>
            <input
              v-model="inter.summary"
              placeholder="Was habt ihr gemacht / worüber gesprochen?"
              class="sm:col-span-2 bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-1.5 text-xs text-gray-200 focus:outline-none min-h-[38px]"
            />
          </div>
        </div>
      </div>

      <!-- Add existing or new person -->
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <select
          v-if="availablePeople.length"
          v-model="selectedNewPersonId"
          @change="addExistingPerson(selectedNewPersonId)"
          class="bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-xs text-gray-200 min-h-[42px]"
        >
          <option value="">+ Bekannte Person hinzufügen…</option>
          <option v-for="p in availablePeople" :key="p.id" :value="p.id">{{ p.name }} ({{ p.circle }})</option>
        </select>

        <div class="flex items-center gap-1.5">
          <input
            v-model="customPersonName"
            @keyup.enter="addCustomPerson"
            placeholder="+ Neue Person (Name)…"
            class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-xs text-white focus:outline-none min-h-[42px]"
          />
          <select
            v-model="customPersonCircle"
            class="bg-gray-950 border border-gray-800 rounded-xl px-2 py-2 text-xs text-gray-300 min-h-[42px]"
          >
            <option v-for="c in circles" :key="c" :value="c">{{ c }}</option>
          </select>
          <button
            type="button"
            @click="addCustomPerson"
            :disabled="!customPersonName.trim()"
            class="px-3 py-2 rounded-xl bg-pink-500/20 text-pink-300 font-bold text-xs min-h-[42px] disabled:opacity-40 shrink-0"
          >+</button>
        </div>
      </div>
    </div>

    <!-- Audio Clips -->
    <div v-if="entry?.audio_clips?.length" class="space-y-2">
      <span class="text-[11px] font-bold uppercase tracking-wider text-gray-400 block">🎙️ Sprachnotizen</span>
      <div
        v-for="(clip, idx) in entry.audio_clips"
        :key="clip.id"
        class="bg-gray-950 border rounded-2xl p-2.5 space-y-2 transition"
        :class="deleteClipIds.includes(clip.id) ? 'border-rose-500/40 opacity-55' : 'border-gray-800'"
      >
        <div class="flex items-center justify-between gap-2 text-xs">
          <span class="font-mono text-gray-400" :class="deleteClipIds.includes(clip.id) ? 'line-through' : ''">
            Aufnahme #{{ idx + 1 }}
          </span>
          <button
            type="button"
            @click="toggleClipDelete(clip.id)"
            class="px-2.5 py-1 rounded-lg text-[11px] font-semibold"
            :class="deleteClipIds.includes(clip.id) ? 'bg-gray-800 text-gray-200' : 'bg-rose-500/15 text-rose-300'"
          >
            {{ deleteClipIds.includes(clip.id) ? '↩️ Behalten' : '🗑️ Entfernen' }}
          </button>
        </div>
        <audio controls :src="mediaUrl(clip.path)" class="w-full h-9"></audio>
      </div>
    </div>

    <!-- Error Message -->
    <div v-if="errorMsg" class="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
      {{ errorMsg }}
    </div>

    <!-- Sticky Bottom Action Bar -->
    <div
      class="z-30 bg-gray-900/95 backdrop-blur-md border border-white/10 rounded-2xl shadow-2xl p-2.5 flex flex-wrap items-center justify-between gap-2"
      :class="inSheet ? 'sticky bottom-0' : 'sticky bottom-[calc(5.5rem+env(safe-area-inset-bottom,0px))] md:bottom-0'"
    >
      <div class="flex items-center gap-2">
        <button
          type="button"
          @click="emit('cancel')"
          class="px-3.5 py-2.5 rounded-xl bg-gray-800 text-xs font-semibold text-gray-200 min-h-[44px]"
        >
          Abbrechen
        </button>

        <template v-if="!isNew">
          <button
            v-if="!confirmDeleteStep"
            type="button"
            @click="confirmDeleteStep = true"
            class="px-3 py-2.5 rounded-xl bg-rose-500/10 border border-rose-500/25 text-xs font-semibold text-rose-300 min-h-[44px]"
          >
            🗑️ Löschen
          </button>
          <div v-else class="flex items-center gap-1.5">
            <button
              type="button"
              @click="deleteEntry"
              :disabled="isDeleting"
              class="px-3 py-2.5 rounded-xl bg-rose-500 text-white text-xs font-bold min-h-[44px]"
            >
              {{ isDeleting ? '…' : 'Wirklich löschen?' }}
            </button>
            <button
              type="button"
              @click="confirmDeleteStep = false"
              class="px-2.5 py-2.5 rounded-xl bg-gray-800 text-xs text-gray-300 min-h-[44px]"
            >
              Nein
            </button>
          </div>
        </template>
      </div>

      <button
        type="button"
        @click="saveChanges"
        :disabled="isSaving"
        class="flex-1 sm:flex-none px-5 py-2.5 rounded-xl bg-gradient-to-r from-sky-500 to-emerald-500 text-white text-xs font-bold shadow-lg min-h-[44px] disabled:opacity-50"
      >
        {{ isSaving ? 'Speichere…' : '💾 Speichern' }}
      </button>
    </div>
  </div>
</template>
