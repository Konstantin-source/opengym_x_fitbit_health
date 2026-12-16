<script setup>
import { ref, computed, onMounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AudioRecorder from '../components/AudioRecorder.vue'

const route = useRoute()
const router = useRouter()

const labels = ref([])
const cards = ref([])
const boardToday = ref(new Date().toISOString().slice(0, 10))
const doneTodayCount = ref(0)
const doneTodayHours = ref(0)
const archivedDoneCount = ref(0)
const selectedLabelId = ref(null)
const activeMobileCol = ref('todo')
const archiveSearch = ref('')
const isLoading = ref(true)
const toastMsg = ref('')
const errorMsg = ref('')

// Time / duration presets (default: 1h + two other quick options, customizable)
const durationOptions = ref([0.5, 1, 2.5])
const defaultDurationHours = ref(1)
const showDurationSettings = ref(false)
const editDurationOptions = ref([0.5, 1, 2.5])
const editDefaultDurationIdx = ref(1)
const savingDurationSettings = ref(false)
const quickDurationCardId = ref(null)
const quickCustomDuration = ref('')

// New card inline composer (also used for cancel-safe "Next Step" after Done)
const addingInCol = ref(null)
const newCardTitle = ref('')
const newCardLabelId = ref(null)
const newCardDuration = ref(1)
const nextStepSourceCard = ref(null)
const newCardInputRef = ref(null)

// Inline card editing
const editingCardId = ref(null)
const editTitle = ref('')
const editDesc = ref('')
const editLabelId = ref(null)
const editDuration = ref(1)
const editInputRef = ref(null)

// Category / Label management
const showNewLabel = ref(false)
const newLabelName = ref('')
const newLabelColor = ref('#38bdf8')
const editingLabelId = ref(null)
const editLabelName = ref('')
const editLabelColor = ref('#38bdf8')
const labelPalette = ['#eab308', '#10b981', '#ec4899', '#3b82f6', '#a855f7', '#f97316', '#f59e0b', '#ef4444', '#38bdf8', '#14b8a6']

// Voice & Text Todo Assistant
const assistantText = ref('')
const isAnalyzing = ref(false)
const isApplying = ref(false)
const assistantError = ref('')
const assistantWarning = ref('')
const proposedResult = ref(null)

async function runTodoAssistant({ text = null, blob = null, duration = 0, mime = 'audio/webm' }) {
  isAnalyzing.value = true
  assistantError.value = ''
  assistantWarning.value = ''
  try {
    const fd = new FormData()
    if (blob) {
      const ext = mime && mime.includes('mp4') ? 'm4a' : 'webm'
      fd.append('audio_file', blob, `todos_cmd.${ext}`)
      fd.append('audio_seconds', String(duration || 0))
    }
    if (text) {
      fd.append('text', text)
    }
    const res = await fetch('/api/kanban/assistant', { method: 'POST', body: fd })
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
        duration_hours: a.duration_hours ?? (a.action === 'create' ? defaultDurationHours.value : null),
        selected: true,
      })),
    }
    assistantText.value = ''
  } catch (err) {
    assistantError.value = err.message || 'Konnte Eingabe nicht analysieren.'
  } finally {
    isAnalyzing.value = false
  }
}

async function submitTodoAssistantText() {
  if (!assistantText.value.trim()) return
  await runTodoAssistant({ text: assistantText.value.trim() })
}

async function applyProposedTodos() {
  if (!proposedResult.value) return
  const chosen = proposedResult.value.actions
    .filter((a) => a.selected)
    .map((a) => ({
      action: a.action,
      card_id: a.card_id || null,
      title: (a.title || '').trim(),
      description: a.description || '',
      status: a.status || 'todo',
      label_id: a.label_id ?? null,
      duration_hours: a.duration_hours != null ? Number(a.duration_hours) : null,
      reason: a.reason || '',
    }))
  if (!chosen.length) return

  isApplying.value = true
  assistantError.value = ''
  try {
    const res = await fetch('/api/kanban/apply-actions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ actions: chosen }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Änderungen konnten nicht gespeichert werden.')
    }
    const result = await res.json()
    const parts = []
    if (result.created) parts.push(`${result.created} neu`)
    if (result.moved) parts.push(`${result.moved} verschoben`)
    if (result.updated) parts.push(`${result.updated} geändert`)
    if (result.deleted) parts.push(`${result.deleted} gelöscht`)
    showToast(`✓ Todos aktualisiert (${parts.join(', ') || 'erledigt'}).`)
    proposedResult.value = null
    await fetchBoard()
  } catch (err) {
    assistantError.value = err.message || 'Speichern fehlgeschlagen.'
  } finally {
    isApplying.value = false
  }
}

// Drag & Drop state (vertical reorder + cross-column exact slot)
const draggingCardId = ref(null)
const dragOverCol = ref(null)
const dragOverCardId = ref(null)
const dragOverPlacement = ref('after') // 'before' | 'after'
let justDragged = false

const columns = [
  { key: 'todo', title: 'Todo', icon: '📋', subtitle: 'Offen', accent: 'border-sky-500/30', badge: 'bg-sky-500/15 text-sky-300', tabActive: 'bg-sky-500/20 text-sky-200 border-sky-500/40' },
  { key: 'in_progress', title: 'Progress', icon: '⚡', subtitle: 'In Arbeit', accent: 'border-amber-500/30', badge: 'bg-amber-500/15 text-amber-300', tabActive: 'bg-amber-500/20 text-amber-200 border-amber-500/40' },
  { key: 'done', title: 'Done', icon: '✅', subtitle: 'Heute erledigt', accent: 'border-emerald-500/30', badge: 'bg-emerald-500/15 text-emerald-300', tabActive: 'bg-emerald-500/20 text-emerald-200 border-emerald-500/40' },
]

const showArchive = computed(() => route.query.view === 'archive')

function setArchiveView(enabled) {
  editingCardId.value = null
  if (enabled) {
    router.push({ path: '/kanban', query: { ...route.query, view: 'archive' } })
  } else {
    const q = { ...route.query }
    delete q.view
    router.replace({ path: '/kanban', query: q })
  }
}

function showToast(msg) {
  toastMsg.value = msg
  setTimeout(() => {
    if (toastMsg.value === msg) toastMsg.value = ''
  }, 4500)
}

