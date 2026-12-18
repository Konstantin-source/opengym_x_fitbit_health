<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import confetti from 'canvas-confetti'
import AudioRecorder from '../components/AudioRecorder.vue'
import EntryEditor from '../components/EntryEditor.vue'
import LiveCoachModal from '../components/LiveCoachModal.vue'
import WorkoutCard from '../components/WorkoutCard.vue'

const route = useRoute()
const router = useRouter()
const mediaUrl = (path) => `${import.meta.env.BASE_URL}api/media/${path}`

function toIsoDate(d) {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function getDefaultDate() {
  const now = new Date()
  if (now.getHours() < 4) {
    now.setDate(now.getDate() - 1)
  }
  return toIsoDate(now)
}

function offsetDate(daysAgo) {
  const base = new Date(`${getDefaultDate()}T12:00:00`)
  base.setDate(base.getDate() - daysAgo)
  return toIsoDate(base)
}

function formatGermanDate(isoStr) {
  try {
    const d = new Date(`${isoStr}T12:00:00`)
    return d.toLocaleDateString('de-DE', { weekday: 'short', day: '2-digit', month: 'short' })
  } catch {
    return isoStr
  }
}

const prompts = [
  'Was war heute dein bester Moment?',
  'Wen hast du heute gesehen oder gesprochen?',
  'Worauf bist du heute ein kleines bisschen stolz?',
  'Wie hat sich deine Energie heute angefühlt?',
]
const dailyPrompt = prompts[new Date().getDate() % prompts.length]

const showAudioGuide = ref(typeof window !== 'undefined' ? window.innerWidth >= 640 : true)
const audioGuidePoints = [
  {
    icon: '🗓️',
    title: 'Grober Tagesablauf',
    hint: 'Was stand an (Morgen, Arbeit/Uni, Abend)? Was war Highlight oder Lowlight?',
  },
  {
    icon: '📊',
    title: 'Tagesrating & Energie',
    hint: 'Stimmung (1–10) und Energielevel kurz einordnen.',
  },
  {
    icon: '🎯',
    title: 'Ziele, Progress & Wins',
    hint: 'Woran hast du gearbeitet (gerne mit Dauer/Anzahl), was hast du geschafft?',
  },
  {
    icon: '👥',
    title: 'Soziale Kontakte',
    hint: 'Wen hast du getroffen, angerufen oder geschrieben – und wie war der Vibe?',
  },
  {
    icon: '😴',
    title: 'Schlaf & Gefühle',
    hint: 'Wie viele Stunden Schlaf und welche Emotionen waren heute präsent?',
  },
  {
    icon: '🧭',
    title: 'Fokus für morgen',
    hint: 'Ein offener Gedanke oder was dir morgen wichtig ist.',
  },
]

const initialQueryDate = typeof route.query.date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(route.query.date)
  ? route.query.date
  : getDefaultDate()

const entryDate = ref(initialQueryDate)
const existingEntry = ref(null)
const isEditingExisting = ref(false)
const showExistingAudio = ref(false)
const doneTasksToday = ref([])
const workoutsToday = ref([])
const bodyweightToday = ref(null)
const audioJobsToday = ref([])
const otherPendingReviews = ref([])
const isUploadingAudio = ref(false)
const audioSavedNotice = ref('')
const showTextInput = ref(false)
const showLiveCoach = ref(false)
const textInput = ref('')
const isAnalyzing = ref(false)
const analyzeStage = ref('Höre zu…')
const errorMsg = ref('')
const warningMsg = ref('')
let pollTimer = null

// Draft state returned by /entries/capture
const draft = ref(null)
const proseView = ref('prose') // 'prose' | 'transcript'
const audioClips = ref([])
const allGoals = ref([])
const allPeople = ref([])

// Editable Win & New Goal selections + attached photo files per candidate index
const acceptedWinIdx = ref({})
const winPhotoFiles = ref({})
const acceptedNewGoalIdx = ref({})
const acceptedKanbanIdx = ref({})

// Follow-up state
const followupAnswer = ref('')
const isFollowupSending = ref(false)

// Saved confirmation banner
const savedResult = ref(null)

// Offline queue in localStorage
const offlineQueueCount = ref(0)

const quickDatePills = computed(() => [
  { label: 'Heute', date: offsetDate(0) },
  { label: 'Gestern', date: offsetDate(1) },
  { label: 'Vorgestern', date: offsetDate(2) },
])

function checkOfflineQueue() {
  try {
    const q = JSON.parse(localStorage.getItem('journal_offline_queue') || '[]')
    offlineQueueCount.value = q.length
  } catch {
    offlineQueueCount.value = 0
  }
}

async function loadMetadata() {
  try {
    const [gRes, pRes] = await Promise.all([fetch('/api/goals'), fetch('/api/people')])
    if (gRes.ok) allGoals.value = await gRes.json()
    if (pRes.ok) allPeople.value = await pRes.json()
  } catch {}
}

function notifyAudioJobsChanged() {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event('journal-audio-jobs-changed'))
  }
}

const activeAudioJobs = computed(() =>
  audioJobsToday.value.filter((j) => j.status === 'queued' || j.status === 'processing')
)

const failedAudioJobs = computed(() =>
  audioJobsToday.value.filter((j) => j.status === 'error')
)

const hasPendingReview = computed(() =>
  Boolean(existingEntry.value?.review_pending && existingEntry.value?.pending_draft)
)

const pendingWinCount = computed(() =>
  existingEntry.value?.pending_draft?.win_candidates?.length || 0
)

const pendingNewGoalCount = computed(() =>
  existingEntry.value?.pending_draft?.new_goal_suggestions?.length || 0
)

const pendingKanbanCount = computed(() =>
  existingEntry.value?.pending_draft?.kanban_actions?.length || 0
)

const pendingFollowupCount = computed(() =>
  existingEntry.value?.pending_draft?.followup_questions?.length || 0
)

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function syncPolling() {
  if (activeAudioJobs.value.length > 0) {
    if (!pollTimer) {
      pollTimer = setInterval(async () => {
        const hadActive = activeAudioJobs.value.length > 0
        await checkExisting(false, true)
        if (hadActive && activeAudioJobs.value.length === 0) {
          audioSavedNotice.value = ''
          await loadMetadata()
          notifyAudioJobsChanged()
        }
      }, 2500)
    }
  } else {
    stopPolling()
  }
}

async function loadGlobalAudioStatus() {
  try {
    const res = await fetch('/api/audio-jobs')
    if (res.ok) {
      const data = await res.json()
      otherPendingReviews.value = (data.pending_reviews || []).filter(
        (r) => r.entry_date !== entryDate.value
      )
    }
  } catch {}
}

function initDraftSelections(draftObj) {
  const winSel = {}
  ;(draftObj?.win_candidates || []).forEach((_, idx) => {
    winSel[idx] = true
  })
  acceptedWinIdx.value = winSel
  winPhotoFiles.value = {}

  const goalSel = {}
  ;(draftObj?.new_goal_suggestions || []).forEach((_, idx) => {
    goalSel[idx] = true
  })
  acceptedNewGoalIdx.value = goalSel
  const kanbanSel = {}
  ;(draftObj?.kanban_actions || []).forEach((_, idx) => {
    kanbanSel[idx] = true
  })
  acceptedKanbanIdx.value = kanbanSel
}

function openPendingReview() {
  if (!existingEntry.value?.pending_draft) return
  draft.value = JSON.parse(JSON.stringify(existingEntry.value.pending_draft))
  audioClips.value = existingEntry.value.audio_clips || []
  proseView.value = 'prose'
  isEditingExisting.value = false
  savedResult.value = null
  initDraftSelections(draft.value)
}

async function dismissPendingReview() {
  errorMsg.value = ''
  try {
    const res = await fetch(`/api/entries/${entryDate.value}/dismiss-review`, { method: 'POST' })
    if (!res.ok) throw new Error('Konnte Review-Hinweis nicht schließen.')
    if (draft.value) draft.value = null
    await checkExisting()
    await loadGlobalAudioStatus()
    notifyAudioJobsChanged()
  } catch (err) {
    errorMsg.value = err.message
  }
}

