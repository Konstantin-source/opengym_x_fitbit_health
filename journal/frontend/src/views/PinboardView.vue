<script setup>
import { ref, computed, onMounted } from 'vue'
import confetti from 'canvas-confetti'
import AudioRecorder from '../components/AudioRecorder.vue'
import PinboardCanvas from '../components/PinboardCanvas.vue'

const wins = ref([])
const allGoals = ref([])
const stats = ref({ total: 0, this_year: 0, this_month: 0, favorites: 0 })
const viewMode = ref('wall') // 'wall' | 'timeline' | 'hall'
const showFullscreenBoard = ref(false)
const filterCategory = ref('')
const searchQuery = ref('')

// Voice / Text Win Assistant
const assistantText = ref('')
const isAnalyzing = ref(false)
const isApplying = ref(false)
const assistantError = ref('')
const assistantWarning = ref('')
const assistantSuccess = ref('')
const proposedResult = ref(null) // { transcript, summary, actions: [{ ...act, selected, photoFiles: [] }] }

// Selected Win Detail, Edit & Lightbox
const selectedWin = ref(null)
const isEditingWin = ref(false)
const editForm = ref({})
const activePhotoIdx = ref(0)
const isUploadingPhoto = ref(false)
let photoTouchStartX = 0

function onLightboxTouchStart(e) {
  photoTouchStartX = e.changedTouches[0].clientX
}

function onLightboxTouchEnd(e) {
  if (!selectedWin.value?.photos?.length || selectedWin.value.photos.length <= 1) return
  const dx = e.changedTouches[0].clientX - photoTouchStartX
  if (Math.abs(dx) > 45) {
    const len = selectedWin.value.photos.length
    activePhotoIdx.value = dx < 0 ? (activePhotoIdx.value + 1) % len : (activePhotoIdx.value - 1 + len) % len
  }
}

// Manual Win Modal
const showCreateModal = ref(false)
const createForm = ref({
  win_date: new Date().toISOString().slice(0, 10),
  title: '',
  description: '',
  category: 'Persönlich',
  size: 'medium',
  emoji: '🏆',
  color: 'amber',
  quote: '',
  goal_id: '',
})
const createPhotos = ref([])

const categories = ['Sport', 'Karriere', 'Uni', 'Sozial', 'Persönlich', 'Projekt', 'Gesundheit']
const colorClasses = {
  amber: 'bg-amber-950/85 border-amber-500/40 text-amber-50',
  emerald: 'bg-emerald-950/85 border-emerald-500/40 text-emerald-50',
  sky: 'bg-sky-950/85 border-sky-500/40 text-sky-50',
  rose: 'bg-rose-950/85 border-rose-500/40 text-rose-50',
  violet: 'bg-violet-950/85 border-violet-500/40 text-violet-50',
  slate: 'bg-gray-900/95 border-gray-700 text-gray-100',
}

const selectedProposedCount = computed(() =>
  (proposedResult.value?.actions || []).filter((a) => a.selected).length
)

async function loadMetadata() {
  const res = await fetch('/api/goals')
  if (res.ok) allGoals.value = await res.json()
}

async function loadWins() {
  const params = new URLSearchParams()
  if (filterCategory.value) params.set('category', filterCategory.value)
  if (searchQuery.value.trim()) params.set('q', searchQuery.value.trim())
  if (viewMode.value === 'hall') params.set('favorite_only', 'true')
  const res = await fetch(`/api/wins?${params.toString()}`)
  if (res.ok) {
    const data = await res.json()
    wins.value = data.wins || []
    stats.value = data.stats || { total: 0, this_year: 0, this_month: 0, favorites: 0 }
    if (selectedWin.value) {
      selectedWin.value = wins.value.find((w) => w.id === selectedWin.value.id) || null
    }
  }
}

async function runAssistant({ blob = null, duration = 0, text = '' }) {
  assistantError.value = ''
  assistantWarning.value = ''
  assistantSuccess.value = ''
  isAnalyzing.value = true
  try {
    const fd = new FormData()
    if (blob) {
      fd.append('audio_file', blob, 'wins_cmd.webm')
      fd.append('audio_seconds', String(duration || 0))
    }
    if (text) {
      fd.append('text', text)
    }
    const res = await fetch('/api/wins/assistant', { method: 'POST', body: fd })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || `Fehler (${res.status})`)
    }
    const data = await res.json()
    assistantWarning.value = data.warning || ''
    proposedResult.value = {
      transcript: data.transcript || '',
      summary: data.summary || '',
      actions: (data.actions || []).map((a) => ({
        ...a,
        win_date: a.win_date || new Date().toISOString().slice(0, 10),
        goal_id: a.goal_id || '',
        selected: true,
        photoFiles: [],
      })),
    }
    assistantText.value = ''
  } catch (err) {
    assistantError.value = err.message || 'Konnte Eingabe nicht analysieren.'
  } finally {
    isAnalyzing.value = false
  }
}