function formatGermanDate(isoStr) {
  if (!isoStr) return 'Ohne Datum'
  try {
    const d = new Date(`${isoStr}T12:00:00`)
    return d.toLocaleDateString('de-DE', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric' })
  } catch {
    return isoStr
  }
}

function formatDuration(hours) {
  const num = Number(hours)
  if (!Number.isFinite(num) || num <= 0) return `${String(defaultDurationHours.value).replace('.', ',')} h`
  const rounded = Math.round(num * 100) / 100
  return `${String(rounded).replace('.', ',')} h`
}

function durationBadgeClass(hours) {
  const num = Number(hours) || 1
  if (num < 1) return 'bg-emerald-500/15 border-emerald-500/30 text-emerald-300'
  if (num > 1.5) return 'bg-violet-500/15 border-violet-500/35 text-violet-200'
  return 'bg-sky-500/15 border-sky-500/30 text-sky-200'
}

function totalHoursForCol(colKey) {
  const sum = cardsForCol(colKey).reduce((acc, c) => acc + (Number(c.duration_hours) || defaultDurationHours.value), 0)
  return Math.round(sum * 100) / 100
}

function openDurationSettings() {
  showDurationSettings.value = !showDurationSettings.value
  if (showDurationSettings.value) {
    showNewLabel.value = false
    const opts = [...durationOptions.value]
    while (opts.length < 3) opts.push(1)
    editDurationOptions.value = opts.slice(0, 3)
    const defIdx = editDurationOptions.value.findIndex((v) => Math.abs(v - defaultDurationHours.value) < 0.001)
    editDefaultDurationIdx.value = defIdx >= 0 ? defIdx : 1
  }
}

async function saveDurationSettings() {
  const cleaned = editDurationOptions.value.map((v) => {
    const n = Number(String(v).replace(',', '.'))
    return Number.isFinite(n) && n > 0 ? Math.round(Math.max(0.25, Math.min(24, n)) * 100) / 100 : null
  })
  if (cleaned.some((v) => v === null)) {
    errorMsg.value = 'Bitte gültige Stundenzahlen (z. B. 0,5 / 1 / 2,5) eingeben.'
    return
  }
  const unique = [...new Set(cleaned)]
  if (unique.length < 2) {
    errorMsg.value = 'Bitte mindestens zwei unterschiedliche Zeit-Optionen angeben.'
    return
  }
  const chosenDefault = cleaned[editDefaultDurationIdx.value] ?? cleaned[1] ?? cleaned[0]
  savingDurationSettings.value = true
  errorMsg.value = ''
  try {
    const res = await fetch('/api/kanban/settings', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        default_duration_hours: chosenDefault,
        duration_options: unique,
      }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Zeit-Optionen konnten nicht gespeichert werden.')
    }
    const data = await res.json()
    durationOptions.value = data.duration_options || [0.5, 1, 2.5]
    defaultDurationHours.value = data.default_duration_hours || 1
    showDurationSettings.value = false
    showToast(`⏱️ Zeit-Optionen gespeichert (Standard: ${formatDuration(defaultDurationHours.value)}).`)
  } catch (e) {
    errorMsg.value = e.message
  } finally {
    savingDurationSettings.value = false
  }
}

function resetDurationSettingsForm() {
  editDurationOptions.value = [0.5, 1, 2.5]
  editDefaultDurationIdx.value = 1
}

function toggleQuickDuration(card) {
  if (quickDurationCardId.value === card.id) {
    quickDurationCardId.value = null
    return
  }
  quickDurationCardId.value = card.id
  quickCustomDuration.value = String(card.duration_hours ?? defaultDurationHours.value)
}

async function setCardDuration(card, hours) {
  const num = Number(String(hours).replace(',', '.'))
  if (!Number.isFinite(num) || num <= 0) return
  const clamped = Math.round(Math.max(0.25, Math.min(24, num)) * 100) / 100
  quickDurationCardId.value = null
  // Optimistic update
  cards.value = cards.value.map((c) => (c.id === card.id ? { ...c, duration_hours: clamped } : c))
  const res = await fetch(`/api/kanban/cards/${card.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ duration_hours: clamped }),
  })
  if (res.ok) {
    await fetchBoard()
  }
}

async function fetchBoard() {
  isLoading.value = true
  errorMsg.value = ''
  try {
    const res = await fetch('/api/kanban/board')
    if (!res.ok) throw new Error('Board konnte nicht geladen werden.')
    const data = await res.json()
    boardToday.value = data.today || new Date().toISOString().slice(0, 10)
    labels.value = data.labels || []
    cards.value = data.cards || []
    doneTodayCount.value = data.done_today_count || 0
    doneTodayHours.value = data.done_today_hours ?? cards.value
      .filter((c) => c.status === 'done' && c.done_date === boardToday.value)
      .reduce((acc, c) => acc + (Number(c.duration_hours) || 1), 0)
    archivedDoneCount.value = data.archived_done_count ?? cards.value.filter((c) => c.status === 'done' && c.done_date !== boardToday.value).length
    if (data.duration_settings) {
      if (Array.isArray(data.duration_settings.duration_options) && data.duration_settings.duration_options.length) {
        durationOptions.value = data.duration_settings.duration_options
      }
      if (data.duration_settings.default_duration_hours) {
        defaultDurationHours.value = data.duration_settings.default_duration_hours
      }
    }
    if (!newCardLabelId.value && labels.value.length) {
      newCardLabelId.value = labels.value[0].id
    }
  } catch (e) {
    errorMsg.value = e.message
  } finally {
    isLoading.value = false
  }
}

function rawCardsForBoardCol(colKey) {
  return cards.value
    .filter((c) => {
      if (c.status !== colKey) return false
      if (colKey === 'done') return c.done_date === boardToday.value
      return true
    })
    .sort((a, b) => a.position - b.position || a.id - b.id)
}

function cardsForCol(colKey) {
  return rawCardsForBoardCol(colKey).filter(
    (c) => selectedLabelId.value === null || c.label_id === selectedLabelId.value
  )
}

const activeBoardCardsCount = computed(() =>
  cards.value.filter((c) => c.status !== 'done' || c.done_date === boardToday.value).length
)

const archivedCards = computed(() => {
  const q = archiveSearch.value.trim().toLowerCase()
  return cards.value
    .filter((c) => {
      if (c.status !== 'done' || c.done_date === boardToday.value) return false
      if (selectedLabelId.value !== null && c.label_id !== selectedLabelId.value) return false
      if (q && !`${c.title} ${c.description || ''} ${c.label_name || ''}`.toLowerCase().includes(q)) return false
      return true
    })
    .sort((a, b) => {
      const da = a.done_date || ''
      const db = b.done_date || ''
      if (da !== db) return db.localeCompare(da)
      return (b.id || 0) - (a.id || 0)
    })
})

const groupedArchive = computed(() => {
  const groups = []
  const byDate = {}
  for (const c of archivedCards.value) {
    const key = c.done_date || 'ohne_datum'
    if (!byDate[key]) {
      byDate[key] = { key, label: formatGermanDate(c.done_date), items: [] }
      groups.push(byDate[key])
    }
    byDate[key].items.push(c)
  }
  return groups
})

async function focusNewCardInput() {
  await nextTick()
  const el = Array.isArray(newCardInputRef.value) ? newCardInputRef.value[0] : newCardInputRef.value
  if (el) {
    el.focus()
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }
}

async function openAddCard(colKey, sourceCard = null) {
  editingCardId.value = null
  quickDurationCardId.value = null
  addingInCol.value = colKey
  newCardTitle.value = ''
  nextStepSourceCard.value = sourceCard
  newCardLabelId.value = sourceCard ? sourceCard.label_id : (selectedLabelId.value ?? (labels.value[0]?.id || null))
  newCardDuration.value = sourceCard?.duration_hours ?? defaultDurationHours.value
  if (sourceCard) {
    activeMobileCol.value = colKey
  }
  await focusNewCardInput()
}

function cancelAddCard() {
  addingInCol.value = null
  newCardTitle.value = ''
  newCardDuration.value = defaultDurationHours.value
  nextStepSourceCard.value = null
}

async function createCard(colKey) {
  const title = newCardTitle.value.trim()
  if (!title) return
  const parsedDuration = Number(String(newCardDuration.value).replace(',', '.'))
  const durationHours = Number.isFinite(parsedDuration) && parsedDuration > 0
    ? Math.round(Math.max(0.25, Math.min(24, parsedDuration)) * 100) / 100
    : defaultDurationHours.value
  const res = await fetch('/api/kanban/cards', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      title,
      status: colKey,
      label_id: newCardLabelId.value,
      duration_hours: durationHours,
      cloned_from_id: nextStepSourceCard.value?.id || null,
    }),
  })
  if (res.ok) {
    cancelAddCard()
    await fetchBoard()
  }
}

function onCardClick(card) {
  if (justDragged || editingCardId.value === card.id) return
  quickDurationCardId.value = null
  startEditCard(card)
}

async function startEditCard(card) {
  cancelAddCard()
  quickDurationCardId.value = null
  editingCardId.value = card.id
  editTitle.value = card.title
  editDesc.value = card.description || ''
  editLabelId.value = card.label_id
  editDuration.value = card.duration_hours ?? defaultDurationHours.value
  await nextTick()
  const el = Array.isArray(editInputRef.value) ? editInputRef.value[0] : editInputRef.value
  if (el) {
    el.focus()
    el.select()
  }
}

async function saveEditCard(cardId) {
  const parsedDuration = Number(String(editDuration.value).replace(',', '.'))
  const durationHours = Number.isFinite(parsedDuration) && parsedDuration > 0
    ? Math.round(Math.max(0.25, Math.min(24, parsedDuration)) * 100) / 100
    : defaultDurationHours.value
  const res = await fetch(`/api/kanban/cards/${cardId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      title: editTitle.value.trim() || 'Ohne Titel',
      description: editDesc.value,
      label_id: editLabelId.value,
      duration_hours: durationHours,
    }),
  })
  if (res.ok) {
    editingCardId.value = null
    await fetchBoard()
  }
}