async function retryAudioJob(jobId) {
  errorMsg.value = ''
  try {
    const res = await fetch(`/api/audio-jobs/${jobId}/retry`, { method: 'POST' })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Erneutes Verarbeiten fehlgeschlagen.')
    }
    audioSavedNotice.value = 'Audio wird erneut im Hintergrund verarbeitet…'
    await checkExisting()
    notifyAudioJobsChanged()
  } catch (err) {
    errorMsg.value = err.message
  }
}

async function deleteAudioJob(jobId) {
  errorMsg.value = ''
  try {
    const res = await fetch(`/api/audio-jobs/${jobId}`, { method: 'DELETE' })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Audio-Job konnte nicht gelöscht werden.')
    }
    await checkExisting()
    notifyAudioJobsChanged()
  } catch (err) {
    errorMsg.value = err.message
  }
}

function filenameForAudioMime(mime) {
  const m = (mime || '').toLowerCase()
  if (m.includes('mp4') || m.includes('m4a') || m.includes('aac')) return 'capture.m4a'
  if (m.includes('ogg')) return 'capture.ogg'
  if (m.includes('wav')) return 'capture.wav'
  if (m.includes('mpeg') || m.includes('mp3')) return 'capture.mp3'
  return 'capture.webm'
}

async function checkExisting(autoOpenEdit = false, silent = false) {
  try {
    const res = await fetch(`/api/entries/${entryDate.value}`)
    if (res.ok) {
      const data = await res.json()
      existingEntry.value = data.exists ? data : null
      doneTasksToday.value = data.done_tasks || []
      workoutsToday.value = data.workouts || []
      bodyweightToday.value = data.bodyweight || null
      audioJobsToday.value = data.audio_jobs || []
      if (autoOpenEdit && existingEntry.value) {
        isEditingExisting.value = true
      }
      syncPolling()
      if (!silent) {
        loadGlobalAudioStatus()
      }
    }
  } catch {}
}

watch(
  () => route.query,
  (q) => {
    if (typeof q.date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(q.date)) {
      if (entryDate.value !== q.date) {
        entryDate.value = q.date
      } else if (q.edit === '1' && existingEntry.value) {
        isEditingExisting.value = true
      }
    }
  }
)

watch(entryDate, () => {
  stopPolling()
  draft.value = null
  savedResult.value = null
  audioSavedNotice.value = ''
  isEditingExisting.value = false
  showExistingAudio.value = false
  checkExisting(route.query.edit === '1')
})

function resolveGoalLabel(gid) {
  const g = allGoals.value.find((x) => x.goal_id === gid)
  return g ? `${g.emoji} ${g.title}` : gid
}

function resolveGoalKind(gid) {
  const g = allGoals.value.find((x) => x.goal_id === gid)
  return g?.kind || 'hours'
}

function stepDraftGoal(gl, delta) {
  const kind = resolveGoalKind(gl.goal_id)
  if (kind === 'count') {
    gl.count = Math.max(0, Math.min(20, (Number(gl.count) || 0) + delta))
  } else {
    gl.hours = Math.max(0, Math.min(24, Math.round(((Number(gl.hours) || 0) + delta) * 2) / 2))
  }
}

async function handleLiveTranscript(transcriptText) {
  showLiveCoach.value = false
  if (!transcriptText || !transcriptText.trim()) return
  textInput.value = transcriptText.trim()
  await runCapture({ text: textInput.value })
}

async function runCapture({ blob = null, duration = 0, mime = 'audio/webm', text = '' }) {
  errorMsg.value = ''
  warningMsg.value = ''
  savedResult.value = null
  isEditingExisting.value = false
  isAnalyzing.value = true

  const stages = ['Höre zu…', 'Schreibe deine Prosa…', 'Erkenne Ziele & Menschen…', 'Prüfe auf Wins…']
  let sIdx = 0
  analyzeStage.value = stages[0]
  const stageTimer = setInterval(() => {
    sIdx = (sIdx + 1) % stages.length
    analyzeStage.value = stages[sIdx]
  }, 1600)

  try {
    const fd = new FormData()
    fd.append('entry_date', entryDate.value)
    fd.append('mode', existingEntry.value ? 'addendum' : 'new')
    if (blob) {
      fd.append('audio_file', blob, 'capture.webm')
      fd.append('audio_seconds', String(duration || 0))
    }
    if (text) {
      fd.append('text', text)
    }

    const res = await fetch('/api/entries/capture', { method: 'POST', body: fd })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || `Serverfehler (${res.status})`)
    }
    const data = await res.json()
    draft.value = data.draft
    audioClips.value = data.audio_clips || []
    warningMsg.value = data.warning || ''
    proseView.value = 'prose'

    initDraftSelections(data.draft)
    await checkExisting(false, true)
    notifyAudioJobsChanged()
  } catch (err) {
    if (!navigator.onLine && text) {
      const q = JSON.parse(localStorage.getItem('journal_offline_queue') || '[]')
      q.push({ entry_date: entryDate.value, text, created_at: new Date().toISOString() })
      localStorage.setItem('journal_offline_queue', JSON.stringify(q))
      checkOfflineQueue()
      errorMsg.value = 'Du bist offline. Text wurde zwischengespeichert und kann später gesendet werden.'
    } else {
      errorMsg.value = err.message || 'Analyse fehlgeschlagen.'
    }
  } finally {
    clearInterval(stageTimer)
    isAnalyzing.value = false
  }
}

async function handleAudioReady({ blob, duration, mime }) {
  errorMsg.value = ''
  warningMsg.value = ''
  savedResult.value = null
  isEditingExisting.value = false
  isUploadingAudio.value = true

  try {
    const fd = new FormData()
    fd.append('entry_date', entryDate.value)
    fd.append('mode', 'auto')
    fd.append('audio_file', blob, filenameForAudioMime(mime))
    fd.append('audio_seconds', String(duration || 0))

    const res = await fetch('/api/entries/capture-audio', { method: 'POST', body: fd })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || `Upload fehlgeschlagen (${res.status})`)
    }
    audioSavedNotice.value =
      'Audio gespeichert! Die Verarbeitung läuft im Hintergrund – du kannst die Seite einfach verlassen oder weiter einsprechen.'
    await checkExisting()
    notifyAudioJobsChanged()
  } catch (err) {
    errorMsg.value = err.message || 'Audio konnte nicht gespeichert werden.'
  } finally {
    isUploadingAudio.value = false
  }
}

async function handleTextSubmit() {
  if (!textInput.value.trim()) return
  await runCapture({ text: textInput.value.trim() })
}

async function reanalyzeExistingEntry() {
  if (!existingEntry.value || isAnalyzing.value) return
  errorMsg.value = ''
  warningMsg.value = ''
  savedResult.value = null
  isEditingExisting.value = false
  isAnalyzing.value = true
  let stageIdx = 0
  analysisStage.value = 'Analysiere bestehenden Text erneut mit Gemini…'
  const stageTimer = setInterval(() => {
    stageIdx = Math.min(stageIdx + 1, analysisStages.length - 1)
    analysisStage.value = analysisStages[stageIdx]
  }, 1600)

  try {
    const res = await fetch(`/api/entries/${entryDate.value}/reanalyze`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source: 'auto' }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || `Serverfehler (${res.status})`)
    }
    const data = await res.json()
    draft.value = data.draft
    audioClips.value = data.audio_clips || []
    warningMsg.value = data.warning || ''
    proseView.value = 'prose'
    initDraftSelections(data.draft)
  } catch (err) {
    errorMsg.value = err.message || 'Erneute Analyse fehlgeschlagen.'
  } finally {
    clearInterval(stageTimer)
    isAnalyzing.value = false
  }
}

