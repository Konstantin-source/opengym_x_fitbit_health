<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AudioRecorder from '../components/AudioRecorder.vue'

const route = useRoute()
const router = useRouter()

const notes = ref([])
const allTags = ref([])
const searchQuery = ref('')
const activeTag = ref('')
const pinnedOnly = ref(false)
const isLoading = ref(true)
const toastMsg = ref('')
const errMsg = ref('')

// Quick composer
const newTitle = ref('')
const newContent = ref('')
const newTags = ref([])
const customTagInput = ref('')
const newColor = ref('default')
const newPinned = ref(false)
const isSavingNew = ref(false)
const isTranscribing = ref(false)

// Edit modal
const editingNote = ref(null)
const editForm = ref({ title: '', content: '', tags: [], color: 'default', is_pinned: false })
const editCustomTag = ref('')
const isSavingEdit = ref(false)

const suggestedTags = ['Gedanke', 'Idee', 'Projekt', 'Lernen', 'Privat']
const colorStyles = {
  default: 'bg-gray-900 border-gray-800 text-gray-100',
  amber: 'bg-amber-950/75 border-amber-500/35 text-amber-50',
  emerald: 'bg-emerald-950/75 border-emerald-500/35 text-emerald-50',
  sky: 'bg-sky-950/75 border-sky-500/35 text-sky-50',
  rose: 'bg-rose-950/75 border-rose-500/35 text-rose-50',
  violet: 'bg-violet-950/75 border-violet-500/35 text-violet-50',
}
const colorSwatches = [
  { key: 'default', hex: '#94a3b8', label: 'Standard' },
  { key: 'amber', hex: '#f59e0b', label: 'Warm' },
  { key: 'emerald', hex: '#10b981', label: 'Salbei' },
  { key: 'sky', hex: '#38bdf8', label: 'Himmel' },
  { key: 'rose', hex: '#f43f5e', label: 'Rosé' },
  { key: 'violet', hex: '#a855f7', label: 'Lavendel' },
]

function showToast(msg) {
  toastMsg.value = msg
  setTimeout(() => {
    if (toastMsg.value === msg) toastMsg.value = ''
  }, 4200)
}

function formatDate(iso) {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleDateString('de-DE', { day: '2-digit', month: 'short', year: 'numeric' })
  } catch {
    return iso.slice(0, 10)
  }
}

const mergedTagOptions = computed(() => {
  const set = new Set([...suggestedTags, ...allTags.value])
  return Array.from(set)
})

async function loadNotes() {
  isLoading.value = true
  try {
    const params = new URLSearchParams()
    if (searchQuery.value.trim()) params.set('q', searchQuery.value.trim())
    if (activeTag.value) params.set('tag', activeTag.value)
    if (pinnedOnly.value) params.set('pinned_only', 'true')
    const res = await fetch(`/api/notes?${params.toString()}`)
    if (res.ok) {
      const data = await res.json()
      notes.value = data.notes || []
      allTags.value = data.tags || []
    }
  } finally {
    isLoading.value = false
  }
}

function toggleNewTag(tag) {
  if (newTags.value.includes(tag)) {
    newTags.value = newTags.value.filter((t) => t !== tag)
  } else {
    newTags.value = [...newTags.value, tag]
  }
}

function addCustomNewTag() {
  const t = customTagInput.value.trim()
  if (!t) return
  if (!newTags.value.includes(t)) newTags.value = [...newTags.value, t]
  customTagInput.value = ''
}

async function createNote() {
  if ((!newTitle.value.trim() && !newContent.value.trim()) || isSavingNew.value) return
  isSavingNew.value = true
  errMsg.value = ''
  try {
    const res = await fetch('/api/notes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: newTitle.value.trim(),
        content: newContent.value.trim(),
        tags: newTags.value,
        color: newColor.value,
        is_pinned: newPinned.value,
      }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Notiz konnte nicht gespeichert werden.')
    }
    newTitle.value = ''
    newContent.value = ''
    newTags.value = []
    newColor.value = 'default'
    newPinned.value = false
    showToast('📝 Notiz gespeichert.')
    await loadNotes()
  } catch (e) {
    errMsg.value = e.message
  } finally {
    isSavingNew.value = false
  }
}

async function handleDictate({ blob, duration, mime }) {
  if (!blob) return
  isTranscribing.value = true
  errMsg.value = ''
  try {
    const fd = new FormData()
    const ext = mime && mime.includes('mp4') ? 'm4a' : 'webm'
    fd.append('audio_file', blob, `note.${ext}`)
    fd.append('audio_seconds', String(duration || 0))
    const res = await fetch('/api/notes/transcribe', { method: 'POST', body: fd })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Diktat konnte nicht transkribiert werden.')
    }
    const data = await res.json()
    if (data.text) {
      newContent.value = newContent.value.trim() ? `${newContent.value.trim()}\n${data.text}` : data.text
    }
  } catch (e) {
    errMsg.value = e.message
  } finally {
    isTranscribing.value = false
  }
}