async function submitAssistantText() {
  if (!assistantText.value.trim()) return
  await runAssistant({ text: assistantText.value.trim() })
}

async function applyProposedActions() {
  if (!proposedResult.value) return
  const selectedItems = proposedResult.value.actions.filter((a) => a.selected)
  if (!selectedItems.length) return

  const payloadActions = selectedItems.map((a) => ({
    action: a.action,
    win_id: a.win_id ?? null,
    win_date: a.win_date || new Date().toISOString().slice(0, 10),
    title: (a.title || '').trim(),
    description: (a.description || '').trim(),
    category: a.category || 'Persönlich',
    size: a.size || 'medium',
    emoji: a.emoji || '🏆',
    color: a.color || 'amber',
    quote: (a.quote || '').trim(),
    goal_id: a.goal_id || null,
    person_ids: a.person_ids || [],
    is_favorite: a.is_favorite,
    reason: a.reason || '',
  }))

  // Track photos attached to each `create` action in order
  const createPhotoQueues = selectedItems
    .filter((a) => a.action === 'create' && (a.title || '').trim())
    .map((a) => a.photoFiles || [])

  isApplying.value = true
  assistantError.value = ''
  try {
    const res = await fetch('/api/wins/apply-actions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ actions: payloadActions }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Änderungen konnten nicht gespeichert werden.')
    }
    const result = await res.json()

    // Upload photos attached to newly created wins
    for (let i = 0; i < (result.created_win_ids || []).length; i++) {
      const winId = result.created_win_ids[i]
      const files = createPhotoQueues[i] || []
      if (winId && files.length) {
        await uploadPhotosToWin(winId, files)
      }
    }

    if ((result.created_win_ids || []).length > 0) {
      confetti({ particleCount: 70, spread: 65, origin: { y: 0.7 } })
    }

    const parts = []
    if (result.created_win_ids?.length) parts.push(`${result.created_win_ids.length} angepinnt`)
    if (result.updated_win_ids?.length) parts.push(`${result.updated_win_ids.length} bearbeitet`)
    if (result.deleted_win_ids?.length) parts.push(`${result.deleted_win_ids.length} gelöscht`)
    assistantSuccess.value = `✓ Pinnwand aktualisiert (${parts.join(', ') || 'erledigt'}).`
    proposedResult.value = null
    await loadWins()
  } catch (err) {
    assistantError.value = err.message
  } finally {
    isApplying.value = false
  }
}

function actionBadge(action) {
  const map = {
    create: { label: '📌 Neu anpinnen', cls: 'bg-amber-400/20 text-amber-300 border-amber-400/40' },
    update: { label: '✏️ Ändern', cls: 'bg-sky-500/15 text-sky-300 border-sky-500/30' },
    delete: { label: '🗑️ Löschen', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' },
  }
  return map[action] || map.create
}

function cardRotation(id) {
  const angles = [-1.4, 1.2, -0.9, 1.5, -0.6, 1.0]
  return `rotate(${angles[(id || 0) % angles.length]}deg)`
}

const groupedByMonth = computed(() => {
  const groups = {}
  for (const w of wins.value) {
    const m = w.win_date.slice(0, 7)
    if (!groups[m]) groups[m] = []
    groups[m].push(w)
  }
  return groups
})

function openWin(w) {
  selectedWin.value = w
  isEditingWin.value = false
  activePhotoIdx.value = 0
}

function startEditSelectedWin() {
  if (!selectedWin.value) return
  editForm.value = {
    win_date: selectedWin.value.win_date,
    title: selectedWin.value.title,
    description: selectedWin.value.description || '',
    category: selectedWin.value.category || 'Persönlich',
    size: selectedWin.value.size || 'medium',
    emoji: selectedWin.value.emoji || '🏆',
    color: selectedWin.value.color || 'amber',
    quote: selectedWin.value.quote || '',
    goal_id: selectedWin.value.goal_id || '',
    is_favorite: Boolean(selectedWin.value.is_favorite),
  }
  isEditingWin.value = true
}

async function saveWinEdit() {
  if (!selectedWin.value || !editForm.value.title?.trim()) return
  const res = await fetch(`/api/wins/${selectedWin.value.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...editForm.value,
      title: editForm.value.title.trim(),
      goal_id: editForm.value.goal_id || null,
    }),
  })
  if (res.ok) {
    selectedWin.value = await res.json()
    isEditingWin.value = false
    await loadWins()
  }
}

async function toggleFavorite(w, event) {
  if (event) event.stopPropagation()
  await fetch(`/api/wins/${w.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ is_favorite: !w.is_favorite }),
  })
  await loadWins()
}