async function sendFollowup({ blob = null, duration = 0, text = '' }) {
  if (!draft.value || !draft.value.followup_questions?.length) return
  const question = draft.value.followup_questions[0]
  isFollowupSending.value = true
  try {
    const fd = new FormData()
    fd.append('question', question)
    if (blob) {
      fd.append('audio_file', blob, 'followup.webm')
      fd.append('audio_seconds', String(duration || 0))
    } else {
      fd.append('answer_text', text)
    }
    const res = await fetch(`/api/entries/${entryDate.value}/followup`, { method: 'POST', body: fd })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Rückfrage konnte nicht eingearbeitet werden.')
    }
    const data = await res.json()
    draft.value = data.draft
    audioClips.value = data.audio_clips || []
    followupAnswer.value = ''
  } catch (err) {
    errorMsg.value = err.message
  } finally {
    isFollowupSending.value = false
  }
}

function skipFollowup() {
  if (draft.value) draft.value.followup_questions = []
}

function removeGoalLog(idx) {
  draft.value.goal_logs.splice(idx, 1)
}

function addGoalChip(goalId) {
  if (!goalId || !draft.value) return
  const exists = draft.value.goal_logs.some((g) => g.goal_id === goalId)
  if (exists) return
  const kind = resolveGoalKind(goalId)
  draft.value.goal_logs.push({
    goal_id: goalId,
    hours: kind === 'hours' ? 1.0 : null,
    count: kind === 'count' ? 1 : null,
    note: '',
  })
}

function removePerson(idx) {
  draft.value.people.splice(idx, 1)
}

function onWinPhotoPick(idx, event) {
  const file = event.target.files?.[0]
  if (file) {
    winPhotoFiles.value = { ...winPhotoFiles.value, [idx]: file }
  }
}

function addManualWinCandidate() {
  if (!draft.value) return
  if (!draft.value.win_candidates) draft.value.win_candidates = []
  const idx = draft.value.win_candidates.length
  draft.value.win_candidates.push({
    title: '',
    description: '',
    category: 'Persönlich',
    size: 'medium',
    emoji: '🏆',
    quote: '',
    goal_id: null,
    person_names: [],
  })
  acceptedWinIdx.value = { ...acceptedWinIdx.value, [idx]: true }
}