async function moveCard(card, targetStatus) {
  const prevStatus = card.status
  const res = await fetch(`/api/kanban/cards/${card.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status: targetStatus, auto_clone: false }),
  })
  if (res.ok) {
    await fetchBoard()
    if (targetStatus === 'done' && prevStatus !== 'done') {
      showToast(`✓ „${card.title}“ heute erledigt! Optional direkt den nächsten Schritt anlegen – oder abbrechen.`)
      await openAddCard('todo', card)
    }
  }
}

async function deleteCard(cardId) {
  const res = await fetch(`/api/kanban/cards/${cardId}`, { method: 'DELETE' })
  if (res.ok) {
    if (editingCardId.value === cardId) editingCardId.value = null
    await fetchBoard()
  }
}

async function createLabel() {
  const name = newLabelName.value.trim()
  if (!name) return
  const res = await fetch('/api/kanban/labels', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, color: newLabelColor.value }),
  })
  if (res.ok) {
    newLabelName.value = ''
    showToast(`🏷️ Kategorie „${name}“ angelegt.`)
    await fetchBoard()
  }
}

function startEditLabel(lbl) {
  editingLabelId.value = lbl.id
  editLabelName.value = lbl.name
  editLabelColor.value = lbl.color || '#38bdf8'
}

function cancelEditLabel() {
  editingLabelId.value = null
  editLabelName.value = ''
}

async function saveEditLabel(labelId) {
  const name = editLabelName.value.trim()
  if (!name) return
  const res = await fetch(`/api/kanban/labels/${labelId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, color: editLabelColor.value }),
  })
  if (res.ok) {
    editingLabelId.value = null
    showToast(`✓ Kategorie „${name}“ aktualisiert.`)
    await fetchBoard()
  }
}

async function deleteLabel(lbl) {
  const res = await fetch(`/api/kanban/labels/${lbl.id}`, { method: 'DELETE' })
  if (res.ok) {
    if (selectedLabelId.value === lbl.id) selectedLabelId.value = null
    if (newCardLabelId.value === lbl.id) newCardLabelId.value = null
    if (editLabelId.value === lbl.id) editLabelId.value = null
    if (editingLabelId.value === lbl.id) editingLabelId.value = null
    showToast(`🗑️ Kategorie „${lbl.name}“ gelöscht.`)
    await fetchBoard()
  }
}

// Drag & Drop handlers (exact vertical slot + cross-column)
function onDragStart(card, event) {
  if (editingCardId.value === card.id) {
    event.preventDefault()
    return
  }
  draggingCardId.value = card.id
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', String(card.id))
  }
}

function onDragEnd() {
  draggingCardId.value = null
  dragOverCol.value = null
  dragOverCardId.value = null
}

function onColDragOver(colKey) {
  dragOverCol.value = colKey
}

function onCardDragOver(colKey, targetCard, event) {
  if (!draggingCardId.value || draggingCardId.value === targetCard.id) return
  dragOverCol.value = colKey
  dragOverCardId.value = targetCard.id
  const rect = event.currentTarget.getBoundingClientRect()
  const midY = rect.top + rect.height / 2
  dragOverPlacement.value = event.clientY > midY ? 'after' : 'before'
}

async function persistColumnReorder(targetCol, draggedCard, targetCardId = null, placement = 'end') {
  const sourceCol = draggedCard.status
  const targetList = rawCardsForBoardCol(targetCol).filter((c) => c.id !== draggedCard.id)

  if (targetCardId !== null) {
    const idx = targetList.findIndex((c) => c.id === targetCardId)
    if (idx === -1) {
      targetList.push(draggedCard)
    } else {
      const insertAt = placement === 'after' ? idx + 1 : idx
      targetList.splice(insertAt, 0, draggedCard)
    }
  } else {
    targetList.push(draggedCard)
  }

  const updates = targetList.map((c, pos) => ({
    id: c.id,
    status: targetCol,
    position: pos,
  }))

  if (sourceCol !== targetCol) {
    const sourceList = rawCardsForBoardCol(sourceCol).filter((c) => c.id !== draggedCard.id)
    sourceList.forEach((c, pos) => {
      updates.push({ id: c.id, status: sourceCol, position: pos })
    })
  }

  // Optimistic local state update
  const posById = new Map(updates.map((u) => [u.id, u]))
  cards.value = cards.value.map((c) => {
    const upd = posById.get(c.id)
    if (!upd) return c
    return {
      ...c,
      status: upd.status,
      position: upd.position,
      done_date: upd.status === 'done' ? (c.done_date || boardToday.value) : null,
    }
  })

  const res = await fetch('/api/kanban/cards/reorder', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ updates, auto_clone: false }),
  })
  if (res.ok) {
    await fetchBoard()
    if (targetCol === 'done' && sourceCol !== 'done') {
      showToast(`✓ „${draggedCard.title}“ heute erledigt! Optional direkt den nächsten Schritt anlegen – oder abbrechen.`)
      await openAddCard('todo', draggedCard)
    }
  }
}

async function onDropAt(targetCol, targetCardId = null, placement = 'end') {
  const cid = draggingCardId.value
  onDragEnd()
  if (!cid) return
  const draggedCard = cards.value.find((c) => c.id === cid)
  if (!draggedCard || draggedCard.id === targetCardId) return

  justDragged = true
  setTimeout(() => { justDragged = false }, 180)
  await persistColumnReorder(targetCol, draggedCard, targetCardId, placement)
}

async function nudgeCard(colKey, card, direction) {
  const visible = cardsForCol(colKey)
  const visIdx = visible.findIndex((c) => c.id === card.id)
  const swapIdx = visIdx + direction
  if (visIdx === -1 || swapIdx < 0 || swapIdx >= visible.length) return
  const neighbor = visible[swapIdx]
  await persistColumnReorder(colKey, card, neighbor.id, direction < 0 ? 'before' : 'after')
}

async function handleTrelloImport(event) {
  const file = event.target.files?.[0]
  if (!file) return
  try {
    const text = await file.text()
    const json = JSON.parse(text)
    const res = await fetch('/api/kanban/import-trello', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(json),
    })
    if (!res.ok) throw new Error('Trello-Import fehlgeschlagen.')
    const data = await res.json()
    showToast(`📥 ${data.imported_cards} Karten aus Trello importiert!`)
    await fetchBoard()
  } catch (e) {
    errorMsg.value = e.message || 'Ungültige Trello-JSON-Datei.'
  } finally {
    event.target.value = ''
  }
}

onMounted(fetchBoard)
</script>