async function handleUpdatePosition({ id, board_x, board_y }) {
  const target = wins.value.find((w) => w.id === id)
  if (target) {
    target.board_x = board_x
    target.board_y = board_y
  }
  await fetch(`/api/wins/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ board_x, board_y }),
  })
}

async function handleBatchPositions(positions) {
  if (!positions?.length) return
  const byId = new Map(positions.map((p) => [p.id, p]))
  for (const w of wins.value) {
    const p = byId.get(w.id)
    if (p) {
      w.board_x = p.board_x
      w.board_y = p.board_y
    }
  }
  await fetch('/api/wins/positions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ positions }),
  })
}

async function uploadPhotosToWin(winId, files) {
  if (!files?.length) return
  isUploadingPhoto.value = true
  try {
    for (const file of files) {
      const fd = new FormData()
      fd.append('file', file)
      await fetch(`/api/wins/${winId}/photos`, { method: 'POST', body: fd })
    }
    await loadWins()
  } finally {
    isUploadingPhoto.value = false
  }
}

async function setCoverPhoto(photoId) {
  if (!selectedWin.value) return
  await fetch(`/api/wins/${selectedWin.value.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cover_photo_id: photoId }),
  })
  await loadWins()
}

async function deletePhoto(photoId) {
  if (!selectedWin.value) return
  await fetch(`/api/wins/${selectedWin.value.id}/photos/${photoId}`, { method: 'DELETE' })
  activePhotoIdx.value = 0
  await loadWins()
}

async function deleteSelectedWin() {
  if (!selectedWin.value) return
  if (!confirm('Diesen Win wirklich von der Pinnwand nehmen?')) return
  await fetch(`/api/wins/${selectedWin.value.id}`, { method: 'DELETE' })
  selectedWin.value = null
  isEditingWin.value = false
  await loadWins()
}

async function createManualWin() {
  if (!createForm.value.title.trim()) return
  const res = await fetch('/api/wins', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...createForm.value,
      goal_id: createForm.value.goal_id || null,
    }),
  })
  if (res.ok) {
    const created = await res.json()
    if (createPhotos.value.length) {
      await uploadPhotosToWin(created.id, createPhotos.value)
    }
    confetti({ particleCount: 65, spread: 60, origin: { y: 0.7 } })
    showCreateModal.value = false
    createForm.value = {
      win_date: new Date().toISOString().slice(0, 10),
      title: '',
      description: '',
      category: 'Persönlich',
      size: 'medium',
      emoji: '🏆',
      color: 'amber',
      quote: '',
      goal_id: '',
    }
    createPhotos.value = []
    await loadWins()
  }
}

onMounted(() => {
  loadMetadata()
  loadWins()
})
</script>