async function confirmEntry() {
  if (!draft.value) return
  isAnalyzing.value = true
  analyzeStage.value = 'Speichere deinen Tag…'

  try {
    const acceptedWins = []
    const acceptedPhotoQueue = []
    ;(draft.value.win_candidates || []).forEach((w, idx) => {
      if (acceptedWinIdx.value[idx] && (w.title || '').trim()) {
        acceptedWins.push({
          title: w.title.trim(),
          description: w.description || '',
          category: w.category || 'Persönlich',
          size: w.size || 'medium',
          emoji: w.emoji || '🏆',
          color: 'amber',
          quote: w.quote || '',
          goal_id: w.goal_id || null,
          person_names: w.person_names || [],
        })
        acceptedPhotoQueue.push(winPhotoFiles.value[idx] || null)
      }
    })

    const acceptedNewGoals = []
    ;(draft.value.new_goal_suggestions || []).forEach((ng, idx) => {
      if (acceptedNewGoalIdx.value[idx] && (ng.title || '').trim()) {
        acceptedNewGoals.push({
          title: ng.title.trim(),
          emoji: ng.emoji || '🎯',
          color: ng.color || '#38bdf8',
          category: ng.category || 'Persönlich',
          kind: ng.kind === 'hours' ? 'hours' : 'count',
          target_per_week: Number(ng.target_per_week) || 3,
          aliases: ng.aliases || [],
        })
      }
    })

    const payload = {
      prose: draft.value.prose,
      raw_transcript: draft.value.transcript,
      title: draft.value.title,
      mood: Number(draft.value.mood),
      energy: Number(draft.value.energy),
      sleep_hours: draft.value.sleep_hours !== null && draft.value.sleep_hours !== '' ? Number(draft.value.sleep_hours) : null,
      emotions: draft.value.emotions || [],
      highlights: draft.value.highlights || [],
      lowlights: draft.value.lowlights || [],
      goal_logs: draft.value.goal_logs || [],
      people: (draft.value.people || []).map((p) => ({
        name: p.name,
        matched_person_id: p.matched_person_id,
        circle: p.suggested_circle || 'Freunde',
        kind: p.kind || 'persönlich',
        summary: p.summary || '',
        vibe: p.vibe ?? 1,
        create_if_new: true,
      })),
      person_connections: draft.value.person_connections || [],
      accepted_wins: acceptedWins,
      accepted_new_goals: acceptedNewGoals,
      kanban_actions: (draft.value.kanban_actions || []).filter((_, idx) => acceptedKanbanIdx.value[idx]),
    }

    const res = await fetch(`/api/entries/${entryDate.value}/confirm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Speichern fehlgeschlagen.')
    }
    const result = await res.json()

    for (let i = 0; i < (result.created_win_ids || []).length; i++) {
      const file = acceptedPhotoQueue[i]
      const winId = result.created_win_ids[i]
      if (file && winId) {
        const pfd = new FormData()
        pfd.append('file', file)
        await fetch(`/api/wins/${winId}/photos`, { method: 'POST', body: pfd })
      }
    }

    if ((result.created_win_ids || []).length > 0) {
      confetti({ particleCount: 70, spread: 65, origin: { y: 0.7 } })
    }

    savedResult.value = result
    draft.value = null
    textInput.value = ''
    showTextInput.value = false
    await checkExisting()
    await loadMetadata()
    notifyAudioJobsChanged()
  } catch (err) {
    errorMsg.value = err.message
  } finally {
    isAnalyzing.value = false
  }
}

async function pinMilestone(m) {
  await fetch('/api/wins', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      win_date: entryDate.value,
      title: m.title,
      description: m.description,
      category: m.category,
      size: m.size,
      emoji: m.emoji,
      color: 'amber',
      goal_id: m.goal_id || null,
      quote: m.quote || '',
      source: 'milestone',
    }),
  })
  confetti({ particleCount: 60, spread: 55, origin: { y: 0.7 } })
  savedResult.value.milestone_candidates = savedResult.value.milestone_candidates.filter((x) => x.title !== m.title)
}

async function onExistingEdited(updated) {
  existingEntry.value = { exists: true, ...updated }
  isEditingExisting.value = false
  await loadMetadata()
  if (route.query.edit) {
    router.replace({ path: '/', query: { date: entryDate.value } })
  }
}

async function onExistingDeleted() {
  existingEntry.value = null
  isEditingExisting.value = false
  await checkExisting()
}

const availableToAddGoals = computed(() => {
  if (!draft.value) return []
  const used = new Set(draft.value.goal_logs.map((g) => g.goal_id))
  return allGoals.value.filter((g) => !used.has(g.goal_id))
})

onMounted(async () => {
  loadMetadata()
  await checkExisting(route.query.edit === '1')
  checkOfflineQueue()
  if (route.query.reanalyze === '1' && existingEntry.value) {
    const q = { ...route.query }
    delete q.reanalyze
    router.replace({ path: '/', query: q })
    await reanalyzeExistingEntry()
  }
})

onUnmounted(() => {
  stopPolling()
})
</script>

<template>
  <div class="max-w-2xl mx-auto space-y-5">
    <!-- Top Greeting & Quick Date Strip -->
    <div class="space-y-3">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h1 class="text-2xl sm:text-3xl font-extrabold text-white tracking-tight">Wie war dein Tag?</h1>
          <p class="text-xs sm:text-sm text-gray-400 mt-0.5">{{ dailyPrompt }}</p>
        </div>
        <button
          type="button"
          @click="showLiveCoach = true"
          class="px-3 py-2 rounded-xl bg-gradient-to-r from-emerald-500/15 to-cyan-500/15 border border-emerald-400/35 text-emerald-200 hover:text-white text-xs font-bold shrink-0 min-h-[38px] transition active:scale-95"
          title="Echtzeit-Sprachgespräch mit Gemini Live"
        >
          ✨ Live-Coach
        </button>
      </div>

      <LiveCoachModal
        v-if="showLiveCoach"
        :entry-date="entryDate"
        @close="showLiveCoach = false"
        @use-transcript="handleLiveTranscript"
      />

      <!-- Mobile-friendly Quick Date Pills + Native Date Trigger -->
      <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-0.5">
        <button
          v-for="qd in quickDatePills"
          :key="qd.date"
          type="button"
          @click="entryDate = qd.date"
          class="px-3 py-2 rounded-xl text-xs font-semibold border transition shrink-0 min-h-[38px] active:scale-95"
          :class="entryDate === qd.date
            ? 'bg-sky-500/20 border-sky-400/50 text-sky-200'
            : 'bg-gray-900/80 border-gray-800 text-gray-400 hover:text-white'"
        >
          {{ qd.label }}
        </button>

        <label
          class="relative px-3 py-2 rounded-xl text-xs font-mono font-semibold border transition shrink-0 min-h-[38px] flex items-center gap-1.5 cursor-pointer"
          :class="!quickDatePills.some((q) => q.date === entryDate)
            ? 'bg-sky-500/20 border-sky-400/50 text-sky-200'
            : 'bg-gray-900/80 border-gray-800 text-gray-300 hover:border-gray-700'"
        >
          <span>📅</span>
          <span>{{ formatGermanDate(entryDate) }}</span>
          <input
            type="date"
            v-model="entryDate"
            class="absolute inset-0 opacity-0 cursor-pointer w-full h-full"
            aria-label="Datum wählen"
          />
        </label>
      </div>
    </div>

    <!-- Offline Queue Banner -->
    <div v-if="offlineQueueCount > 0" class="p-3 rounded-2xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200 flex items-center justify-between">
      <span>📶 {{ offlineQueueCount }} Offline-Eintrag wartet auf Verbindung</span>
    </div>

    <!-- Pending Reviews on Other Dates -->
    <div
      v-if="otherPendingReviews.length && !draft && !isEditingExisting"
      class="p-3 rounded-2xl bg-amber-400/10 border border-amber-400/30 flex flex-wrap items-center justify-between gap-2 text-xs"
    >
      <span class="text-amber-200 font-semibold">
        ✨ {{ otherPendingReviews.length }} weitere Auswertung{{ otherPendingReviews.length > 1 ? 'en' : '' }} bereit zum Prüfen
      </span>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="pr in otherPendingReviews.slice(0, 3)"
          :key="pr.entry_date"
          type="button"
          @click="entryDate = pr.entry_date"
          class="px-2.5 py-1 rounded-xl bg-amber-400/20 hover:bg-amber-400/30 border border-amber-400/40 text-amber-100 font-bold text-[11px]"
        >
          {{ formatGermanDate(pr.entry_date) }} →
        </button>
      </div>
    </div>

    <!-- Background Audio Processing Queue (Non-blocking!) -->
    <div
      v-if="(activeAudioJobs.length || failedAudioJobs.length) && !isEditingExisting"
      class="space-y-2.5"
    >
      <!-- Queued / Processing Jobs -->
      <div
        v-for="job in activeAudioJobs"
        :key="job.id"
        class="p-4 rounded-2xl bg-indigo-500/10 border border-indigo-400/35 space-y-2.5"
      >
        <div class="flex items-center justify-between gap-3">
          <div class="flex items-center gap-2.5 min-w-0">
            <div class="w-5 h-5 rounded-full border-2 border-indigo-400/30 border-t-indigo-300 animate-spin shrink-0"></div>
            <div class="min-w-0">
              <p class="text-xs font-bold text-indigo-100">
                {{ job.status === 'processing' ? 'Audio wird im Hintergrund verarbeitet…' : 'Audio gespeichert – wartet auf Verarbeitung…' }}
              </p>
              <p class="text-[11px] text-indigo-200/75">
                Inkl. Komprimierung &amp; erledigter Tickets. Du kannst die Seite verlassen oder weiter einsprechen.
              </p>
            </div>
          </div>
          <span class="px-2 py-0.5 rounded-lg bg-indigo-500/20 text-[10px] font-mono font-bold text-indigo-200 shrink-0">
            {{ job.status === 'processing' ? 'KI läuft' : 'Gespeichert' }}
          </span>
        </div>
        <audio controls :src="mediaUrl(job.audio_path)" class="w-full h-8"></audio>
      </div>

      <!-- Failed Jobs (Audio safely preserved, 1-click Retry!) -->
      <div
        v-for="job in failedAudioJobs"
        :key="job.id"
        class="p-4 rounded-2xl bg-rose-500/10 border border-rose-500/35 space-y-2.5"
      >
        <div class="flex items-start justify-between gap-2">
          <div class="min-w-0">
            <p class="text-xs font-bold text-rose-200">
              ⚠️ Verarbeitung fehlgeschlagen (Audio ist sicher gespeichert)
            </p>
            <p v-if="job.error_message" class="text-[11px] text-rose-300/80 mt-0.5 break-words">
              {{ job.error_message }}
            </p>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              @click="retryAudioJob(job.id)"
              class="px-3 py-1.5 rounded-xl bg-rose-500/25 hover:bg-rose-500/35 border border-rose-400/40 text-rose-100 text-[11px] font-bold min-h-[34px]"
            >
              ↻ Erneut
            </button>
            <button
              type="button"
              @click="deleteAudioJob(job.id)"
              title="Audio-Job löschen"
              class="px-2.5 py-1.5 rounded-xl bg-gray-900 border border-gray-800 text-gray-400 hover:text-rose-300 text-[11px] min-h-[34px]"
            >
              🗑️
            </button>
          </div>
        </div>
        <audio controls :src="mediaUrl(job.audio_path)" class="w-full h-8"></audio>
      </div>
    </div>

    <!-- Saved Notice Toast -->
    <div
      v-if="audioSavedNotice && !activeAudioJobs.length && !draft"
      class="p-3 rounded-2xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-200 flex items-center justify-between gap-2"
    >
      <span>✅ {{ audioSavedNotice }}</span>
      <button type="button" @click="audioSavedNotice = ''" class="text-emerald-300/70 hover:text-white px-1">✕</button>
    </div>

    <!-- Optional Review Ready Banner (Entry already saved; Wins & Co. ready to add or skip) -->
    <div
      v-if="hasPendingReview && !draft && !isEditingExisting"
      class="p-4 sm:p-5 rounded-3xl bg-gradient-to-br from-amber-500/15 via-emerald-500/10 to-sky-500/10 border border-amber-400/40 space-y-3 sheet-up"
    >
      <div class="flex items-start justify-between gap-3">
        <div class="min-w-0">
          <span class="text-[11px] font-bold uppercase tracking-wider text-amber-300">
            ✨ Verarbeitung fertig • Eintrag bereits gespeichert
          </span>
          <h3 class="text-sm sm:text-base font-extrabold text-white mt-0.5">
            Wins, Ziele &amp; Details optional prüfen
          </h3>
          <p class="text-xs text-gray-300 mt-1">
            Dein Tag ist schon im Kalender &amp; Streak gespeichert. Du kannst jetzt noch Vorschläge anpinnen oder einfach überspringen.
          </p>
        </div>
      </div>

      <div class="flex flex-wrap gap-1.5 text-[11px]">
        <span class="px-2.5 py-1 rounded-xl bg-amber-400/15 border border-amber-400/35 text-amber-200 font-semibold">
          🏆 {{ pendingWinCount }} Win-Vorschlag{{ pendingWinCount === 1 ? '' : 'e' }}
        </span>
        <span v-if="pendingNewGoalCount" class="px-2.5 py-1 rounded-xl bg-indigo-500/15 border border-indigo-400/35 text-indigo-200 font-semibold">
          🎯 {{ pendingNewGoalCount }} neues Ziel
        </span>
        <span v-if="pendingKanbanCount" class="px-2.5 py-1 rounded-xl bg-violet-500/15 border border-violet-400/35 text-violet-200 font-semibold">
          🗂️ {{ pendingKanbanCount }} Todo-Update{{ pendingKanbanCount === 1 ? '' : 's' }}
        </span>
        <span v-if="pendingFollowupCount" class="px-2.5 py-1 rounded-xl bg-sky-500/15 border border-sky-400/35 text-sky-200 font-semibold">
          💬 {{ pendingFollowupCount }} Rückfrage{{ pendingFollowupCount === 1 ? '' : 'n' }}
        </span>
      </div>

      <div class="flex flex-wrap items-center gap-2 pt-1">
        <button
          type="button"
          @click="openPendingReview"
          class="flex-1 sm:flex-none px-4 py-2.5 rounded-2xl bg-gradient-to-r from-amber-400 to-emerald-400 text-gray-950 font-extrabold text-xs shadow-md min-h-[42px] active:scale-[0.99] transition"
        >
          ✨ Wins &amp; Co. prüfen
        </button>
        <button
          type="button"
          @click="dismissPendingReview"
          class="px-4 py-2.5 rounded-2xl bg-gray-950/80 hover:bg-gray-900 border border-white/15 text-gray-200 font-semibold text-xs min-h-[42px] active:scale-[0.99] transition"
        >
          ✓ Passt so (ohne Wins)
        </button>
      </div>
    </div>

    <!-- Full Inline Editor for Existing Entry -->
    <div v-if="isEditingExisting && existingEntry" class="glass-card rounded-3xl p-4 sm:p-6 space-y-4 sheet-up">
      <div class="flex items-center justify-between border-b border-white/10 pb-3">
        <div>
          <span class="text-[11px] font-mono text-sky-300">{{ entryDate }}</span>
          <h2 class="text-base sm:text-lg font-extrabold text-white">Eintrag bearbeiten</h2>
        </div>
        <button
          type="button"
          @click="isEditingExisting = false"
          class="w-10 h-10 rounded-xl bg-gray-800 text-gray-300 font-bold"
        >✕</button>
      </div>

      <EntryEditor
        :entry-date="entryDate"
        :entry="existingEntry"
        :all-goals="allGoals"
        :all-people="allPeople"
        @saved="onExistingEdited"
        @deleted="onExistingDeleted"
        @cancel="isEditingExisting = false"
      />
    </div>

    <!-- Existing Entry Card (Edit OR Append Addendum) -->
    <div
      v-else-if="existingEntry && !draft && !savedResult"
      class="p-4 sm:p-5 rounded-3xl bg-sky-500/10 border border-sky-500/30 space-y-3"
    >
      <div class="flex items-start justify-between gap-2">
        <div class="min-w-0">
          <span class="text-[11px] font-bold uppercase tracking-wider text-sky-300">
            ✓ Eintrag für {{ formatGermanDate(entryDate) }} vorhanden
          </span>
          <h3 class="text-sm sm:text-base font-extrabold text-white truncate mt-0.5">
            {{ existingEntry.title || 'Tageseintrag' }}
          </h3>
        </div>
        <div class="flex items-center gap-1.5 shrink-0 font-mono text-xs">
          <span class="px-2 py-1 rounded-lg bg-sky-500/20 text-sky-200 font-bold">★{{ existingEntry.mood }}</span>
          <span class="px-2 py-1 rounded-lg bg-emerald-500/15 text-emerald-200 font-bold">⚡{{ existingEntry.energy }}</span>
        </div>
      </div>

      <p class="text-xs text-gray-200/90 line-clamp-3 leading-relaxed">
        {{ existingEntry.prose }}
      </p>

      <div class="flex flex-wrap items-center gap-2 text-[11px] text-gray-300">
        <span v-if="existingEntry.sleep_hours" class="px-2 py-0.5 rounded-lg bg-gray-950/70 border border-white/10">
          😴 {{ existingEntry.sleep_hours }}h
        </span>
        <span v-if="existingEntry.goal_logs?.length" class="px-2 py-0.5 rounded-lg bg-gray-950/70 border border-white/10">
          🎯 {{ existingEntry.goal_logs.length }} Ziel(e)
        </span>
        <span v-if="existingEntry.interactions?.length" class="px-2 py-0.5 rounded-lg bg-gray-950/70 border border-white/10">
          👥 {{ existingEntry.interactions.length }} Kontakt(e)
        </span>
        <span v-if="workoutsToday.length" class="px-2 py-0.5 rounded-lg bg-orange-500/15 border border-orange-500/30 text-orange-200">
          🏋️ {{ workoutsToday.length }} Training{{ workoutsToday.some((w) => w.prs?.length) ? ' • 🏆 PR' : '' }}
        </span>
        <button
          v-if="existingEntry.audio_clips?.length"
          type="button"
          @click="showExistingAudio = !showExistingAudio"
          class="px-2 py-0.5 rounded-lg bg-gray-950/70 border border-white/10 text-sky-300 hover:text-white"
        >
          🎙️ {{ existingEntry.audio_clips.length }} Audio {{ showExistingAudio ? '▾' : '▸' }}
        </button>
      </div>

      <div v-if="showExistingAudio && existingEntry.audio_clips?.length" class="space-y-2 pt-1">
        <audio
          v-for="clip in existingEntry.audio_clips"
          :key="clip.id"
          controls
          :src="mediaUrl(clip.path)"
          class="w-full h-9"
        ></audio>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-sky-500/20">
        <p class="text-[11px] text-sky-200/80">
          Neu Einsprechen wird als <b>Nachtrag</b> ergänzt.
        </p>
        <div class="flex flex-wrap items-center gap-2">
          <button
            type="button"
            @click="reanalyzeExistingEntry"
            :disabled="isAnalyzing"
            class="px-3.5 py-2 rounded-xl bg-violet-500/20 hover:bg-violet-500/30 border border-violet-400/40 text-xs font-bold text-violet-200 min-h-[40px] active:scale-95 transition disabled:opacity-50"
            title="Diesen Eintrag (inkl. bearbeitetem Text) erneut mit Gemini analysieren"
          >
            {{ isAnalyzing ? '⏳ Analysiere…' : '✨ Neu analysieren' }}
          </button>
          <button
            type="button"
            @click="isEditingExisting = true"
            class="px-3.5 py-2 rounded-xl bg-sky-500/20 hover:bg-sky-500/30 border border-sky-400/40 text-xs font-bold text-sky-100 min-h-[40px] active:scale-95 transition"
          >
            ✏️ Eintrag bearbeiten
          </button>
        </div>
      </div>
    </div>

    <!-- Hero Capture State (when no draft and not editing) -->
    <div v-if="!draft && !isEditingExisting" class="glass-card rounded-3xl p-5 sm:p-10 flex flex-col items-center justify-center space-y-5 relative overflow-hidden">
      <!-- Analyzing / Uploading Overlay -->
      <div v-if="isAnalyzing || isUploadingAudio" class="absolute inset-0 bg-gray-950/90 backdrop-blur-sm z-20 flex flex-col items-center justify-center space-y-4">
        <div class="w-14 h-14 rounded-full border-4 border-sky-500/20 border-t-sky-400 animate-spin"></div>
        <span class="text-sm font-bold text-white">{{ isUploadingAudio ? 'Speichere Audio…' : analyzeStage }}</span>
      </div>

      <AudioRecorder @audio-ready="handleAudioReady" :disabled="isAnalyzing || isUploadingAudio" />

      <button
        type="button"
        @click="showTextInput = !showTextInput"
        class="text-xs font-semibold text-gray-400 hover:text-white underline underline-offset-4 py-2 px-3 min-h-[40px]"
      >
        {{ showTextInput ? 'Textfeld ausblenden' : '✍️ lieber tippen' }}
      </button>

      <div v-if="showTextInput" class="w-full space-y-3 pt-1">
        <textarea
          v-model="textInput"
          rows="4"
          placeholder="Erzähl einfach drauf los – was lief gut, wen hast du getroffen, woran hast du gearbeitet?"
          class="w-full bg-gray-950 border border-gray-800 rounded-2xl p-4 text-sm text-white placeholder-gray-600 focus:outline-none focus:border-sky-500"
        ></textarea>
        <button
          @click="handleTextSubmit"
          :disabled="isAnalyzing || !textInput.trim()"
          class="w-full py-3 rounded-2xl bg-gradient-to-r from-sky-500 to-emerald-500 text-white font-bold text-sm disabled:opacity-50 min-h-[48px] active:scale-[0.99] transition"
        >
          {{ existingEntry ? '➕ Als Nachtrag einarbeiten' : '✨ Eintrag strukturieren' }}
        </button>
      </div>
    </div>

    <!-- Audio-Leitfaden: Was du ansprechen kannst (collapsed by default on mobile) -->
    <div v-if="!draft && !savedResult && !isEditingExisting" class="bg-gray-900/55 border border-gray-800/80 rounded-2xl p-4 space-y-3">
      <button
        type="button"
        @click="showAudioGuide = !showAudioGuide"
        class="w-full flex items-center justify-between gap-2 text-left min-h-[32px]"
      >
        <div class="flex items-center gap-2">
          <span class="text-sm">💡</span>
          <h2 class="text-xs font-bold uppercase tracking-wider text-gray-300">
            Was du im Audio ansprechen kannst
          </h2>
        </div>
        <span class="text-xs text-gray-400 font-semibold">
          {{ showAudioGuide ? '▾' : '▸' }}
        </span>
      </button>

      <div v-if="showAudioGuide" class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1">
        <div
          v-for="(item, idx) in audioGuidePoints"
          :key="item.title"
          class="flex items-start gap-2.5 p-2.5 rounded-xl bg-gray-950/70 border border-gray-800/70"
        >
          <span class="text-base leading-none mt-0.5 shrink-0">{{ item.icon }}</span>
          <div class="min-w-0">
            <p class="text-xs font-semibold text-gray-100">
              {{ idx + 1 }}. {{ item.title }}
            </p>
            <p class="text-[11px] text-gray-400 leading-snug mt-0.5">
              {{ item.hint }}
            </p>
          </div>
        </div>
      </div>
    </div>

    <!-- Today's openGym Workouts & Bodyweight -->
    <WorkoutCard
      v-if="!draft && !savedResult && !isEditingExisting && (workoutsToday.length || bodyweightToday)"
      :workouts="workoutsToday"
      :bodyweight="bodyweightToday"
      :entry-date="entryDate"
      :existing-wins="existingEntry?.wins || []"
      @win-pinned="checkExisting()"
    />

    <!-- Today's Done Kanban Tickets (Progress) -->
    <div v-if="!draft && !savedResult && !isEditingExisting && doneTasksToday.length" class="bg-emerald-500/10 border border-emerald-500/30 rounded-2xl p-4 space-y-2">
      <div class="flex items-center justify-between">
        <span class="text-xs font-bold uppercase tracking-wider text-emerald-300">
          ✅ Heute erledigte Tickets ({{ doneTasksToday.length }})
        </span>
        <router-link to="/kanban" class="text-[11px] text-emerald-300 hover:underline">
          Zum Board →
        </router-link>
      </div>
      <div class="flex flex-wrap gap-2">
        <div
          v-for="t in doneTasksToday"
          :key="t.id"
          class="flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-gray-950/80 border border-emerald-500/25 text-xs"
        >
          <span
            v-if="t.label_name"
            class="px-1.5 py-0.5 rounded text-[10px] font-bold text-gray-950"
            :style="{ backgroundColor: t.label_color }"
          >
            {{ t.label_name }}
          </span>
          <span class="text-gray-200">{{ t.title }}</span>
        </div>
      </div>
      <p class="text-[11px] text-emerald-200/75">
        Werden automatisch beim Tagesrating & Progress mitberücksichtigt.
      </p>
    </div>

    <!-- Error / Warning -->
    <div v-if="errorMsg" class="p-3.5 rounded-2xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
      {{ errorMsg }}
    </div>
    <div v-if="warningMsg" class="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200">
      ℹ️ {{ warningMsg }}
    </div>

    <!-- Saved Confirmation -->
    <div v-if="savedResult" class="p-6 rounded-3xl bg-emerald-500/10 border border-emerald-500/30 space-y-4 text-center sheet-up">
      <div class="text-3xl">🎉</div>
      <h2 class="text-lg font-extrabold text-white">Tag gespeichert!</h2>
      <p class="text-sm text-emerald-300 font-semibold">🔥 Tagebuch-Streak: {{ savedResult.streak_days }} Tage</p>

      <!-- Milestone Suggestions -->
      <div v-if="savedResult.milestone_candidates?.length" class="space-y-2 pt-2 text-left">
        <p class="text-xs font-bold uppercase tracking-wider text-amber-300">Meilenstein erreicht – anpinnen?</p>
        <div
          v-for="m in savedResult.milestone_candidates"
          :key="m.title"
          class="p-3 rounded-xl bg-amber-400/10 border border-amber-400/30 flex items-center justify-between gap-3"
        >
          <div class="text-xs">
            <span class="font-bold text-white">{{ m.emoji }} {{ m.title }}</span>
            <p class="text-gray-400">{{ m.description }}</p>
          </div>
          <button @click="pinMilestone(m)" class="px-3 py-2 rounded-xl bg-amber-400 text-gray-950 font-bold text-xs shrink-0 min-h-[40px]">
            📌 Anpinnen
          </button>
        </div>
      </div>

      <div class="flex flex-wrap justify-center gap-2.5 pt-2">
        <button
          v-if="existingEntry"
          type="button"
          @click="savedResult = null; isEditingExisting = true"
          class="px-4 py-2.5 rounded-xl bg-sky-500/20 border border-sky-400/40 text-xs font-bold text-sky-200 min-h-[44px]"
        >
          ✏️ Eintrag bearbeiten
        </button>
        <router-link to="/calendar" class="px-4 py-2.5 rounded-xl bg-gray-900 border border-gray-700 text-xs font-semibold text-white min-h-[44px] flex items-center">
          📅 Im Kalender ansehen
        </router-link>
        <router-link v-if="savedResult.created_win_ids?.length" to="/wins" class="px-4 py-2.5 rounded-xl bg-amber-400/20 border border-amber-400/40 text-xs font-semibold text-amber-200 min-h-[44px] flex items-center">
          📌 Zur Pinnwand
        </router-link>
        <router-link v-if="savedResult.created_goal_ids?.length" to="/goals" class="px-4 py-2.5 rounded-xl bg-indigo-500/20 border border-indigo-500/40 text-xs font-semibold text-indigo-200 min-h-[44px] flex items-center">
          🎯 Zu den Zielen ({{ savedResult.created_goal_ids.length }} neu)
        </router-link>
      </div>
    </div>

    <!-- Draft Review & Follow-up Card -->
    <div v-if="draft" class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-6 space-y-6 relative sheet-up">
      <div v-if="isAnalyzing" class="absolute inset-0 bg-gray-950/85 backdrop-blur-sm z-20 rounded-3xl flex flex-col items-center justify-center space-y-3">
        <div class="w-10 h-10 rounded-full border-4 border-sky-500/20 border-t-sky-400 animate-spin"></div>
        <span class="text-xs font-bold text-white">{{ analyzeStage }}</span>
      </div>

      <!-- Title & Prose/Original Switch -->
      <div class="space-y-3">
        <input
          v-model="draft.title"
          class="w-full bg-transparent text-lg font-extrabold text-white border-b border-gray-800 pb-2 focus:outline-none focus:border-sky-500"
          placeholder="Tagestitel…"
        />

        <div class="flex items-center justify-between">
          <div class="inline-flex rounded-xl bg-gray-950 p-1 border border-gray-800 text-xs">
            <button
              @click="proseView = 'prose'"
              class="px-3 py-1.5 rounded-lg font-semibold transition"
              :class="proseView === 'prose' ? 'bg-sky-500/20 text-sky-300' : 'text-gray-400'"
            >
              ✨ Prosa
            </button>
            <button
              @click="proseView = 'transcript'"
              class="px-3 py-1.5 rounded-lg font-semibold transition"
              :class="proseView === 'transcript' ? 'bg-gray-800 text-white' : 'text-gray-400'"
            >
              🎙️ Original
            </button>
          </div>
          <span class="text-[11px] text-gray-500">Direkt bearbeitbar</span>
        </div>

        <textarea
          v-if="proseView === 'prose'"
          v-model="draft.prose"
          rows="5"
          class="w-full bg-gray-950 border border-gray-800 rounded-2xl p-3.5 text-sm text-gray-100 leading-relaxed focus:outline-none focus:border-sky-500"
        ></textarea>
        <textarea
          v-else
          v-model="draft.transcript"
          rows="5"
          class="w-full bg-gray-950 border border-gray-800 rounded-2xl p-3.5 text-sm text-gray-300 leading-relaxed focus:outline-none focus:border-sky-500"
        ></textarea>
      </div>

      <!-- Follow-up Bubble -->
      <div v-if="draft.followup_questions?.length" class="p-4 rounded-2xl bg-indigo-500/10 border border-indigo-500/30 space-y-3">
        <div class="flex items-start justify-between gap-2">
          <p class="text-xs font-semibold text-indigo-200 leading-relaxed">
            💬 {{ draft.followup_questions[0] }}
          </p>
          <button @click="skipFollowup" class="text-[11px] text-gray-400 hover:text-white shrink-0 py-1 px-2">Überspringen</button>
        </div>

        <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
          <input
            v-model="followupAnswer"
            @keyup.enter="followupAnswer.trim() && sendFollowup({ text: followupAnswer.trim() })"
            placeholder="Kurz antworten…"
            class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3 py-2.5 text-xs text-white focus:outline-none focus:border-indigo-400 min-h-[44px]"
          />
          <div class="flex items-center gap-2">
            <AudioRecorder compact :disabled="isFollowupSending" @audio-ready="(a) => sendFollowup(a)" />
            <button
              @click="sendFollowup({ text: followupAnswer.trim() })"
              :disabled="isFollowupSending || !followupAnswer.trim()"
              class="flex-1 sm:flex-none px-4 py-2.5 rounded-xl bg-indigo-500 text-white text-xs font-bold min-h-[44px] disabled:opacity-50"
            >
              {{ isFollowupSending ? '…' : 'Senden' }}
            </button>
          </div>
        </div>
      </div>

      <!-- Mood / Energy / Sleep -->
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-4 bg-gray-950 p-4 rounded-2xl border border-gray-800/80">
        <div>
          <div class="flex justify-between text-xs mb-2">
            <span class="text-gray-400 font-semibold">Stimmung</span>
            <span class="font-mono font-bold text-sky-400 tabular-nums">{{ draft.mood }}/10</span>
          </div>
          <input type="range" v-model.number="draft.mood" min="1" max="10" class="w-full text-sky-500" />
        </div>
        <div>
          <div class="flex justify-between text-xs mb-2">
            <span class="text-gray-400 font-semibold">Energie</span>
            <span class="font-mono font-bold text-emerald-400 tabular-nums">{{ draft.energy }}/10</span>
          </div>
          <input type="range" v-model.number="draft.energy" min="1" max="10" class="w-full text-emerald-500" />
        </div>
        <div>
          <div class="flex justify-between text-xs mb-2">
            <span class="text-gray-400 font-semibold">Schlaf</span>
            <span class="font-mono font-bold text-indigo-400 tabular-nums">{{ draft.sleep_hours ?? '--' }} h</span>
          </div>
          <input type="range" v-model.number="draft.sleep_hours" min="3" max="12" step="0.5" class="w-full text-indigo-500" />
        </div>
      </div>

      <!-- Goals Chips (Touch Steppers) -->
      <div class="space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-bold uppercase tracking-wider text-gray-400">🎯 Erkannte Ziele</span>
          <select
            v-if="availableToAddGoals.length"
            @change="(e) => { addGoalChip(e.target.value); e.target.value = '' }"
            class="bg-gray-950 border border-gray-800 rounded-xl px-2.5 py-1.5 text-xs text-gray-300 min-h-[38px]"
          >
            <option value="">+ Ziel hinzufügen</option>
            <option v-for="g in availableToAddGoals" :key="g.goal_id" :value="g.goal_id">
              {{ g.emoji }} {{ g.title }}
            </option>
          </select>
        </div>

        <div class="flex flex-wrap gap-2">
          <div
            v-for="(gl, idx) in draft.goal_logs"
            :key="gl.goal_id"
            class="flex items-center gap-2 px-3 py-2 rounded-2xl bg-gray-950 border border-gray-800 text-xs"
          >
            <span class="font-semibold text-gray-200">{{ resolveGoalLabel(gl.goal_id) }}</span>
            <div class="flex items-center gap-1">
              <button
                type="button"
                @click="stepDraftGoal(gl, resolveGoalKind(gl.goal_id) === 'count' ? -1 : -0.5)"
                class="w-7 h-7 rounded-lg bg-gray-900 border border-gray-800 text-gray-200 font-bold"
              >−</button>
              <span class="min-w-[36px] text-center font-mono text-sky-300 font-bold tabular-nums">
                {{ resolveGoalKind(gl.goal_id) === 'hours' ? `${gl.hours ?? 0}h` : `${gl.count ?? 1}×` }}
              </span>
              <button
                type="button"
                @click="stepDraftGoal(gl, resolveGoalKind(gl.goal_id) === 'count' ? 1 : 0.5)"
                class="w-7 h-7 rounded-lg bg-gray-900 border border-gray-800 text-gray-200 font-bold"
              >+</button>
            </div>
            <button @click="removeGoalLog(idx)" class="text-gray-500 hover:text-rose-400 ml-1 w-6 h-6">✕</button>
          </div>
          <span v-if="!draft.goal_logs?.length" class="text-xs text-gray-500">Keine Ziele zugeordnet.</span>
        </div>
      </div>

      <!-- People Chips -->
      <div class="space-y-2">
        <span class="text-xs font-bold uppercase tracking-wider text-gray-400 block">👥 Menschen</span>
        <div class="flex flex-wrap gap-2">
          <div
            v-for="(p, idx) in draft.people"
            :key="idx"
            class="flex items-center gap-2 px-3 py-2 rounded-2xl bg-gray-950 border text-xs"
            :class="p.matched_person_id ? 'border-gray-800' : 'border-pink-500/40 bg-pink-500/5'"
          >
            <span class="font-semibold text-white">
              {{ p.matched_person_id ? '' : '🆕 ' }}{{ p.name }}
            </span>
            <select
              v-if="!p.matched_person_id"
              v-model="p.suggested_circle"
              class="bg-gray-900 border border-gray-700 rounded-lg px-2 py-1 text-[11px] text-gray-300"
            >
              <option>Partner·in</option>
              <option>Familie</option>
              <option>Enge Freunde</option>
              <option>Freunde</option>
              <option>Kolleg·innen</option>
            </select>
            <button @click="removePerson(idx)" class="text-gray-500 hover:text-rose-400 w-6 h-6">✕</button>
          </div>
          <span v-if="!draft.people?.length" class="text-xs text-gray-500">Niemand explizit erwähnt.</span>
        </div>

        <div v-if="draft.person_connections?.length" class="pt-1.5 space-y-1.5">
          <span class="text-[11px] font-semibold text-violet-300 block">🔗 Erkannte Verbindungen</span>
          <div class="flex flex-wrap gap-1.5">
            <div
              v-for="(c, cidx) in draft.person_connections"
              :key="cidx"
              class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-violet-500/15 border border-violet-500/35 text-[11px] text-violet-200"
            >
              <span class="font-bold">{{ c.person_a }} ↔ {{ c.person_b }}</span>
              <span v-if="c.context" class="text-violet-300/80">({{ c.context }})</span>
              <button type="button" @click="draft.person_connections.splice(cidx, 1)" class="text-violet-300/70 hover:text-white ml-0.5">✕</button>
            </div>
          </div>
        </div>
      </div>

      <!-- New Goal Suggestions -->
      <div v-if="draft.new_goal_suggestions?.length" class="space-y-2.5">
        <span class="text-xs font-bold uppercase tracking-wider text-indigo-300 block">🎯 Neues Ziel anlegen?</span>
        <div class="space-y-2">
          <div
            v-for="(ng, idx) in draft.new_goal_suggestions"
            :key="idx"
            class="p-3.5 rounded-2xl border transition space-y-2"
            :class="acceptedNewGoalIdx[idx] ? 'bg-indigo-500/10 border-indigo-500/40' : 'bg-gray-950 border-gray-800 opacity-60'"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-2 flex-1 min-w-0">
                <input v-model="ng.emoji" class="w-10 bg-gray-900 border border-gray-800 rounded-lg px-1.5 py-1.5 text-center text-sm shrink-0" />
                <input v-model="ng.title" placeholder="Zieltitel…" class="flex-1 min-w-0 bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-1.5 text-xs font-bold text-white" />
              </div>
              <button
                type="button"
                @click="acceptedNewGoalIdx[idx] = !acceptedNewGoalIdx[idx]"
                class="px-3 py-1.5 rounded-lg text-xs font-bold shrink-0 min-h-[36px]"
                :class="acceptedNewGoalIdx[idx] ? 'bg-indigo-500 text-white' : 'bg-gray-800 text-gray-300'"
              >
                {{ acceptedNewGoalIdx[idx] ? '🎯 Ja' : 'Nein' }}
              </button>
            </div>
            <div v-if="acceptedNewGoalIdx[idx]" class="grid grid-cols-3 gap-2 text-xs">
              <input type="number" step="0.5" min="0.5" v-model.number="ng.target_per_week" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-white font-mono" />
              <select v-model="ng.kind" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-gray-200">
                <option value="count">× / Woche</option>
                <option value="hours">h / Woche</option>
              </select>
              <select v-model="ng.category" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-gray-200">
                <option>Sport</option><option>Karriere</option><option>Uni</option><option>Sozial</option><option>Projekt</option><option>Gesundheit</option><option>Persönlich</option>
              </select>
            </div>
          </div>
        </div>
      </div>

      <!-- Proposed Kanban Todo Actions -->
      <div v-if="draft.kanban_actions?.length" class="space-y-2.5">
        <span class="text-xs font-bold uppercase tracking-wider text-violet-300">🗂️ Erkannte Todos & Status-Updates</span>
        <div class="space-y-2">
          <div
            v-for="(ka, idx) in draft.kanban_actions"
            :key="idx"
            class="p-3 rounded-2xl border transition flex flex-col sm:flex-row sm:items-center justify-between gap-2"
            :class="acceptedKanbanIdx[idx] ? 'bg-violet-500/10 border-violet-500/40' : 'bg-gray-950 border-gray-800 opacity-60'"
          >
            <div class="flex items-center gap-2 flex-1 min-w-0">
              <input v-model="ka.title" placeholder="Todo-Titel…" class="flex-1 min-w-0 bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-1.5 text-xs font-bold text-white" />
              <select v-model="ka.status" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1.5 text-xs text-gray-200 shrink-0">
                <option value="todo">📋 Todo</option>
                <option value="in_progress">⚡ Progress</option>
                <option value="done">✅ Done</option>
              </select>
            </div>
            <button
              type="button"
              @click="acceptedKanbanIdx[idx] = !acceptedKanbanIdx[idx]"
              class="px-3 py-1.5 rounded-lg text-xs font-bold shrink-0 min-h-[36px]"
              :class="acceptedKanbanIdx[idx] ? 'bg-violet-500 text-white' : 'bg-gray-800 text-gray-300'"
            >
              {{ acceptedKanbanIdx[idx] ? '🗂️ Übernehmen' : 'Ignorieren' }}
            </button>
          </div>
        </div>
      </div>

      <!-- Win Candidates -->
      <div class="space-y-2.5">
        <div class="flex items-center justify-between">
          <span class="text-xs font-bold uppercase tracking-wider text-amber-300">📌 An die Pinnwand?</span>
          <button
            type="button"
            @click="addManualWinCandidate"
            class="px-3 py-1.5 rounded-xl bg-amber-400/15 border border-amber-400/30 text-amber-200 text-[11px] font-semibold hover:bg-amber-400/25 min-h-[36px]"
          >
            + Win hinzufügen
          </button>
        </div>
        <div v-if="draft.win_candidates?.length" class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div
            v-for="(w, idx) in draft.win_candidates"
            :key="idx"
            class="p-3.5 rounded-2xl border transition space-y-2"
            :class="acceptedWinIdx[idx] ? 'bg-amber-400/10 border-amber-400/40' : 'bg-gray-950 border-gray-800 opacity-60'"
          >
            <div class="flex items-start justify-between gap-2">
              <div class="flex-1 space-y-1.5 text-xs min-w-0">
                <div class="flex items-center gap-1.5">
                  <input v-model="w.emoji" class="w-9 bg-gray-900/80 border border-gray-800 rounded-lg px-1 py-1 text-center shrink-0" />
                  <input v-model="w.title" placeholder="Win-Titel…" class="flex-1 min-w-0 bg-gray-900/80 border border-gray-800 rounded-lg px-2 py-1 font-bold text-white" />
                </div>
                <input v-model="w.quote" placeholder="Kurzes Zitat / Gefühl (optional)" class="w-full bg-gray-900/60 border border-gray-800 rounded-lg px-2 py-1 text-[11px] text-amber-200" />
              </div>
              <button
                type="button"
                @click="acceptedWinIdx[idx] = !acceptedWinIdx[idx]"
                class="px-3 py-1.5 rounded-lg text-xs font-bold shrink-0 min-h-[36px]"
                :class="acceptedWinIdx[idx] ? 'bg-amber-400 text-gray-950' : 'bg-gray-800 text-gray-300'"
              >
                {{ acceptedWinIdx[idx] ? '📌 Ja' : 'Nein' }}
              </button>
            </div>
            <label v-if="acceptedWinIdx[idx]" class="inline-flex items-center gap-1.5 text-[11px] text-amber-200 cursor-pointer py-1">
              📷 {{ winPhotoFiles[idx] ? winPhotoFiles[idx].name : 'Foto anhängen' }}
              <input type="file" accept="image/*" @change="(e) => onWinPhotoPick(idx, e)" class="hidden" />
            </label>
          </div>
        </div>
        <p v-else class="text-xs text-gray-500">Kein Win automatisch erkannt – du kannst oben jederzeit selbst einen hinzufügen.</p>
      </div>

      <!-- Confirm Actions -->
      <div class="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-gray-800">
        <div class="flex items-center gap-2">
          <button
            type="button"
            @click="draft = null"
            class="px-4 py-3 rounded-2xl bg-gray-950 border border-gray-800 text-xs font-semibold text-gray-400 hover:text-white min-h-[46px]"
          >
            {{ hasPendingReview ? 'Später' : 'Verwerfen' }}
          </button>
          <button
            v-if="hasPendingReview"
            type="button"
            @click="dismissPendingReview"
            class="px-3.5 py-3 rounded-2xl bg-gray-950 border border-gray-800 text-xs font-semibold text-gray-300 hover:text-white min-h-[46px]"
          >
            Ohne Wins abschließen
          </button>
        </div>
        <button
          type="button"
          @click="confirmEntry"
          class="flex-1 sm:flex-none px-6 py-3 rounded-2xl bg-gradient-to-r from-sky-500 to-emerald-500 text-white font-bold text-sm shadow-lg min-h-[46px] active:scale-[0.99] transition"
        >
          {{ hasPendingReview ? '✅ Wins & Änderungen speichern' : '✅ Tag speichern' }}
        </button>
      </div>
    </div>
  </div>
</template>