<template>
  <div class="space-y-4 sm:space-y-5">
    <!-- Top Header -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <h1 class="text-xl sm:text-2xl font-extrabold text-white tracking-tight flex flex-wrap items-center gap-2">
          <span>{{ showArchive ? '📦 Kanban Archiv' : '🗂️ Kanban Board' }}</span>
          <span v-if="!showArchive && doneTodayCount > 0" class="px-2.5 py-0.5 rounded-full text-xs font-mono bg-emerald-500/15 border border-emerald-500/30 text-emerald-300">
            ✓ {{ doneTodayCount }} heute · {{ formatDuration(doneTodayHours) }}
          </span>
        </h1>
        <p class="text-xs text-gray-400 mt-0.5">
          {{ showArchive
            ? 'Alle erledigten Karten der vergangenen Tage – zum Nachschlagen oder Reaktivieren.'
            : 'In „Done“ erscheinen nur heutige Aufgaben. Klick auf eine Karte zum Bearbeiten, Ziehen zum Sortieren.' }}
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button
          v-if="!showArchive"
          type="button"
          @click="setArchiveView(true)"
          class="px-3.5 py-2 rounded-xl bg-gray-900 border border-gray-800 hover:border-emerald-500/40 text-xs font-semibold text-gray-200 transition min-h-[42px] flex items-center gap-1.5"
        >
          <span>📦</span>
          <span>Archiv</span>
          <span v-if="archivedDoneCount > 0" class="px-1.5 py-0.5 rounded-full text-[10px] font-mono bg-gray-800 text-gray-300">
            {{ archivedDoneCount }}
          </span>
        </button>
        <button
          v-else
          type="button"
          @click="setArchiveView(false)"
          class="px-3.5 py-2 rounded-xl bg-sky-500/15 border border-sky-500/35 text-xs font-bold text-sky-200 transition min-h-[42px] flex items-center gap-1.5"
        >
          ← Zurück zum Board
        </button>

        <template v-if="!showArchive">
          <label class="cursor-pointer px-3 py-2 rounded-xl bg-gray-900 border border-gray-800 hover:border-gray-700 text-xs font-semibold text-gray-300 transition min-h-[42px] flex items-center gap-1.5">
            📥 Trello JSON
            <input type="file" accept=".json,application/json" @change="handleTrelloImport" class="hidden" />
          </label>
          <button
            type="button"
            @click="openDurationSettings"
            class="px-3.5 py-2 rounded-xl border text-xs font-semibold transition min-h-[42px] flex items-center gap-1.5"
            :class="showDurationSettings ? 'bg-sky-500/20 border-sky-500/45 text-sky-200' : 'bg-gray-900 border-gray-800 hover:border-gray-700 text-gray-300'"
          >
            <span>⏱️</span>
            <span>Zeiten</span>
          </button>
          <button
            type="button"
            @click="showNewLabel = !showNewLabel; if (showNewLabel) showDurationSettings = false"
            class="px-3.5 py-2 rounded-xl border text-xs font-semibold transition min-h-[42px] flex items-center gap-1.5"
            :class="showNewLabel ? 'bg-sky-500/20 border-sky-500/45 text-sky-200' : 'bg-gray-900 border-gray-800 hover:border-gray-700 text-gray-300'"
          >
            <span>🏷️</span>
            <span>Kategorien</span>
          </button>
        </template>
      </div>
    </div>

    <!-- Customizable Time Presets Form -->
    <div v-if="showDurationSettings && !showArchive" class="p-4 rounded-2xl bg-gray-900 border border-sky-500/35 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 class="text-xs font-extrabold text-white">⏱️ Zeit-Optionen anpassen</h2>
          <p class="text-[11px] text-gray-400">
            Lege deine drei Schnellwahl-Zeiten (in Stunden) und den Standardwert für neue Aufgaben fest.
          </p>
        </div>
        <button
          type="button"
          @click="resetDurationSettingsForm"
          class="px-2.5 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-[11px] font-semibold text-gray-300"
        >
          Standard (0,5 / 1 / 2,5 h)
        </button>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
        <div
          v-for="(opt, idx) in editDurationOptions"
          :key="'preset-' + idx"
          class="p-2.5 rounded-xl border transition flex items-center justify-between gap-2"
          :class="editDefaultDurationIdx === idx ? 'bg-sky-500/10 border-sky-500/45' : 'bg-gray-950 border-gray-800'"
        >
          <div class="flex items-center gap-1.5">
            <input
              v-model.number="editDurationOptions[idx]"
              type="number"
              min="0.25"
              max="24"
              step="0.25"
              class="w-20 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs font-mono text-white focus:outline-none focus:border-sky-400 min-h-[36px]"
            />
            <span class="text-xs text-gray-400 font-semibold">Std.</span>
          </div>
          <button
            type="button"
            @click="editDefaultDurationIdx = idx"
            class="px-2.5 py-1.5 rounded-lg text-[11px] font-bold transition min-h-[34px]"
            :class="editDefaultDurationIdx === idx ? 'bg-sky-500 text-white' : 'bg-gray-800 text-gray-400 hover:text-white'"
          >
            {{ editDefaultDurationIdx === idx ? '★ Standard' : 'Als Standard' }}
          </button>
        </div>
      </div>
      <div class="flex justify-end gap-2">
        <button type="button" @click="showDurationSettings = false" class="px-3 py-2 rounded-xl bg-gray-800 text-xs text-gray-300 min-h-[38px]">
          Abbrechen
        </button>
        <button
          type="button"
          @click="saveDurationSettings"
          :disabled="savingDurationSettings"
          class="px-4 py-2 rounded-xl bg-sky-500 text-white text-xs font-bold min-h-[38px] disabled:opacity-50"
        >
          {{ savingDurationSettings ? 'Speichere…' : 'Speichern' }}
        </button>
      </div>
    </div>

    <!-- Category / Label Management Panel -->
    <div v-if="showNewLabel && !showArchive" class="p-4 rounded-2xl bg-gray-900 border border-sky-500/35 space-y-4">
      <div class="flex items-center justify-between gap-2">
        <div>
          <h2 class="text-xs font-extrabold text-white">🏷️ Kategorien verwalten</h2>
          <p class="text-[11px] text-gray-400">
            Neue Kategorien anlegen, bestehende umbenennen/umfärben oder löschen (Karten bleiben erhalten).
          </p>
        </div>
        <button
          type="button"
          @click="showNewLabel = false; editingLabelId = null"
          class="px-2.5 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-[11px] text-gray-300"
        >
          Fertig
        </button>
      </div>

      <!-- Create New Category -->
      <div class="flex flex-wrap items-center gap-3 p-3 rounded-xl bg-gray-950/80 border border-gray-800">
        <input
          v-model="newLabelName"
          @keyup.enter="createLabel"
          placeholder="Neue Kategorie (z. B. Mathe, Haushalt…)"
          class="flex-1 min-w-[180px] bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-sky-500 min-h-[40px]"
        />
        <div class="flex items-center gap-1.5 flex-wrap">
          <button
            v-for="col in labelPalette"
            :key="'new-col-' + col"
            type="button"
            @click="newLabelColor = col"
            class="w-6 h-6 rounded-full border-2 transition"
            :style="{ backgroundColor: col }"
            :class="newLabelColor === col ? 'border-white scale-110' : 'border-transparent opacity-70'"
          ></button>
        </div>
        <button
          type="button"
          @click="createLabel"
          :disabled="!newLabelName.trim()"
          class="px-4 py-2 rounded-xl bg-sky-500 text-white text-xs font-bold min-h-[40px] disabled:opacity-40"
        >
          + Anlegen
        </button>
      </div>

      <!-- Existing Categories List (Edit & Delete) -->
      <div v-if="labels.length" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
        <div
          v-for="lbl in labels"
          :key="'mgr-' + lbl.id"
          class="p-2.5 rounded-xl bg-gray-950 border border-gray-800 space-y-2"
        >
          <template v-if="editingLabelId === lbl.id">
            <input
              v-model="editLabelName"
              @keyup.enter="saveEditLabel(lbl.id)"
              @keyup.esc="cancelEditLabel"
              class="w-full bg-gray-900 border border-sky-500/60 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none min-h-[36px]"
            />
            <div class="flex items-center gap-1 flex-wrap">
              <button
                v-for="col in labelPalette"
                :key="'edit-col-' + lbl.id + '-' + col"
                type="button"
                @click="editLabelColor = col"
                class="w-5 h-5 rounded-full border-2 transition"
                :style="{ backgroundColor: col }"
                :class="editLabelColor === col ? 'border-white scale-110' : 'border-transparent opacity-70'"
              ></button>
            </div>
            <div class="flex justify-end gap-1.5">
              <button type="button" @click="cancelEditLabel" class="px-2.5 py-1 rounded-lg bg-gray-800 text-[11px] text-gray-300">
                Abbrechen
              </button>
              <button
                type="button"
                @click="saveEditLabel(lbl.id)"
                :disabled="!editLabelName.trim()"
                class="px-2.5 py-1 rounded-lg bg-sky-500 text-white text-[11px] font-bold disabled:opacity-40"
              >
                Speichern
              </button>
            </div>
          </template>

          <div v-else class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <span class="w-3 h-3 rounded-full shrink-0" :style="{ backgroundColor: lbl.color }"></span>
              <span class="text-xs font-semibold text-gray-100 truncate">{{ lbl.name }}</span>
            </div>
            <div class="flex items-center gap-1 shrink-0">
              <button
                type="button"
                @click="startEditLabel(lbl)"
                class="w-8 h-8 rounded-lg bg-gray-900 hover:bg-gray-800 text-xs text-gray-400 hover:text-white flex items-center justify-center"
                title="Kategorie bearbeiten"
              >
                ✏️
              </button>
              <button
                type="button"
                @click="deleteLabel(lbl)"
                class="w-8 h-8 rounded-lg bg-gray-900 hover:bg-rose-500/20 text-xs text-gray-400 hover:text-rose-400 flex items-center justify-center"
                title="Kategorie löschen"
              >
                🗑️
              </button>
            </div>
          </div>
        </div>
      </div>
      <p v-else class="text-xs text-gray-500 text-center py-2">
        Keine Kategorien vorhanden. Oben kannst du jederzeit neue anlegen.
      </p>
    </div>

    <!-- Voice & Text Todo Assistant -->
    <div v-if="!showArchive" class="glass-card border border-violet-500/30 rounded-3xl p-4 sm:p-5 space-y-3">
      <div class="flex items-center justify-between gap-2">
        <div>
          <h2 class="text-sm font-black text-white">🎙️ Todos einsprechen & Status ändern</h2>
          <p class="text-[11px] text-gray-400">
            Z. B. „Neues Todo: Steuererklärung machen“ oder „Steuererklärung ist erledigt“ oder „Arbeite jetzt an Projekt X“.
          </p>
        </div>
        <span v-if="isAnalyzing" class="text-xs text-violet-300 font-semibold animate-pulse shrink-0">Analysiere…</span>
      </div>

      <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5">
        <AudioRecorder compact allow-upload :disabled="isAnalyzing" @audio-ready="(a) => runTodoAssistant(a)" />
        <div class="flex-1 flex items-center gap-2">
          <input
            v-model="assistantText"
            @keyup.enter="submitTodoAssistantText"
            :disabled="isAnalyzing"
            placeholder="Todo anlegen oder Status aktualisieren…"
            class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-violet-400 min-h-[44px]"
          />
          <button
            type="button"
            @click="submitTodoAssistantText"
            :disabled="isAnalyzing || !assistantText.trim()"
            class="px-4 py-2.5 rounded-xl bg-gradient-to-r from-violet-500 to-cyan-500 text-white text-xs font-bold min-h-[44px] disabled:opacity-40 shrink-0"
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

      <div v-if="proposedResult" class="p-3.5 rounded-2xl bg-gray-950/90 border border-violet-500/35 space-y-3">
        <div class="space-y-1">
          <p class="text-xs font-bold text-violet-200">{{ proposedResult.summary }}</p>
          <p v-if="proposedResult.transcript" class="text-[11px] text-gray-400 italic">„{{ proposedResult.transcript }}“</p>
        </div>
        <div v-if="!proposedResult.actions.length" class="p-3 rounded-xl bg-gray-900/70 border border-gray-800 text-xs text-gray-400">
          Keine eindeutige Todo-Aktion erkannt. Sag z. B. „Neues Todo: …“ oder „… ist erledigt“.
        </div>
        <div v-else class="space-y-2">
          <div
            v-for="(act, idx) in proposedResult.actions"
            :key="idx"
            class="p-2.5 rounded-xl border transition flex flex-col sm:flex-row sm:items-center gap-2"
            :class="act.selected ? 'bg-violet-500/10 border-violet-500/40' : 'bg-gray-900/50 border-gray-800 opacity-60'"
          >
            <div class="flex items-center gap-2 flex-1 min-w-0">
              <input type="checkbox" v-model="act.selected" class="rounded text-violet-500 shrink-0" />
              <span class="px-1.5 py-0.5 rounded text-[10px] font-bold uppercase shrink-0" :class="act.action === 'create' ? 'bg-emerald-500/20 text-emerald-300' : act.action === 'delete' ? 'bg-rose-500/20 text-rose-300' : 'bg-amber-500/20 text-amber-300'">
                {{ act.action === 'create' ? 'Neu' : act.action === 'delete' ? 'Löschen' : 'Status' }}
              </span>
              <input v-model="act.title" class="flex-1 min-w-0 bg-gray-900 border border-gray-800 rounded-lg px-2 py-1 text-xs text-white" />
            </div>
            <div class="flex items-center gap-2 shrink-0 flex-wrap">
              <select v-if="act.action !== 'delete'" v-model="act.status" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1 text-xs text-gray-200 min-h-[34px]">
                <option value="todo">📋 Todo</option>
                <option value="in_progress">⚡ Progress</option>
                <option value="done">✅ Done</option>
              </select>
              <select v-if="act.action !== 'delete'" v-model.number="act.duration_hours" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1 text-xs text-sky-200 font-mono min-h-[34px]">
                <option v-if="act.action !== 'create'" :value="null">Zeit unverändert</option>
                <option v-for="opt in durationOptions" :key="'act-dur-' + opt" :value="opt">⏱️ {{ formatDuration(opt) }}</option>
                <option
                  v-if="act.duration_hours != null && !durationOptions.some((o) => Math.abs(o - Number(act.duration_hours)) < 0.001)"
                  :value="act.duration_hours"
                >
                  ⏱️ {{ formatDuration(act.duration_hours) }}
                </option>
              </select>
              <select v-if="act.action !== 'delete' && labels.length" v-model="act.label_id" class="bg-gray-900 border border-gray-800 rounded-lg px-2 py-1 text-xs text-gray-200 min-h-[34px] max-w-[120px]">
                <option :value="null">Ohne Label</option>
                <option v-for="lbl in labels" :key="lbl.id" :value="lbl.id">{{ lbl.name }}</option>
              </select>
            </div>
          </div>
        </div>
        <div class="flex items-center justify-end gap-2">
          <button type="button" @click="proposedResult = null" class="px-3 py-1.5 rounded-xl bg-gray-800 text-xs text-gray-300 min-h-[36px]">
            Verwerfen
          </button>
          <button
            type="button"
            @click="applyProposedTodos"
            :disabled="isApplying || !proposedResult.actions.some((a) => a.selected)"
            class="px-4 py-1.5 rounded-xl bg-emerald-500 text-slate-950 text-xs font-bold min-h-[36px] disabled:opacity-50"
          >
            {{ isApplying ? 'Speichere…' : '✓ Übernehmen' }}
          </button>
        </div>
      </div>
    </div>

    <!-- Label Filter Pills (Horizontally scrollable on mobile) -->
    <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar sm:flex-wrap pb-1">
      <button
        type="button"
        @click="selectedLabelId = null"
        class="px-3 py-1.5 rounded-full text-xs font-semibold border transition shrink-0 min-h-[34px]"
        :class="selectedLabelId === null ? 'bg-white text-gray-950 border-white' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
      >
        Alle ({{ showArchive ? archivedDoneCount : activeBoardCardsCount }})
      </button>
      <button
        v-for="lbl in labels"
        :key="lbl.id"
        type="button"
        @click="selectedLabelId = selectedLabelId === lbl.id ? null : lbl.id"
        class="px-3 py-1.5 rounded-full text-xs font-semibold border transition flex items-center gap-1.5 shrink-0 min-h-[34px]"
        :class="selectedLabelId === lbl.id ? 'bg-gray-800 text-white border-gray-500' : 'bg-gray-900/70 border-gray-800 text-gray-300 hover:border-gray-700'"
      >
        <span class="w-2.5 h-2.5 rounded-full shrink-0" :style="{ backgroundColor: lbl.color }"></span>
        <span>{{ lbl.name }}</span>
      </button>
    </div>

    <!-- Toast & Error -->
    <div v-if="toastMsg" class="p-3 rounded-2xl bg-emerald-500/15 border border-emerald-500/35 text-xs text-emerald-200 font-semibold">
      {{ toastMsg }}
    </div>
    <div v-if="errorMsg" class="p-3 rounded-2xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
      {{ errorMsg }}
    </div>

    <!-- ARCHIVE VIEW (older done cards) -->
    <div v-if="showArchive" class="space-y-4">
      <div class="flex items-center gap-2">
        <input
          v-model="archiveSearch"
          placeholder="Im Archiv suchen…"
          class="flex-1 bg-gray-900 border border-gray-800 rounded-2xl px-3.5 py-2.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-emerald-500 min-h-[44px]"
        />
      </div>

      <div v-if="!groupedArchive.length" class="bg-gray-900/50 border border-dashed border-gray-800 rounded-3xl p-10 text-center space-y-2">
        <div class="text-3xl">📦</div>
        <p class="text-sm font-bold text-white">Keine älteren erledigten Karten gefunden</p>
        <p class="text-xs text-gray-400">Heute erledigte Karten bleiben bis Mitternacht direkt in deiner „Done“-Spalte.</p>
      </div>

      <div v-for="grp in groupedArchive" :key="grp.key" class="space-y-2.5">
        <div class="flex items-center justify-between px-1">
          <h2 class="text-xs font-mono font-bold uppercase tracking-wider text-emerald-300">{{ grp.label }}</h2>
          <span class="text-[11px] font-mono text-gray-500">{{ grp.items.length }}</span>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          <div
            v-for="card in grp.items"
            :key="card.id"
            @click="onCardClick(card)"
            class="bg-gray-900/80 border border-gray-800 hover:border-gray-700 rounded-2xl p-3.5 space-y-2.5 cursor-pointer transition"
          >
            <div v-if="editingCardId === card.id" @click.stop class="space-y-2">
              <select v-model="editLabelId" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-2.5 py-2 text-xs text-gray-200 min-h-[40px]">
                <option :value="null">Ohne Label</option>
                <option v-for="lbl in labels" :key="lbl.id" :value="lbl.id">{{ lbl.name }}</option>
              </select>
              <input
                ref="editInputRef"
                v-model="editTitle"
                @keyup.enter="saveEditCard(card.id)"
                @keyup.esc="editingCardId = null"
                class="w-full bg-gray-950 border border-sky-500/60 rounded-xl px-3 py-2 text-xs text-white focus:outline-none min-h-[42px]"
              />
              <textarea v-model="editDesc" rows="2" placeholder="Optionale Notiz…" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-xs text-gray-300 focus:outline-none"></textarea>
              <div class="flex flex-wrap items-center gap-1.5">
                <button
                  v-for="opt in durationOptions"
                  :key="'arch-edit-dur-' + opt"
                  type="button"
                  @click="editDuration = opt"
                  class="px-2.5 py-1.5 rounded-lg text-[11px] font-mono font-bold border transition min-h-[32px]"
                  :class="Math.abs(Number(editDuration) - opt) < 0.001 ? 'bg-sky-500 text-white border-sky-400' : 'bg-gray-950 border-gray-800 text-gray-300 hover:border-gray-600'"
                >
                  {{ formatDuration(opt) }}
                </button>
                <div class="flex items-center gap-1 ml-auto">
                  <input
                    v-model.number="editDuration"
                    type="number"
                    min="0.25"
                    max="24"
                    step="0.25"
                    class="w-16 bg-gray-950 border border-gray-800 rounded-lg px-2 py-1 text-[11px] font-mono text-white text-right focus:outline-none focus:border-sky-500 min-h-[32px]"
                  />
                  <span class="text-[11px] text-gray-400">h</span>
                </div>
              </div>
              <div class="flex justify-end gap-2">
                <button type="button" @click.stop="editingCardId = null" class="px-3 py-2 rounded-xl bg-gray-800 text-xs text-gray-300">Abbrechen</button>
                <button type="button" @click.stop="saveEditCard(card.id)" class="px-3.5 py-2 rounded-xl bg-sky-500 text-white text-xs font-bold">Speichern</button>
              </div>
            </div>

            <template v-else>
              <div class="flex items-center justify-between gap-2">
                <span
                  v-if="card.label_name"
                  class="inline-flex items-center px-2.5 py-0.5 rounded-md text-[11px] font-bold text-gray-950"
                  :style="{ backgroundColor: card.label_color }"
                >{{ card.label_name }}</span>
                <span v-else class="text-[11px] text-gray-500">Allgemein</span>
                <div class="flex items-center gap-1.5">
                  <span
                    class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[10px] font-mono font-bold"
                    :class="durationBadgeClass(card.duration_hours)"
                  >
                    ⏱️ {{ formatDuration(card.duration_hours) }}
                  </span>
                  <span class="text-[10px] font-mono text-emerald-400">✓ {{ card.done_date || 'Archiv' }}</span>
                </div>
              </div>
              <p class="text-sm font-semibold text-gray-200 leading-snug">{{ card.title }}</p>
              <p v-if="card.description" class="text-xs text-gray-400 whitespace-pre-line">{{ card.description }}</p>
              <div class="flex items-center justify-between pt-2 border-t border-gray-800/70">
                <button
                  type="button"
                  @click.stop="moveCard(card, 'todo'); setArchiveView(false)"
                  class="px-2.5 py-1.5 rounded-xl bg-gray-950 hover:bg-gray-800 text-xs text-gray-200 font-semibold min-h-[36px]"
                >
                  ↩️ Nach Todo
                </button>
                <button
                  type="button"
                  @click.stop="deleteCard(card.id)"
                  class="w-9 h-9 rounded-xl bg-gray-950 text-xs text-gray-400 hover:text-rose-400 flex items-center justify-center"
                  title="Löschen"
                >🗑️</button>
              </div>
            </template>
          </div>
        </div>
      </div>
    </div>

    <!-- ACTIVE BOARD VIEW -->
    <template v-else>
      <!-- Mobile Column Switcher -->
      <div class="lg:hidden grid grid-cols-3 gap-1.5 bg-gray-900/90 border border-gray-800 rounded-2xl p-1">
        <button
          v-for="col in columns"
          :key="'tab-' + col.key"
          type="button"
          @click="activeMobileCol = col.key"
          class="py-2.5 px-2 rounded-xl text-xs font-bold border transition flex items-center justify-center gap-1.5 min-h-[42px]"
          :class="activeMobileCol === col.key ? col.tabActive : 'border-transparent text-gray-400'"
        >
          <span>{{ col.icon }}</span>
          <span class="truncate">{{ col.title }}</span>
          <span class="font-mono text-[10px] opacity-80">({{ cardsForCol(col.key).length }})</span>
        </button>
      </div>

      <!-- 3-Column Board -->
      <div class="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
        <div
          v-for="col in columns"
          :key="col.key"
          @dragover.prevent="onColDragOver(col.key)"
          @dragleave="dragOverCol = null"
          @drop.prevent="onDropAt(col.key, null, 'end')"
          class="bg-gray-900/75 border rounded-3xl p-3.5 sm:p-4 space-y-3 transition min-h-[280px]"
          :class="[
            col.accent,
            dragOverCol === col.key ? 'ring-2 ring-sky-400/70 bg-gray-900' : '',
            activeMobileCol === col.key ? 'block' : 'hidden lg:block'
          ]"
        >
          <!-- Column Header -->
          <div class="flex items-center justify-between px-1">
            <div class="flex items-center gap-2">
              <span>{{ col.icon }}</span>
              <div>
                <h2 class="text-sm font-extrabold text-white tracking-tight leading-none">{{ col.title }}</h2>
                <span class="text-[10px] text-gray-400">{{ col.subtitle }}</span>
              </div>
            </div>
            <div class="flex items-center gap-1.5">
              <span v-if="cardsForCol(col.key).length > 0" class="px-2 py-0.5 rounded-full text-[11px] font-mono bg-gray-950/80 border border-gray-800 text-gray-300">
                ⏱️ {{ formatDuration(totalHoursForCol(col.key)) }}
              </span>
              <span class="px-2 py-0.5 rounded-full text-[11px] font-mono font-bold" :class="col.badge">
                {{ cardsForCol(col.key).length }}
              </span>
            </div>
          </div>

          <!-- Cards List -->
          <div class="space-y-2.5">
            <div
              v-for="(card, cardIdx) in cardsForCol(col.key)"
              :key="card.id"
              class="relative"
            >
              <!-- Drop indicator BEFORE -->
              <div
                v-if="dragOverCardId === card.id && dragOverPlacement === 'before'"
                class="h-1 rounded-full bg-sky-400 shadow-[0_0_10px_rgba(56,189,248,0.8)] mb-1.5"
              ></div>

              <div
                :draggable="editingCardId !== card.id"
                @dragstart="onDragStart(card, $event)"
                @dragend="onDragEnd"
                @dragover.prevent.stop="onCardDragOver(col.key, card, $event)"
                @drop.prevent.stop="onDropAt(col.key, card.id, dragOverPlacement)"
                @click="onCardClick(card)"
                class="group bg-gray-950/90 border border-gray-800 hover:border-sky-500/40 rounded-2xl p-3.5 space-y-2.5 cursor-pointer transition"
                :class="draggingCardId === card.id ? 'opacity-40 scale-[0.98]' : ''"
              >
                <!-- Edit Mode (click-stop so inputs don't re-trigger) -->
                <div v-if="editingCardId === card.id" @click.stop class="space-y-2">
                  <select
                    v-model="editLabelId"
                    class="w-full bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-2 text-xs text-gray-200 min-h-[40px]"
                  >
                    <option :value="null">Ohne Label</option>
                    <option v-for="lbl in labels" :key="lbl.id" :value="lbl.id">{{ lbl.name }}</option>
                  </select>
                  <input
                    ref="editInputRef"
                    v-model="editTitle"
                    @keyup.enter="saveEditCard(card.id)"
                    @keyup.esc="editingCardId = null"
                    placeholder="Aufgabentitel…"
                    class="w-full bg-gray-900 border border-sky-500/60 rounded-xl px-3 py-2 text-xs text-white focus:outline-none min-h-[42px]"
                  />
                  <textarea
                    v-model="editDesc"
                    rows="2"
                    placeholder="Optionale Notiz…"
                    class="w-full bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-xs text-gray-300 focus:outline-none"
                  ></textarea>
                  <div class="space-y-1.5">
                    <span class="text-[10px] font-semibold uppercase tracking-wider text-gray-400">⏱️ Zeitaufwand</span>
                    <div class="flex flex-wrap items-center gap-1.5">
                      <button
                        v-for="opt in durationOptions"
                        :key="'edit-dur-' + opt"
                        type="button"
                        @click="editDuration = opt"
                        class="px-2.5 py-1.5 rounded-lg text-[11px] font-mono font-bold border transition min-h-[34px]"
                        :class="Math.abs(Number(editDuration) - opt) < 0.001 ? 'bg-sky-500 text-white border-sky-400' : 'bg-gray-900 border-gray-800 text-gray-300 hover:border-gray-600'"
                      >
                        {{ formatDuration(opt) }}
                      </button>
                      <div class="flex items-center gap-1 ml-auto">
                        <input
                          v-model.number="editDuration"
                          type="number"
                          min="0.25"
                          max="24"
                          step="0.25"
                          class="w-16 bg-gray-900 border border-gray-800 rounded-lg px-2 py-1 text-[11px] font-mono text-white text-right focus:outline-none focus:border-sky-500 min-h-[34px]"
                        />
                        <span class="text-[11px] text-gray-400">h</span>
                      </div>
                    </div>
                  </div>
                  <div class="flex justify-end gap-2">
                    <button type="button" @click.stop="editingCardId = null" class="px-3 py-2 rounded-xl bg-gray-800 text-xs text-gray-300 min-h-[38px]">
                      Abbrechen
                    </button>
                    <button type="button" @click.stop="saveEditCard(card.id)" class="px-3.5 py-2 rounded-xl bg-sky-500 text-white text-xs font-bold min-h-[38px]">
                      Speichern
                    </button>
                  </div>
                </div>

                <!-- Read Mode (click anywhere on card to edit) -->
                <template v-else>
                  <div class="flex items-center justify-between gap-2">
                    <span
                      v-if="card.label_name"
                      class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md text-[11px] font-bold text-gray-950"
                      :style="{ backgroundColor: card.label_color }"
                    >
                      {{ card.label_name }}
                    </span>
                    <span v-else class="text-[11px] text-gray-500">Allgemein</span>

                    <div class="flex items-center gap-1.5">
                      <button
                        type="button"
                        @click.stop="toggleQuickDuration(card)"
                        class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] font-mono font-bold transition hover:brightness-125 active:scale-95"
                        :class="durationBadgeClass(card.duration_hours)"
                        title="Zeit schnell anpassen"
                      >
                        <span>⏱️</span>
                        <span>{{ formatDuration(card.duration_hours) }}</span>
                      </button>
                      <span v-if="card.done_date" class="text-[10px] font-mono text-emerald-400">
                        ✓ Heute
                      </span>
                    </div>
                  </div>

                  <!-- Inline 1-Click Quick Duration Picker -->
                  <div
                    v-if="quickDurationCardId === card.id"
                    @click.stop
                    class="p-2 rounded-xl bg-gray-900 border border-sky-500/40 flex flex-wrap items-center gap-1.5"
                  >
                    <button
                      v-for="opt in durationOptions"
                      :key="'quick-' + card.id + '-' + opt"
                      type="button"
                      @click.stop="setCardDuration(card, opt)"
                      class="px-2.5 py-1.5 rounded-lg text-[11px] font-mono font-bold border transition min-h-[32px]"
                      :class="Math.abs(Number(card.duration_hours) - opt) < 0.001 ? 'bg-sky-500 text-white border-sky-400' : 'bg-gray-950 border-gray-800 text-gray-200 hover:border-sky-500/50'"
                    >
                      {{ formatDuration(opt) }}
                    </button>
                    <div class="flex items-center gap-1 ml-auto">
                      <input
                        v-model="quickCustomDuration"
                        @keyup.enter="setCardDuration(card, quickCustomDuration)"
                        @keyup.esc="quickDurationCardId = null"
                        type="number"
                        min="0.25"
                        max="24"
                        step="0.25"
                        class="w-16 bg-gray-950 border border-gray-700 rounded-lg px-2 py-1 text-[11px] font-mono text-white text-right focus:outline-none focus:border-sky-400 min-h-[32px]"
                      />
                      <button
                        type="button"
                        @click.stop="setCardDuration(card, quickCustomDuration)"
                        class="px-2 py-1 rounded-lg bg-sky-500/20 hover:bg-sky-500/35 text-[11px] font-bold text-sky-200 min-h-[32px]"
                        title="Eigene Zeit übernehmen"
                      >
                        ✓
                      </button>
                    </div>
                  </div>

                  <p
                    class="text-sm font-semibold text-gray-100 leading-snug"
                    :class="card.status === 'done' ? 'text-gray-300' : ''"
                  >
                    {{ card.title }}
                  </p>
                  <p v-if="card.description" class="text-xs text-gray-400 whitespace-pre-line">
                    {{ card.description }}
                  </p>

                  <!-- Quick Move, Vertical Reorder & Delete Actions (all .stop) -->
                  <div class="flex items-center justify-between gap-2 pt-2 border-t border-gray-800/70">
                    <div class="flex items-center gap-1.5 flex-wrap">
                      <button
                        v-if="card.status !== 'todo'"
                        type="button"
                        @click.stop="moveCard(card, 'todo')"
                        class="px-2.5 py-1.5 rounded-xl bg-gray-900 hover:bg-gray-800 text-xs text-gray-300 font-semibold min-h-[36px] active:scale-95"
                        title="Nach Todo"
                      >
                        ← Todo
                      </button>
                      <button
                        v-if="card.status !== 'in_progress'"
                        type="button"
                        @click.stop="moveCard(card, 'in_progress')"
                        class="px-2.5 py-1.5 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 text-xs text-amber-300 font-semibold min-h-[36px] active:scale-95"
                        title="In Progress"
                      >
                        ⚡ Progress
                      </button>
                      <button
                        v-if="card.status !== 'done'"
                        type="button"
                        @click.stop="moveCard(card, 'done')"
                        class="px-2.5 py-1.5 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 text-xs text-emerald-300 font-bold min-h-[36px] active:scale-95"
                        title="Als Done markieren"
                      >
                        ✓ Done
                      </button>
                    </div>

                    <div class="flex items-center gap-1 shrink-0">
                      <button
                        v-if="cardIdx > 0"
                        type="button"
                        @click.stop="nudgeCard(col.key, card, -1)"
                        class="w-8 h-8 rounded-lg bg-gray-900 text-xs text-gray-400 hover:text-white flex items-center justify-center"
                        title="Nach oben verschieben"
                      >↑</button>
                      <button
                        v-if="cardIdx < cardsForCol(col.key).length - 1"
                        type="button"
                        @click.stop="nudgeCard(col.key, card, 1)"
                        class="w-8 h-8 rounded-lg bg-gray-900 text-xs text-gray-400 hover:text-white flex items-center justify-center"
                        title="Nach unten verschieben"
                      >↓</button>
                      <button
                        type="button"
                        @click.stop="deleteCard(card.id)"
                        class="w-8 h-8 rounded-lg bg-gray-900 text-xs text-gray-400 hover:text-rose-400 flex items-center justify-center"
                        title="Löschen"
                      >🗑️</button>
                    </div>
                  </div>
                </template>
              </div>

              <!-- Drop indicator AFTER -->
              <div
                v-if="dragOverCardId === card.id && dragOverPlacement === 'after'"
                class="h-1 rounded-full bg-sky-400 shadow-[0_0_10px_rgba(56,189,248,0.8)] mt-1.5"
              ></div>
            </div>
          </div>

          <!-- Add Card Inline Composer (Cancel creates NO card!) -->
          <div v-if="addingInCol === col.key" class="bg-gray-950 border border-sky-500/40 rounded-2xl p-3 space-y-2.5">
            <p v-if="nextStepSourceCard" class="text-[11px] font-bold text-emerald-300">
              ↪ Nächster Schritt für „{{ nextStepSourceCard.title }}“
            </p>
            <select
              v-model="newCardLabelId"
              class="w-full bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-2 text-xs text-gray-200 min-h-[40px]"
            >
              <option :value="null">Ohne Label</option>
              <option v-for="lbl in labels" :key="lbl.id" :value="lbl.id">{{ lbl.name }}</option>
            </select>
            <input
              ref="newCardInputRef"
              v-model="newCardTitle"
              @keyup.enter="createCard(col.key)"
              @keyup.esc="cancelAddCard"
              :placeholder="nextStepSourceCard ? 'Was ist der nächste Schritt? (Abbrechen = keine neue Karte)' : 'z. B. Vorlesung aufarbeiten…'"
              class="w-full bg-gray-900 border border-gray-800 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-sky-500 min-h-[42px]"
            />
            <div class="flex flex-wrap items-center gap-1.5">
              <span class="text-[11px] text-gray-400 mr-0.5">⏱️</span>
              <button
                v-for="opt in durationOptions"
                :key="'new-dur-' + opt"
                type="button"
                @click="newCardDuration = opt"
                class="px-2.5 py-1.5 rounded-lg text-[11px] font-mono font-bold border transition min-h-[34px]"
                :class="Math.abs(Number(newCardDuration) - opt) < 0.001 ? 'bg-sky-500 text-white border-sky-400' : 'bg-gray-900 border-gray-800 text-gray-300 hover:border-gray-600'"
              >
                {{ formatDuration(opt) }}
              </button>
              <div class="flex items-center gap-1 ml-auto">
                <input
                  v-model.number="newCardDuration"
                  type="number"
                  min="0.25"
                  max="24"
                  step="0.25"
                  class="w-16 bg-gray-900 border border-gray-800 rounded-lg px-2 py-1 text-[11px] font-mono text-white text-right focus:outline-none focus:border-sky-500 min-h-[34px]"
                />
                <span class="text-[11px] text-gray-400">h</span>
              </div>
            </div>
            <div class="flex justify-end gap-2">
              <button type="button" @click="cancelAddCard" class="px-3 py-2 rounded-xl bg-gray-800 text-xs text-gray-300 min-h-[38px]">
                Abbrechen
              </button>
              <button
                type="button"
                @click="createCard(col.key)"
                :disabled="!newCardTitle.trim()"
                class="px-3.5 py-2 rounded-xl bg-sky-500 text-white text-xs font-bold min-h-[38px] disabled:opacity-40"
              >
                Hinzufügen
              </button>
            </div>
          </div>

          <button
            v-else-if="col.key !== 'done'"
            type="button"
            @click="openAddCard(col.key)"
            class="w-full py-3 rounded-2xl border border-dashed border-gray-800 hover:border-gray-700 text-xs font-semibold text-gray-400 hover:text-white transition min-h-[44px]"
          >
            + Eine Karte hinzufügen
          </button>

          <!-- Done Column Footer: Link to Archive for older cards -->
          <div v-if="col.key === 'done'" class="pt-1 space-y-2">
            <p v-if="!cardsForCol('done').length" class="text-[11px] text-center text-gray-500 py-2">
              Heute noch nichts abgeschlossen.
            </p>
            <button
              v-if="archivedDoneCount > 0"
              type="button"
              @click="setArchiveView(true)"
              class="w-full py-2.5 rounded-2xl bg-gray-950/70 border border-gray-800 hover:border-emerald-500/40 text-xs font-semibold text-emerald-300 transition min-h-[42px]"
            >
              📦 {{ archivedDoneCount }} ältere im Archiv ansehen →
            </button>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