async function togglePin(note) {
  const res = await fetch(`/api/notes/${note.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ is_pinned: !note.is_pinned }),
  })
  if (res.ok) {
    await loadNotes()
  }
}

function openEdit(note) {
  editingNote.value = note
  editForm.value = {
    title: note.title || '',
    content: note.content || '',
    tags: [...(note.tags || [])],
    color: note.color || 'default',
    is_pinned: Boolean(note.is_pinned),
  }
  editCustomTag.value = ''
}

function toggleEditTag(tag) {
  if (editForm.value.tags.includes(tag)) {
    editForm.value.tags = editForm.value.tags.filter((t) => t !== tag)
  } else {
    editForm.value.tags = [...editForm.value.tags, tag]
  }
}

function addCustomEditTag() {
  const t = editCustomTag.value.trim()
  if (!t) return
  if (!editForm.value.tags.includes(t)) editForm.value.tags = [...editForm.value.tags, t]
  editCustomTag.value = ''
}

async function saveEdit() {
  if (!editingNote.value || isSavingEdit.value) return
  isSavingEdit.value = true
  try {
    const res = await fetch(`/api/notes/${editingNote.value.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(editForm.value),
    })
    if (res.ok) {
      editingNote.value = null
      showToast('✓ Notiz aktualisiert.')
      await loadNotes()
    }
  } finally {
    isSavingEdit.value = false
  }
}

async function sendToKanban(note) {
  const res = await fetch(`/api/notes/${note.id}/to-kanban`, { method: 'POST' })
  if (res.ok) {
    showToast(`🗂️ „${note.title || 'Notiz'}“ als Aufgabe im Kanban-Board angelegt!`)
  }
}

async function deleteNote(note) {
  const res = await fetch(`/api/notes/${note.id}`, { method: 'DELETE' })
  if (res.ok) {
    if (editingNote.value?.id === note.id) editingNote.value = null
    showToast('🗑️ Notiz gelöscht.')
    await loadNotes()
  }
}

function openNoteFromQuery() {
  const qid = Number(route.query.id)
  if (!qid) return
  const found = notes.value.find((n) => n.id === qid)
  if (found) {
    openEdit(found)
    const q = { ...route.query }
    delete q.id
    router.replace({ path: '/notes', query: q })
  }
}

watch(() => route.query.id, openNoteFromQuery)

onMounted(async () => {
  await loadNotes()
  openNoteFromQuery()
})
</script>