<template>
  <div class="space-y-5">
    <!-- Header -->
    <div class="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3">
      <div>
        <h1 class="text-2xl font-black text-white tracking-tight">Pinnwand</h1>
        <p class="text-xs text-gray-400">
          <b class="text-amber-300">{{ stats.this_year }} Wins</b> dieses Jahr • {{ stats.this_month }} diesen Monat
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          @click="showFullscreenBoard = true"
          class="px-4 py-2.5 rounded-2xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-400/45 text-amber-200 text-xs font-extrabold shadow-lg min-h-[44px] flex items-center gap-1.5 transition"
        >
          <span>📌</span>
          <span>Board öffnen</span>
        </button>
        <button @click="showCreateModal = true" class="px-4 py-2.5 rounded-2xl bg-amber-400 text-gray-950 text-xs font-black shadow-lg min-h-[44px]">
          + Manuell anpinnen
        </button>
      </div>
    </div>

    <!-- Voice & Text Win Assistant -->
    <div class="bg-gray-900/80 border border-amber-500/30 rounded-3xl p-4 sm:p-5 space-y-3.5">
      <div class="flex items-center justify-between gap-2">
        <div>
          <h2 class="text-sm font-black text-white">🎙️ Wins einsprechen & verwalten</h2>
          <p class="text-[11px] text-gray-400">
            Z. B. „Ich hab heute meine erste 10 km Runde geschafft!“ oder „Pack meinen letzten Win in die Hall of Fame“.
          </p>
        </div>
        <span v-if="isAnalyzing" class="text-xs text-amber-300 font-semibold animate-pulse shrink-0">Analysiere…</span>
      </div>

      <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5">
        <AudioRecorder compact allow-upload :disabled="isAnalyzing" @audio-ready="(a) => runAssistant(a)" />
        <div class="flex-1 flex items-center gap-2">
          <input
            v-model="assistantText"
            @keyup.enter="submitAssistantText"
            :disabled="isAnalyzing"
            placeholder="Win anpinnen, bearbeiten, favorisieren oder löschen…"
            class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-amber-400 min-h-[44px]"
          />
          <button
            type="button"
            @click="submitAssistantText"
            :disabled="isAnalyzing || !assistantText.trim()"
            class="px-4 py-2.5 rounded-xl bg-amber-400 text-gray-950 text-xs font-black min-h-[44px] disabled:opacity-40 shrink-0"
          >
            ✨ Verstehen
          </button>
        </div>
      </div>

      <div v-if="assistantError" class="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
        {{ assistantError }}
      </div>
      <div v-if="assistantWarning" class="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-200">
        ℹ️ {{ assistantWarning }}
      </div>
      <div v-if="assistantSuccess" class="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-300">
        {{ assistantSuccess }}
      </div>

      <!-- Proposed Win Actions Preview -->
      <div v-if="proposedResult" class="space-y-3 pt-2 border-t border-gray-800">
        <div class="space-y-1">
          <p v-if="proposedResult.transcript" class="text-[11px] text-gray-400 italic">
            „{{ proposedResult.transcript }}“
          </p>
          <p class="text-xs font-semibold text-amber-200">{{ proposedResult.summary }}</p>
        </div>

        <div v-if="!proposedResult.actions.length" class="text-xs text-gray-400">
          Keine konkreten Win-Aktionen erkannt. Versuche es gerne noch einmal.
        </div>

        <div v-else class="space-y-2.5">
          <div
            v-for="(act, idx) in proposedResult.actions"
            :key="idx"
            class="p-3.5 rounded-2xl border space-y-2.5 transition"
            :class="act.selected ? 'bg-gray-950 border-amber-500/40' : 'bg-gray-950/40 border-gray-800 opacity-50'"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-2 flex-wrap">
                <input type="checkbox" v-model="act.selected" class="accent-amber-400 w-4 h-4" />
                <span class="px-2 py-0.5 rounded-full text-[10px] font-bold border" :class="actionBadge(act.action).cls">
                  {{ actionBadge(act.action).label }}
                </span>
                <span class="text-xs font-bold text-white">{{ act.emoji }} {{ act.title }}</span>
              </div>
              <span v-if="act.reason" class="text-[11px] text-gray-400">{{ act.reason }}</span>
            </div>

            <!-- Inline edits for create / update -->
            <div v-if="act.selected && (act.action === 'create' || act.action === 'update')" class="space-y-2 text-xs">
              <div class="grid grid-cols-4 sm:grid-cols-6 gap-2">
                <input v-model="act.emoji" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-center" />
                <input v-model="act.title" placeholder="Titel" class="col-span-3 sm:col-span-3 bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-1.5 text-white" />
                <input type="date" v-model="act.win_date" class="col-span-2 sm:col-span-2 bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-gray-200" />
              </div>

              <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <select v-model="act.category" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-white">
                  <option v-for="c in categories" :key="c">{{ c }}</option>
                </select>
                <select v-model="act.color" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-white">
                  <option value="amber">Gelb/Gold</option>
                  <option value="emerald">Smaragd</option>
                  <option value="sky">Himmelblau</option>
                  <option value="rose">Rosé</option>
                  <option value="violet">Violett</option>
                  <option value="slate">Schiefer</option>
                </select>
                <select v-model="act.size" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-white">
                  <option value="small">Klein</option>
                  <option value="medium">Mittel</option>
                  <option value="big">Groß</option>
                </select>
                <label class="flex items-center justify-center gap-1.5 bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-amber-300 cursor-pointer">
                  <input type="checkbox" v-model="act.is_favorite" class="accent-amber-400" />
                  <span>⭐ Favorit</span>
                </label>
              </div>

              <input v-model="act.quote" placeholder="Zitat / Gefühl (optional)" class="w-full bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-1.5 text-white" />
              <textarea v-model="act.description" rows="2" placeholder="Beschreibung (optional)" class="w-full bg-gray-900 border border-gray-800 rounded-lg p-2 text-gray-200"></textarea>

              <div class="flex flex-wrap items-center justify-between gap-2">
                <select v-if="allGoals.length" v-model="act.goal_id" class="bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-1.5 text-gray-200">
                  <option value="">Kein Ziel verknüpft</option>
                  <option v-for="g in allGoals" :key="g.goal_id" :value="g.goal_id">{{ g.emoji }} {{ g.title }}</option>
                </select>

                <label v-if="act.action === 'create'" class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gray-900 border border-dashed border-gray-700 text-amber-200 cursor-pointer">
                  📷 {{ act.photoFiles?.length ? `${act.photoFiles.length} Foto(s)` : 'Foto anhängen' }}
                  <input type="file" accept="image/*" multiple @change="(e) => act.photoFiles = Array.from(e.target.files || [])" class="hidden" />
                </label>
              </div>
            </div>
          </div>
        </div>

        <div class="flex items-center justify-end gap-2 pt-1">
          <button type="button" @click="proposedResult = null" class="px-3.5 py-2 rounded-xl bg-gray-800 text-xs text-gray-300">
            Verwerfen
          </button>
          <button
            type="button"
            @click="applyProposedActions"
            :disabled="isApplying || !selectedProposedCount"
            class="px-5 py-2.5 rounded-xl bg-amber-400 text-gray-950 text-xs font-black disabled:opacity-40"
          >
            {{ isApplying ? 'Speichere…' : `📌 ${selectedProposedCount} Aktion(en) übernehmen` }}
          </button>
        </div>
      </div>
    </div>

    <!-- Views & Filter Bar -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 bg-gray-900/75 border border-gray-800 rounded-2xl p-2.5 text-xs">
      <div class="flex flex-wrap items-center gap-2 w-full sm:w-auto">
        <div class="grid grid-cols-3 sm:inline-flex rounded-xl bg-gray-950 p-1 border border-gray-800 flex-1 sm:flex-none gap-0.5">
          <button @click="viewMode = 'wall'; loadWins()" class="px-2.5 py-2 rounded-lg font-semibold transition" :class="viewMode === 'wall' ? 'bg-amber-400/20 text-amber-300' : 'text-gray-400'">🧱 Raster</button>
          <button @click="viewMode = 'timeline'; loadWins()" class="px-2.5 py-2 rounded-lg font-semibold transition" :class="viewMode === 'timeline' ? 'bg-amber-400/20 text-amber-300' : 'text-gray-400'">⏳ Zeitstrahl</button>
          <button @click="viewMode = 'hall'; loadWins()" class="px-2.5 py-2 rounded-lg font-semibold transition" :class="viewMode === 'hall' ? 'bg-amber-400/20 text-amber-300' : 'text-gray-400'">🏆 Favoriten</button>
        </div>
        <button
          type="button"
          @click="showFullscreenBoard = true"
          class="px-3 py-2 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-400/40 text-amber-200 font-bold transition min-h-[38px] flex items-center gap-1.5"
        >
          <span>📌</span>
          <span>Board öffnen</span>
        </button>
      </div>

      <div class="grid grid-cols-2 sm:flex items-center gap-2 w-full sm:w-auto">
        <select v-model="filterCategory" @change="loadWins" class="bg-gray-950 border border-gray-800 rounded-xl px-2.5 py-2 text-gray-200 min-h-[40px]">
          <option value="">Alle Kategorien</option>
          <option v-for="c in categories" :key="c">{{ c }}</option>
        </select>
        <input
          v-model="searchQuery"
          @input="loadWins"
          placeholder="Suchen…"
          class="bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-gray-200 sm:w-44 min-h-[40px]"
        />
      </div>
    </div>

    <!-- FULLSCREEN INTERACTIVE BOARD MODAL -->
    <Teleport to="body">
      <PinboardCanvas
        v-if="showFullscreenBoard"
        fullscreen
        :disable-esc="Boolean(selectedWin)"
        :wins="wins"
        :all-goals="allGoals"
        :color-classes="colorClasses"
        @close="showFullscreenBoard = false"
        @select-win="openWin"
        @toggle-favorite="toggleFavorite"
        @update-position="handleUpdatePosition"
        @batch-positions="handleBatchPositions"
      />
    </Teleport>

    <!-- WALL / FAVORITES VIEW (Scrollable Corkboard Masonry) -->
    <div v-if="viewMode === 'wall' || viewMode === 'hall'" class="corkboard-bg overflow-hidden rounded-3xl p-3 sm:p-6 border border-amber-900/40 shadow-inner min-h-[360px]">
      <div v-if="!wins.length" class="text-center py-16 space-y-2">
        <div class="text-3xl">🏆</div>
        <p class="text-sm font-bold text-amber-100">Noch keine Wins in dieser Ansicht</p>
        <p class="text-xs text-amber-100/70 max-w-sm mx-auto">
          Sprich oben einfach deinen ersten Erfolg ein oder pinne ihn manuell an deine Pinnwand!
        </p>
      </div>

      <div class="columns-1 min-[420px]:columns-2 md:columns-3 lg:columns-4 gap-3 sm:gap-4 space-y-3 sm:space-y-4">
        <div
          v-for="w in wins"
          :key="w.id"
          @click="openWin(w)"
          :style="{ transform: cardRotation(w.id) }"
          class="break-inside-avoid cursor-pointer transition hover:scale-[1.03] hover:z-10 relative pt-3"
        >
          <!-- Red Pin -->
          <div class="w-3.5 h-3.5 rounded-full bg-rose-500 shadow-md border border-rose-300/60 mx-auto -mb-2 relative z-10"></div>

          <!-- Polaroid Card (when photo attached) -->
          <div v-if="w.cover_thumb_url" class="bg-stone-100 text-gray-900 rounded-lg p-2.5 pb-4 shadow-xl space-y-2">
            <img :src="w.cover_thumb_url" :alt="w.title" class="w-full aspect-square object-cover rounded" />
            <div class="flex items-start justify-between gap-1">
              <span class="font-bold text-xs leading-snug">{{ w.emoji }} {{ w.title }}</span>
              <button @click="toggleFavorite(w, $event)" class="text-sm shrink-0">
                {{ w.is_favorite ? '⭐' : '☆' }}
              </button>
            </div>
            <p v-if="w.quote" class="font-handwriting text-base text-gray-700 leading-tight">{{ w.quote }}</p>
            <div class="flex items-center justify-between text-[10px] text-gray-500 font-mono">
              <span>{{ w.win_date }}</span>
              <span v-if="w.photos.length > 1">📷 {{ w.photos.length }}</span>
            </div>
          </div>

          <!-- Sticky-Note Card (no photo) -->
          <div
            v-else
            class="rounded-xl p-4 border shadow-xl space-y-2.5"
            :class="[colorClasses[w.color] || colorClasses.amber, w.size === 'big' ? 'py-5' : '']"
          >
            <div class="flex items-start justify-between gap-2">
              <span class="text-xl">{{ w.emoji }}</span>
              <button @click="toggleFavorite(w, $event)" class="text-sm opacity-80 hover:opacity-100">
                {{ w.is_favorite ? '⭐' : '☆' }}
              </button>
            </div>
            <h3 class="font-bold text-sm leading-snug">{{ w.title }}</h3>
            <p v-if="w.quote" class="font-handwriting text-lg opacity-90 leading-tight">{{ w.quote }}</p>
            <p v-else-if="w.description" class="text-xs opacity-80 line-clamp-3">{{ w.description }}</p>

            <div class="flex flex-wrap items-center justify-between gap-1 pt-1 text-[10px] opacity-75 font-mono">
              <span>{{ w.win_date }}</span>
              <span>{{ w.category }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- TIMELINE VIEW -->
    <div v-else class="space-y-6">
      <div v-if="!wins.length" class="text-center py-12 text-xs text-gray-400">
        Noch keine Wins vorhanden.
      </div>
      <div v-for="(items, monthKey) in groupedByMonth" :key="monthKey" class="space-y-3">
        <h2 class="text-xs font-mono font-bold uppercase tracking-wider text-amber-300 px-1">{{ monthKey }}</h2>
        <div class="space-y-2.5 border-l-2 border-amber-500/30 pl-4">
          <div
            v-for="w in items"
            :key="w.id"
            @click="openWin(w)"
            class="bg-gray-900 border border-gray-800 hover:border-amber-500/40 rounded-2xl p-4 flex items-center gap-4 cursor-pointer"
          >
            <img v-if="w.cover_thumb_url" :src="w.cover_thumb_url" class="w-14 h-14 rounded-xl object-cover shrink-0" />
            <span v-else class="text-2xl w-14 h-14 rounded-xl bg-gray-950 flex items-center justify-center shrink-0">{{ w.emoji }}</span>
            <div class="min-w-0 flex-1">
              <div class="flex items-center justify-between gap-2">
                <h3 class="font-bold text-sm text-white truncate">{{ w.title }}</h3>
                <span class="text-[11px] font-mono text-gray-400 shrink-0">{{ w.win_date }}</span>
              </div>
              <p class="text-xs text-gray-400 truncate">{{ w.quote || w.description }}</p>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Win Detail, Edit & Photo Gallery Modal -->
    <Teleport to="body">
      <div v-if="selectedWin" class="fixed inset-0 bg-black/85 backdrop-blur-sm z-[70] flex items-end sm:items-center justify-center p-0 sm:p-4 sheet-fade" @click.self="selectedWin = null">
      <div class="bg-gray-900 border border-white/10 w-full sm:max-w-lg rounded-t-3xl sm:rounded-3xl p-5 sm:p-6 pb-sheet-safe max-h-[90vh] overflow-y-auto overscroll-contain space-y-4 sheet-up">
        <div class="sheet-handle sm:hidden"></div>
        <div class="flex items-start justify-between gap-3">
          <div class="min-w-0">
            <span class="text-xs font-mono text-amber-300">{{ selectedWin.win_date }} • {{ selectedWin.category }}</span>
            <h2 class="text-xl font-extrabold text-white mt-0.5">{{ selectedWin.emoji }} {{ selectedWin.title }}</h2>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <button @click="isEditingWin ? (isEditingWin = false) : startEditSelectedWin()" title="Bearbeiten" class="w-10 h-10 rounded-xl bg-gray-800 text-sm">
              ✏️
            </button>
            <button @click="toggleFavorite(selectedWin)" class="w-10 h-10 rounded-xl bg-gray-800 text-lg">
              {{ selectedWin.is_favorite ? '⭐' : '☆' }}
            </button>
            <button @click="selectedWin = null" class="w-10 h-10 rounded-xl bg-gray-800 text-gray-300">✕</button>
          </div>
        </div>

        <!-- Inline Edit Mode -->
        <div v-if="isEditingWin" class="space-y-3 bg-gray-950 p-4 rounded-2xl border border-gray-800 text-xs">
          <div class="grid grid-cols-4 gap-2">
            <input v-model="editForm.emoji" class="bg-gray-900 border border-gray-800 rounded-xl px-2 py-2 text-center text-base" />
            <input v-model="editForm.title" placeholder="Titel" class="col-span-3 bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-sm text-white" />
          </div>
          <div class="grid grid-cols-2 gap-2">
            <input type="date" v-model="editForm.win_date" class="bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-white" />
            <select v-model="editForm.category" class="bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-white">
              <option v-for="c in categories" :key="c">{{ c }}</option>
            </select>
          </div>
          <input v-model="editForm.quote" placeholder="Zitat / Gefühl" class="w-full bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-white" />
          <textarea v-model="editForm.description" rows="2" placeholder="Beschreibung" class="w-full bg-gray-900 border border-gray-800 rounded-xl p-2.5 text-white"></textarea>
          <div class="grid grid-cols-2 gap-2">
            <select v-model="editForm.color" class="bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-white">
              <option value="amber">Gelb/Gold</option>
              <option value="emerald">Smaragd</option>
              <option value="sky">Himmelblau</option>
              <option value="rose">Rosé</option>
              <option value="violet">Violett</option>
              <option value="slate">Schiefer</option>
            </select>
            <select v-model="editForm.size" class="bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-white">
              <option value="small">Klein</option>
              <option value="medium">Mittel</option>
              <option value="big">Groß</option>
            </select>
          </div>
          <select v-if="allGoals.length" v-model="editForm.goal_id" class="w-full bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-white">
            <option value="">Kein Ziel verknüpft</option>
            <option v-for="g in allGoals" :key="g.goal_id" :value="g.goal_id">{{ g.emoji }} {{ g.title }}</option>
          </select>
          <div class="flex justify-end gap-2 pt-1">
            <button @click="isEditingWin = false" class="px-3.5 py-2 rounded-xl bg-gray-800 text-gray-300">Abbrechen</button>
            <button @click="saveWinEdit" class="px-4 py-2 rounded-xl bg-amber-400 text-gray-950 font-black">Speichern</button>
          </div>
        </div>

        <!-- Photo Lightbox (swipeable on touch) -->
        <div v-if="selectedWin.photos?.length" class="space-y-2">
          <div
            class="relative rounded-2xl overflow-hidden bg-gray-950 border border-gray-800"
            @touchstart="onLightboxTouchStart"
            @touchend="onLightboxTouchEnd"
          >
            <img :src="selectedWin.photos[activePhotoIdx]?.url" class="w-full max-h-80 object-contain mx-auto" />
            <div v-if="selectedWin.photos.length > 1" class="absolute inset-x-2 top-1/2 -translate-y-1/2 flex justify-between">
              <button @click="activePhotoIdx = (activePhotoIdx - 1 + selectedWin.photos.length) % selectedWin.photos.length" class="w-10 h-10 rounded-full bg-black/60 text-white text-lg">‹</button>
              <button @click="activePhotoIdx = (activePhotoIdx + 1) % selectedWin.photos.length" class="w-10 h-10 rounded-full bg-black/60 text-white text-lg">›</button>
            </div>
          </div>

          <!-- Thumbnails & Cover/Delete Actions -->
          <div class="flex items-center gap-2 overflow-x-auto pb-1">
            <button
              v-for="(ph, idx) in selectedWin.photos"
              :key="ph.id"
              @click="activePhotoIdx = idx"
              class="w-12 h-12 rounded-lg overflow-hidden border-2 shrink-0"
              :class="idx === activePhotoIdx ? 'border-amber-400' : 'border-transparent opacity-60'"
            >
              <img :src="ph.thumb_url" class="w-full h-full object-cover" />
            </button>
          </div>

          <div class="flex items-center justify-between text-xs">
            <button @click="setCoverPhoto(selectedWin.photos[activePhotoIdx].id)" class="text-sky-400 hover:underline">
              Als Titelbild setzen
            </button>
            <button @click="deletePhoto(selectedWin.photos[activePhotoIdx].id)" class="text-rose-400 hover:underline">
              Foto löschen
            </button>
          </div>
        </div>

        <template v-if="!isEditingWin">
          <p v-if="selectedWin.quote" class="font-handwriting text-2xl text-amber-200 bg-gray-950 p-3.5 rounded-2xl border border-gray-800">
            {{ selectedWin.quote }}
          </p>
          <p v-if="selectedWin.description" class="text-sm text-gray-300 leading-relaxed">
            {{ selectedWin.description }}
          </p>

          <div class="flex flex-wrap gap-2 text-xs">
            <span v-if="selectedWin.goal_title" class="px-2.5 py-1 rounded-full bg-gray-950 border border-gray-800 text-gray-300">
              {{ selectedWin.goal_emoji }} {{ selectedWin.goal_title }}
            </span>
            <span v-for="p in selectedWin.people" :key="p.id" class="px-2.5 py-1 rounded-full bg-gray-950 border border-gray-800 text-gray-300">
              👤 {{ p.name }}
            </span>
          </div>
        </template>

        <div class="flex items-center justify-between pt-3 border-t border-gray-800">
          <label class="px-4 py-2.5 rounded-2xl bg-gray-800 hover:bg-gray-700 text-xs font-bold text-white cursor-pointer">
            {{ isUploadingPhoto ? 'Lade hoch…' : '📷 Fotos hinzufügen' }}
            <input type="file" accept="image/*" multiple @change="(e) => uploadPhotosToWin(selectedWin.id, Array.from(e.target.files || []))" class="hidden" />
          </label>
          <button @click="deleteSelectedWin" class="text-xs text-rose-400 hover:underline">Win löschen</button>
        </div>
      </div>
      </div>
    </Teleport>

    <!-- Manual Win Create Modal -->
    <Teleport to="body">
      <div v-if="showCreateModal" class="fixed inset-0 bg-black/80 backdrop-blur-sm z-50 flex items-end sm:items-center justify-center p-0 sm:p-4 sheet-fade" @click.self="showCreateModal = false">
      <div class="bg-gray-900 border border-white/10 w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-5 sm:p-6 pb-sheet-safe space-y-4 max-h-[90vh] overflow-y-auto overscroll-contain sheet-up">
        <div class="sheet-handle sm:hidden"></div>
        <h2 class="text-lg font-extrabold text-white">Win anpinnen</h2>

        <div class="grid grid-cols-4 gap-2">
          <input v-model="createForm.emoji" class="bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-center text-lg" />
          <input v-model="createForm.title" placeholder="Was hast du geschafft?" class="col-span-3 bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-sm text-white" />
        </div>

        <div class="grid grid-cols-2 gap-2 text-xs">
          <input type="date" v-model="createForm.win_date" class="bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white" />
          <select v-model="createForm.category" class="bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white">
            <option v-for="c in categories" :key="c">{{ c }}</option>
          </select>
        </div>

        <input v-model="createForm.quote" placeholder="Kurzes Zitat oder Gefühl (optional)" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-xs text-white" />
        <textarea v-model="createForm.description" rows="2" placeholder="Details (optional)" class="w-full bg-gray-950 border border-gray-800 rounded-xl p-3 text-xs text-white"></textarea>

        <div class="grid grid-cols-2 gap-2 text-xs">
          <select v-model="createForm.color" class="bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white">
            <option value="amber">Gelb/Gold</option>
            <option value="emerald">Smaragd</option>
            <option value="sky">Himmelblau</option>
            <option value="rose">Rosé</option>
            <option value="violet">Violett</option>
            <option value="slate">Schiefer</option>
          </select>
          <select v-model="createForm.size" class="bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white">
            <option value="small">Klein</option>
            <option value="medium">Mittel</option>
            <option value="big">Groß</option>
          </select>
        </div>

        <select v-if="allGoals.length" v-model="createForm.goal_id" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-xs text-white">
          <option value="">Kein Ziel verknüpft (optional)</option>
          <option v-for="g in allGoals" :key="g.goal_id" :value="g.goal_id">{{ g.emoji }} {{ g.title }}</option>
        </select>

        <label class="block p-3 rounded-xl bg-gray-950 border border-dashed border-gray-700 text-xs text-gray-300 text-center cursor-pointer">
          📷 {{ createPhotos.length ? `${createPhotos.length} Foto(s) ausgewählt` : 'Fotos auswählen (optional)' }}
          <input type="file" accept="image/*" multiple @change="(e) => createPhotos = Array.from(e.target.files || [])" class="hidden" />
        </label>

        <div class="flex justify-end gap-2">
          <button @click="showCreateModal = false" class="px-4 py-2 rounded-xl bg-gray-800 text-xs">Abbrechen</button>
          <button @click="createManualWin" class="px-5 py-2.5 rounded-2xl bg-amber-400 text-gray-950 text-xs font-black">📌 Anpinnen</button>
        </div>
      </div>
      </div>
    </Teleport>
  </div>
</template>