<template>
  <div class="space-y-5">
    <!-- Header -->
    <div>
      <h1 class="text-2xl font-black text-white tracking-tight">📝 Notizen &amp; Gedanken</h1>
      <p class="text-xs text-gray-400 mt-0.5">
        Dein freies Notizbuch ohne Tages-Zwang – jederzeit wiederfindbar über Filter und <span class="font-mono">Strg+K</span>.
      </p>
    </div>

    <!-- Quick Note Composer -->
    <div class="glass-card rounded-3xl p-4 sm:p-5 space-y-3">
      <div class="flex items-center gap-2">
        <input
          v-model="newTitle"
          placeholder="Titel (optional)…"
          class="flex-1 bg-transparent text-sm font-bold text-white placeholder-gray-500 focus:outline-none"
        />
        <button
          type="button"
          @click="newPinned = !newPinned"
          class="px-2.5 py-1 rounded-xl border text-xs font-semibold transition"
          :class="newPinned ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-400'"
          title="Anpinnen"
        >
          📌
        </button>
      </div>

      <textarea
        v-model="newContent"
        @keydown.ctrl.enter="createNote"
        @keydown.meta.enter="createNote"
        rows="3"
        placeholder="Schreib einfach deinen Gedanken, eine Idee oder Notiz auf… (Strg+Enter zum Speichern)"
        class="w-full bg-gray-950 border border-gray-800 rounded-2xl p-3 text-xs sm:text-sm text-gray-100 placeholder-gray-500 focus:outline-none focus:border-amber-400/60 leading-relaxed"
      ></textarea>

      <!-- Tags + Colors + Dictate + Save -->
      <div class="flex flex-wrap items-center justify-between gap-2.5">
        <div class="flex flex-wrap items-center gap-1.5">
          <button
            v-for="tag in suggestedTags"
            :key="'new-tag-' + tag"
            type="button"
            @click="toggleNewTag(tag)"
            class="px-2.5 py-1 rounded-full text-[11px] font-semibold border transition"
            :class="newTags.includes(tag) ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-400 hover:text-white'"
          >
            #{{ tag }}
          </button>
          <input
            v-model="customTagInput"
            @keyup.enter="addCustomNewTag"
            placeholder="+ Tag"
            class="w-20 bg-gray-950 border border-gray-800 rounded-full px-2.5 py-1 text-[11px] text-white placeholder-gray-500 focus:outline-none focus:border-amber-400/60"
          />
        </div>

        <div class="flex items-center gap-2 ml-auto">
          <div class="flex items-center gap-1">
            <button
              v-for="sw in colorSwatches"
              :key="'sw-' + sw.key"
              type="button"
              @click="newColor = sw.key"
              class="w-5 h-5 rounded-full border-2 transition"
              :style="{ backgroundColor: sw.hex }"
              :class="newColor === sw.key ? 'border-white scale-110' : 'border-transparent opacity-60'"
              :title="sw.label"
            ></button>
          </div>

          <AudioRecorder compact :disabled="isTranscribing" @audio-ready="handleDictate" />

          <button
            type="button"
            @click="createNote"
            :disabled="isSavingNew || (!newTitle.trim() && !newContent.trim())"
            class="px-4 py-2 rounded-xl bg-amber-400 text-gray-950 text-xs font-black min-h-[38px] disabled:opacity-40"
          >
            {{ isSavingNew ? 'Speichere…' : 'Speichern' }}
          </button>
        </div>
      </div>

      <p v-if="isTranscribing" class="text-[11px] text-amber-300 animate-pulse">🎙️ Transkribiere Sprachnotiz…</p>
    </div>

    <!-- Toast & Error -->
    <div v-if="toastMsg" class="p-3 rounded-2xl bg-emerald-500/15 border border-emerald-500/35 text-xs text-emerald-200 font-semibold">
      {{ toastMsg }}
    </div>
    <div v-if="errMsg" class="p-3 rounded-2xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
      {{ errMsg }}
    </div>

    <!-- Filter & Search Bar -->
    <div class="flex flex-col sm:flex-row sm:items-center gap-2.5">
      <input
        v-model="searchQuery"
        @input="loadNotes"
        placeholder="In Notizen suchen…"
        class="sm:w-64 bg-gray-900 border border-gray-800 rounded-2xl px-3.5 py-2 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-amber-400/60 min-h-[40px]"
      />
      <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar sm:flex-wrap pb-0.5">
        <button
          type="button"
          @click="activeTag = ''; pinnedOnly = false; loadNotes()"
          class="px-3 py-1.5 rounded-full text-xs font-semibold border transition shrink-0"
          :class="!activeTag && !pinnedOnly ? 'bg-white text-gray-950 border-white' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
        >
          Alle ({{ notes.length }})
        </button>
        <button
          type="button"
          @click="pinnedOnly = !pinnedOnly; loadNotes()"
          class="px-3 py-1.5 rounded-full text-xs font-semibold border transition shrink-0"
          :class="pinnedOnly ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
        >
          📌 Angepinnt
        </button>
        <button
          v-for="tag in allTags"
          :key="'flt-' + tag"
          type="button"
          @click="activeTag = activeTag === tag ? '' : tag; loadNotes()"
          class="px-3 py-1.5 rounded-full text-xs font-semibold border transition shrink-0"
          :class="activeTag === tag ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
        >
          #{{ tag }}
        </button>
      </div>
    </div>

    <!-- Notes Grid -->
    <div v-if="!isLoading && !notes.length" class="bg-gray-900/50 border border-dashed border-gray-800 rounded-3xl p-10 text-center space-y-2">
      <div class="text-3xl">📝</div>
      <p class="text-sm font-bold text-white">Noch keine Notizen vorhanden</p>
      <p class="text-xs text-gray-400">Oben einfach einen Gedanken aufschreiben oder kurz einsprechen.</p>
    </div>

    <div v-else class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
      <div
        v-for="n in notes"
        :key="n.id"
        @click="openEdit(n)"
        class="rounded-2xl border p-4 space-y-2.5 cursor-pointer transition hover:border-amber-400/55 flex flex-col justify-between shadow-sm"
        :class="colorStyles[n.color] || colorStyles.default"
      >
        <div class="space-y-2">
          <div class="flex items-start justify-between gap-2">
            <h3 v-if="n.title" class="text-sm font-extrabold leading-snug">{{ n.title }}</h3>
            <span v-else class="text-[11px] font-mono opacity-60">{{ formatDate(n.updated_at) }}</span>
            <button
              type="button"
              @click.stop="togglePin(n)"
              class="text-xs px-1.5 py-0.5 rounded-lg transition shrink-0"
              :class="n.is_pinned ? 'opacity-100' : 'opacity-35 hover:opacity-80'"
              :title="n.is_pinned ? 'Lösen' : 'Anpinnen'"
            >
              📌
            </button>
          </div>
          <p v-if="n.content" class="text-xs opacity-90 whitespace-pre-line line-clamp-6 leading-relaxed">
            {{ n.content }}
          </p>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-1.5 pt-2 border-t border-white/10">
          <div class="flex flex-wrap gap-1">
            <span
              v-for="tag in n.tags"
              :key="tag"
              class="px-2 py-0.5 rounded-md bg-gray-950/60 border border-gray-800/70 text-[10px] font-semibold"
            >
              #{{ tag }}
            </span>
          </div>
          <span class="text-[10px] font-mono opacity-65">{{ formatDate(n.updated_at) }}</span>
        </div>
      </div>
    </div>

    <!-- Note Detail / Edit Modal -->
    <Teleport to="body">
      <div
        v-if="editingNote"
        class="fixed inset-0 z-[70] bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4 sheet-fade"
        @click.self="editingNote = null"
      >
        <div
          class="w-full sm:max-w-lg rounded-t-3xl sm:rounded-3xl border border-slate-800 p-5 sm:p-6 pb-sheet-safe space-y-4 sheet-up shadow-2xl max-h-[90dvh] overflow-y-auto"
          style="background-color: var(--pj-surface-elevated)"
        >
          <div class="flex items-center justify-between gap-2">
            <input
              v-model="editForm.title"
              placeholder="Titel…"
              class="flex-1 bg-transparent text-base font-extrabold text-white placeholder-gray-500 focus:outline-none"
            />
            <button
              type="button"
              @click="editForm.is_pinned = !editForm.is_pinned"
              class="px-2.5 py-1.5 rounded-xl border text-xs font-bold"
              :class="editForm.is_pinned ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-400'"
            >
              📌
            </button>
            <button type="button" @click="editingNote = null" class="w-9 h-9 rounded-xl bg-gray-800 text-gray-300">✕</button>
          </div>

          <textarea
            v-model="editForm.content"
            rows="7"
            placeholder="Notiztext…"
            class="w-full bg-gray-950 border border-gray-800 rounded-2xl p-3.5 text-sm text-gray-100 focus:outline-none focus:border-amber-400/60 leading-relaxed"
          ></textarea>

          <div class="flex flex-wrap items-center gap-1.5">
            <button
              v-for="tag in mergedTagOptions"
              :key="'ed-tag-' + tag"
              type="button"
              @click="toggleEditTag(tag)"
              class="px-2.5 py-1 rounded-full text-[11px] font-semibold border transition"
              :class="editForm.tags.includes(tag) ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-400'"
            >
              #{{ tag }}
            </button>
            <input
              v-model="editCustomTag"
              @keyup.enter="addCustomEditTag"
              placeholder="+ Tag"
              class="w-24 bg-gray-950 border border-gray-800 rounded-full px-2.5 py-1 text-[11px] text-white"
            />
          </div>

          <div class="flex items-center gap-1.5">
            <button
              v-for="sw in colorSwatches"
              :key="'ed-sw-' + sw.key"
              type="button"
              @click="editForm.color = sw.key"
              class="w-6 h-6 rounded-full border-2 transition"
              :style="{ backgroundColor: sw.hex }"
              :class="editForm.color === sw.key ? 'border-white scale-110' : 'border-transparent opacity-60'"
              :title="sw.label"
            ></button>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-gray-800">
            <div class="flex items-center gap-2">
              <button
                type="button"
                @click="sendToKanban(editingNote)"
                class="px-3 py-2 rounded-xl bg-violet-500/15 border border-violet-400/40 text-violet-200 text-xs font-bold"
              >
                🗂️ → Kanban
              </button>
              <button
                type="button"
                @click="deleteNote(editingNote)"
                class="px-3 py-2 rounded-xl bg-rose-500/15 text-rose-300 text-xs font-semibold"
              >
                🗑️
              </button>
            </div>
            <button
              type="button"
              @click="saveEdit"
              :disabled="isSavingEdit"
              class="px-5 py-2 rounded-xl bg-amber-400 text-gray-950 text-xs font-black disabled:opacity-40"
            >
              {{ isSavingEdit ? 'Speichere…' : 'Speichern' }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>
