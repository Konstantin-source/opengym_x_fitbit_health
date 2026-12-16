<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'

const currentYear = new Date().getFullYear()
const boards = ref([])
const allGoals = ref([])
const activeYear = ref(null)
const activeBoard = ref(null)
const currentPageNo = ref(1)
const loadingList = ref(true)
const loadingBoard = ref(false)
const errMsg = ref('')
const toastMsg = ref('')

// Upload modal
const showUploadModal = ref(false)
const uploadYear = ref(currentYear)
const uploadTitle = ref(`Vision ${currentYear}`)
const uploadFile = ref(null)
const uploadRotate = ref(0)
const uploadAutoAnalyze = ref(true)
const inspectInfo = ref(null)
const inspecting = ref(false)
const uploading = ref(false)

// Viewer state (Fullscreen + Zoom/Pan + Draw Mode + Color Unlock)
const showFullscreen = ref(false)
const showFullColor = ref(false)
const zoom = ref(1)
const panX = ref(0)
const panY = ref(0)
const isPanning = ref(false)
let panStart = { x: 0, y: 0, px: 0, py: 0 }

const drawMode = ref(false)
const drawRect = ref(null)
let drawStart = null
const pendingDrawBox = ref(null)
const manualForm = ref({ title: '', emoji: '🎯', category: 'Persönlich', linked_goal_id: '' })
const savingManual = ref(false)
const stageRef = ref(null)

// Item detail & AI groups
const selectedItem = ref(null)
const itemForm = ref({ title: '', emoji: '🎯', category: 'Persönlich', linked_goal_id: '', kind: 'count', target_per_week: 2 })
const savingItem = ref(false)
const editableGroups = ref([])
const acceptingAll = ref(false)
let pollTimer = null

const categories = ['Sport', 'Karriere', 'Uni', 'Sozial', 'Persönlich', 'Projekt', 'Gesundheit']
const quickUploadYears = computed(() => [currentYear - 1, currentYear, currentYear + 1, currentYear + 2])

function showToast(msg) {
  toastMsg.value = msg
  setTimeout(() => {
    if (toastMsg.value === msg) toastMsg.value = ''
  }, 4500)
}

watch(
  () => activeBoard.value?.groups,
  (grps) => {
    editableGroups.value = (grps || []).map((g) => ({
      ...g,
      selected: !g.is_accepted,
      link_goal_id: g.match_goal_id || '',
      kind: g.kind || 'count',
      target_per_week: g.target_per_week || 2,
    }))
  },
  { immediate: true }
)

const pendingGroups = computed(() => editableGroups.value.filter((g) => !g.is_accepted))
const selectedGroupsCount = computed(() => pendingGroups.value.filter((g) => g.selected).length)

const currentPage = computed(() => {
  const pages = activeBoard.value?.pages || []
  return pages.find((p) => p.page_no === currentPageNo.value) || pages[0] || null
})

const pageItems = computed(() => {
  const items = activeBoard.value?.items || []
  return items.filter((it) => it.page_no === currentPageNo.value)
})

const unlockedPageItems = computed(() => pageItems.value.filter((it) => it.is_unlocked))

const statsCounts = computed(() => {
  const list = activeBoard.value?.items || []
  return {
    total: list.length,
    unlocked: list.filter((i) => i.is_unlocked).length,
    linked: list.filter((i) => Boolean(i.linked_goal_id)).length,
  }
})

function clipPathStyle(bbox) {
  const x = Math.max(0, Math.min(1, Number(bbox?.x || 0)))
  const y = Math.max(0, Math.min(1, Number(bbox?.y || 0)))
  const w = Math.max(0.02, Math.min(1 - x, Number(bbox?.w || 0.15)))
  const h = Math.max(0.02, Math.min(1 - y, Number(bbox?.h || 0.15)))
  const top = (y * 100).toFixed(2)
  const right = ((1 - (x + w)) * 100).toFixed(2)
  const bottom = ((1 - (y + h)) * 100).toFixed(2)
  const left = (x * 100).toFixed(2)
  return { clipPath: `inset(${top}% ${right}% ${bottom}% ${left}% round 10px)` }
}

function boxStyle(bbox) {
  const x = Math.max(0, Math.min(1, Number(bbox?.x || 0)))
  const y = Math.max(0, Math.min(1, Number(bbox?.y || 0)))
  const w = Math.max(0.03, Math.min(1 - x, Number(bbox?.w || 0.15)))
  const h = Math.max(0.03, Math.min(1 - y, Number(bbox?.h || 0.15)))
  return {
    left: `${(x * 100).toFixed(2)}%`,
    top: `${(y * 100).toFixed(2)}%`,
    width: `${(w * 100).toFixed(2)}%`,
    height: `${(h * 100).toFixed(2)}%`,
  }
}

async function loadGoals() {
  const res = await fetch('/api/goals')
  if (res.ok) allGoals.value = await res.json()
}

async function loadBoards() {
  loadingList.value = true
  try {
    const res = await fetch('/api/vision-boards')
    if (res.ok) {
      const data = await res.json()
      boards.value = data.boards || []
      if (boards.value.length) {
        const target = boards.value.some((b) => b.year === activeYear.value) ? activeYear.value : boards.value[0].year
        await selectYear(target)
      } else {
        activeYear.value = null
        activeBoard.value = null
      }
    }
  } finally {
    loadingList.value = false
  }
}

async function selectYear(year) {
  activeYear.value = year
  errMsg.value = ''
  loadingBoard.value = true
  resetZoom()
  try {
    const res = await fetch(`/api/vision-boards/${year}`)
    if (res.ok) {
      activeBoard.value = await res.json()
      currentPageNo.value = activeBoard.value.pages?.[0]?.page_no || 1
      if (activeBoard.value.analysis_status === 'running') {
        startPolling(year)
      } else {
        stopPolling()
      }
    }
  } finally {
    loadingBoard.value = false
  }
}

function startPolling(year) {
  stopPolling()
  pollTimer = setInterval(async () => {
    const res = await fetch(`/api/vision-boards/${year}`)
    if (!res.ok) return
    const data = await res.json()
    if (activeYear.value === year) activeBoard.value = data
    if (data.analysis_status !== 'running') {
      stopPolling()
      if (data.analysis_status === 'done') {
        showToast(`✨ ${data.items?.length || 0} Elemente auf dem Vision Board erkannt!`)
      } else if (data.analysis_status === 'error') {
        errMsg.value = data.analysis_error || 'KI-Analyse fehlgeschlagen.'
      }
    }
  }, 1800)
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function openUpload(presetYear = null) {
  const y = presetYear || (boards.value.some((b) => b.year === currentYear) ? currentYear + 1 : currentYear)
  uploadYear.value = y
  uploadTitle.value = `Vision ${y}`
  uploadFile.value = null
  uploadRotate.value = 0
  uploadAutoAnalyze.value = true
  inspectInfo.value = null
  errMsg.value = ''
  showUploadModal.value = true
}

function setUploadYear(y) {
  const prevDefault = `Vision ${uploadYear.value}`
  uploadYear.value = y
  if (!uploadTitle.value.trim() || uploadTitle.value === prevDefault) {
    uploadTitle.value = `Vision ${y}`
  }
}

async function onFileSelected(ev) {
  const file = ev.target.files?.[0]
  if (!file) return
  uploadFile.value = file
  inspecting.value = true
  inspectInfo.value = null
  errMsg.value = ''
  try {
    const fd = new FormData()
    fd.append('file', file)
    const res = await fetch('/api/vision-boards/inspect', { method: 'POST', body: fd })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Datei konnte nicht geprüft werden.')
    }
    inspectInfo.value = await res.json()
  } catch (e) {
    errMsg.value = e.message
    uploadFile.value = null
  } finally {
    inspecting.value = false
  }
}

async function submitUpload() {
  if (!uploadFile.value || uploading.value) return
  uploading.value = true
  errMsg.value = ''
  try {
    const fd = new FormData()
    fd.append('year', String(uploadYear.value))
    fd.append('title', uploadTitle.value.trim() || `Vision ${uploadYear.value}`)
    fd.append('rotate', String(uploadRotate.value))
    fd.append('auto_analyze', uploadAutoAnalyze.value ? 'true' : 'false')
    fd.append('file', uploadFile.value)
    const res = await fetch('/api/vision-boards', { method: 'POST', body: fd })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Upload fehlgeschlagen.')
    }
    const board = await res.json()
    showUploadModal.value = false
    activeYear.value = board.year
    activeBoard.value = board
    currentPageNo.value = board.pages?.[0]?.page_no || 1
    await loadBoards()
    if (board.analysis_status === 'running') {
      startPolling(board.year)
      showToast('📤 Vision Board hochgeladen – KI-Analyse läuft im Hintergrund…')
    } else {
      showToast('✓ Vision Board hochgeladen!')
    }
  } catch (e) {
    errMsg.value = e.message
  } finally {
    uploading.value = false
  }
}

async function triggerAnalysis() {
  if (!activeBoard.value) return
  errMsg.value = ''
  const res = await fetch(`/api/vision-boards/${activeBoard.value.year}/analyze`, { method: 'POST' })
  if (res.ok) {
    activeBoard.value = { ...activeBoard.value, analysis_status: 'running', analysis_error: '' }
    startPolling(activeBoard.value.year)
    showToast('✨ KI-Analyse gestartet…')
  }
}

async function rotateBoard() {
  if (!activeBoard.value) return
  const res = await fetch(`/api/vision-boards/${activeBoard.value.year}/rotate`, { method: 'POST' })
  if (res.ok) {
    activeBoard.value = await res.json()
    showToast('↻ Vision Board um 90° gedreht.')
  }
}

async function deleteBoard() {
  if (!activeBoard.value) return
  if (!confirm(`Vision Board „${activeBoard.value.title}“ wirklich löschen?`)) return
  const res = await fetch(`/api/vision-boards/${activeBoard.value.year}`, { method: 'DELETE' })
  if (res.ok) {
    showFullscreen.value = false
    showToast('🗑️ Vision Board gelöscht.')
    await loadBoards()
  }
}

async function acceptAllSelectedGroups() {
  if (!activeBoard.value || acceptingAll.value) return
  const chosen = pendingGroups.value.filter((g) => g.selected)
  if (!chosen.length) return
  acceptingAll.value = true
  try {
    const res = await fetch(`/api/vision-boards/${activeBoard.value.year}/accept-all`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        groups: chosen.map((g) => ({
          group_key: g.group_key,
          link_goal_id: g.link_goal_id || null,
          title: g.title,
          emoji: g.emoji,
          category: g.category,
          kind: g.kind || 'count',
          target_per_week: Number(g.target_per_week || 2),
        })),
      }),
    })
    if (res.ok) {
      const data = await res.json()
      activeBoard.value = data.board
      await loadGoals()
      showToast(`✅ ${data.created_count + data.linked_count} Ziele übernommen!`)
    }
  } finally {
    acceptingAll.value = false
  }
}

// Item detail modal
function openItem(it) {
  selectedItem.value = it
  itemForm.value = {
    title: it.title || '',
    emoji: it.emoji || '🎯',
    category: it.category || 'Persönlich',
    linked_goal_id: it.linked_goal_id || '',
    kind: it.suggestion?.kind || 'count',
    target_per_week: it.suggestion?.target_per_week || 2,
  }
}

async function toggleItemAchieved(it) {
  const res = await fetch(`/api/vision-items/${it.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ is_achieved: !it.is_achieved }),
  })
  if (res.ok) {
    activeBoard.value = await res.json()
    if (selectedItem.value?.id === it.id) {
      selectedItem.value = activeBoard.value.items.find((x) => x.id === it.id) || null
    }
  }
}

async function saveItemUpdate() {
  if (!selectedItem.value || savingItem.value) return
  savingItem.value = true
  try {
    const res = await fetch(`/api/vision-items/${selectedItem.value.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: itemForm.value.title,
        emoji: itemForm.value.emoji,
        category: itemForm.value.category,
        linked_goal_id: itemForm.value.linked_goal_id || null,
      }),
    })
    if (res.ok) {
      activeBoard.value = await res.json()
      selectedItem.value = null
      showToast('✓ Element gespeichert.')
    }
  } finally {
    savingItem.value = false
  }
}

async function createGoalFromItem() {
  if (!selectedItem.value || savingItem.value) return
  savingItem.value = true
  try {
    const res = await fetch(`/api/vision-items/${selectedItem.value.id}/accept`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode: 'create',
        title: itemForm.value.title,
        emoji: itemForm.value.emoji,
        category: itemForm.value.category,
        kind: itemForm.value.kind,
        target_per_week: Number(itemForm.value.target_per_week || 2),
      }),
    })
    if (res.ok) {
      activeBoard.value = await res.json()
      await loadGoals()
      selectedItem.value = null
      showToast('🎯 Neues Ziel erstellt & mit dem Vision Board verknüpft!')
    }
  } finally {
    savingItem.value = false
  }
}

async function dismissItem(it) {
  const res = await fetch(`/api/vision-items/${it.id}/dismiss`, { method: 'POST' })
  if (res.ok) {
    activeBoard.value = await res.json()
    if (selectedItem.value?.id === it.id) selectedItem.value = null
    showToast('Element entfernt.')
  }
}

// Draw & Pan/Zoom in Fullscreen
function resetZoom() {
  zoom.value = 1
  panX.value = 0
  panY.value = 0
}

function zoomBy(delta) {
  zoom.value = Math.max(0.7, Math.min(3.0, Math.round((zoom.value + delta) * 100) / 100))
}

function onStagePointerDown(e) {
  if (!stageRef.value) return
  const rect = stageRef.value.getBoundingClientRect()
  if (drawMode.value) {
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
    drawStart = { x: nx, y: ny }
    drawRect.value = { x: nx, y: ny, w: 0.01, h: 0.01 }
    return
  }
  if (showFullscreen.value) {
    isPanning.value = true
    panStart = { x: e.clientX, y: e.clientY, px: panX.value, py: panY.value }
  }
}

function onWindowPointerMove(e) {
  if (drawMode.value && drawStart && stageRef.value) {
    const rect = stageRef.value.getBoundingClientRect()
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
    drawRect.value = {
      x: Math.min(drawStart.x, nx),
      y: Math.min(drawStart.y, ny),
      w: Math.max(0.02, Math.abs(nx - drawStart.x)),
      h: Math.max(0.02, Math.abs(ny - drawStart.y)),
    }
    return
  }
  if (isPanning.value) {
    panX.value = panStart.px + (e.clientX - panStart.x)
    panY.value = panStart.py + (e.clientY - panStart.y)
  }
}

function onWindowPointerUp() {
  if (drawMode.value && drawStart && drawRect.value) {
    if (drawRect.value.w >= 0.04 && drawRect.value.h >= 0.04) {
      pendingDrawBox.value = { ...drawRect.value }
      manualForm.value = { title: '', emoji: '🎯', category: 'Persönlich', linked_goal_id: '' }
    }
    drawStart = null
    drawRect.value = null
    drawMode.value = false
  }
  isPanning.value = false
}

async function saveManualBox() {
  if (!pendingDrawBox.value || !activeBoard.value || !manualForm.value.title.trim()) return
  savingManual.value = true
  try {
    const res = await fetch('/api/vision-items', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        year: activeBoard.value.year,
        page_no: currentPageNo.value,
        title: manualForm.value.title.trim(),
        emoji: manualForm.value.emoji || '🎯',
        category: manualForm.value.category,
        bbox: pendingDrawBox.value,
        linked_goal_id: manualForm.value.linked_goal_id || null,
      }),
    })
    if (res.ok) {
      activeBoard.value = await res.json()
      pendingDrawBox.value = null
      showToast('✓ Bereich auf dem Vision Board gespeichert!')
    }
  } finally {
    savingManual.value = false
  }
}

function onKeyDown(e) {
  if (e.key === 'Escape' && showFullscreen.value && !selectedItem.value && !pendingDrawBox.value) {
    showFullscreen.value = false
  }
}

watch(showFullscreen, (val) => {
  if (typeof document !== 'undefined') {
    document.body.style.overflow = val ? 'hidden' : ''
  }
  if (!val) {
    resetZoom()
    drawMode.value = false
  }
})

onMounted(() => {
  loadGoals()
  loadBoards()
  window.addEventListener('pointermove', onWindowPointerMove)
  window.addEventListener('pointerup', onWindowPointerUp)
  window.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  stopPolling()
  if (typeof document !== 'undefined') document.body.style.overflow = ''
  window.removeEventListener('pointermove', onWindowPointerMove)
  window.removeEventListener('pointerup', onWindowPointerUp)
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <div class="space-y-5">
    <!-- Top Header -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <h1 class="text-2xl font-black text-white tracking-tight flex items-center gap-2">
          <span>🌟 Vision Board</span>
          <span v-if="activeBoard" class="px-2.5 py-0.5 rounded-full text-xs font-mono bg-amber-500/15 border border-amber-400/35 text-amber-200">
            {{ statsCounts.unlocked }}/{{ statsCounts.total }} freigeschaltet
          </span>
        </h1>
        <p class="text-xs text-gray-400 mt-0.5">
          Lade dein Jahres-Visionboard (PDF oder Bild) hoch, verknüpfe Elemente mit deinen Zielen und schalte sie farbig frei.
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button
          v-if="activeBoard && currentPage"
          type="button"
          @click="showFullscreen = true"
          class="px-4 py-2.5 rounded-2xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-400/45 text-amber-200 text-xs font-extrabold min-h-[44px] flex items-center gap-1.5 transition"
        >
          <span>🖥️</span>
          <span>Vollbild öffnen</span>
        </button>
        <button
          type="button"
          @click="openUpload()"
          class="px-4 py-2.5 rounded-2xl bg-amber-400 text-gray-950 text-xs font-black min-h-[44px] shadow-lg"
        >
          + Vision Board hochladen
        </button>
      </div>
    </div>

    <!-- Toast & Error -->
    <div v-if="toastMsg" class="p-3 rounded-2xl bg-emerald-500/15 border border-emerald-500/35 text-xs text-emerald-200 font-semibold">
      {{ toastMsg }}
    </div>
    <div v-if="errMsg" class="p-3 rounded-2xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
      {{ errMsg }}
    </div>

    <!-- Year Tabs -->
    <div v-if="boards.length" class="flex items-center gap-2 overflow-x-auto no-scrollbar pb-1">
      <button
        v-for="b in boards"
        :key="b.year"
        type="button"
        @click="selectYear(b.year)"
        class="px-3.5 py-2 rounded-xl text-xs font-bold border transition shrink-0 min-h-[38px]"
        :class="activeYear === b.year ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
      >
        {{ b.title }} ({{ b.year }})
      </button>
    </div>

    <!-- Empty State -->
    <div v-if="!loadingList && !boards.length" class="bg-gray-900/60 border border-dashed border-gray-800 rounded-3xl p-10 text-center space-y-3">
      <div class="text-4xl">🌟</div>
      <h2 class="text-base font-extrabold text-white">Noch kein Vision Board vorhanden</h2>
      <p class="text-xs text-gray-400 max-w-md mx-auto">
        Lade einfach dein Vision Board als <b>PDF</b> oder <b>Bild (PNG/JPG/WebP)</b> hoch. Gemini erkennt auf Wunsch automatisch deine Motive &amp; Lebensbereiche und verknüpft sie mit deinen Zielen!
      </p>
      <button
        type="button"
        @click="openUpload(currentYear)"
        class="px-5 py-2.5 rounded-2xl bg-amber-400 text-gray-950 text-xs font-black min-h-[44px]"
      >
        + Erstes Vision Board hochladen
      </button>
    </div>

    <!-- Active Board Preview & Controls -->
    <template v-else-if="activeBoard">
      <!-- Toolbar -->
      <div class="flex flex-wrap items-center justify-between gap-2 bg-gray-900/80 border border-gray-800 rounded-2xl p-2.5 text-xs">
        <div class="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            @click="showFullColor = !showFullColor"
            class="px-3 py-1.5 rounded-xl border font-semibold transition min-h-[36px]"
            :class="showFullColor ? 'bg-amber-400/20 border-amber-400/45 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-300'"
          >
            {{ showFullColor ? '🎨 Vollfarbe aktiv' : '✨ Freischalt-Ansicht' }}
          </button>
          <button
            type="button"
            @click="triggerAnalysis"
            :disabled="activeBoard.analysis_status === 'running'"
            class="px-3 py-1.5 rounded-xl bg-violet-500/15 hover:bg-violet-500/25 border border-violet-400/35 text-violet-200 font-bold transition min-h-[36px] disabled:opacity-50"
          >
            {{ activeBoard.analysis_status === 'running' ? '⏳ Analysiere…' : '✨ KI-Analyse' }}
          </button>
          <button
            type="button"
            @click="rotateBoard"
            class="px-3 py-1.5 rounded-xl bg-gray-950 hover:bg-gray-800 border border-gray-800 text-gray-300 font-semibold min-h-[36px]"
            title="Um 90° drehen"
          >
            ↻ 90°
          </button>
        </div>

        <div class="flex items-center gap-1.5">
          <template v-if="(activeBoard.pages?.length || 0) > 1">
            <button
              v-for="p in activeBoard.pages"
              :key="p.page_no"
              type="button"
              @click="currentPageNo = p.page_no"
              class="px-2.5 py-1.5 rounded-lg font-mono font-bold border min-h-[34px]"
              :class="currentPageNo === p.page_no ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-400'"
            >
              S.{{ p.page_no }}
            </button>
          </template>
          <button
            type="button"
            @click="deleteBoard"
            class="px-2.5 py-1.5 rounded-xl bg-gray-950 hover:bg-rose-500/20 border border-gray-800 text-gray-400 hover:text-rose-300 min-h-[36px]"
            title="Vision Board löschen"
          >
            🗑️
          </button>
        </div>
      </div>

      <!-- Compact Scroll-Safe Board Preview Card -->
      <div v-if="currentPage" class="bg-gray-900 border border-gray-800 rounded-3xl overflow-hidden shadow-2xl">
        <div class="relative w-full bg-gray-950 cursor-pointer group" @click="showFullscreen = true">
          <img
            :src="currentPage.image_url"
            :alt="activeBoard.title"
            class="w-full h-auto block transition duration-300"
            :class="showFullColor ? '' : 'grayscale opacity-40'"
          />
          <!-- Unlocked color regions -->
          <template v-if="!showFullColor">
            <img
              v-for="it in unlockedPageItems"
              :key="'unlock-prev-' + it.id"
              :src="currentPage.image_url"
              :alt="it.title"
              :style="clipPathStyle(it.bbox)"
              class="absolute inset-0 w-full h-full object-cover pointer-events-none"
            />
          </template>
          <!-- Clickable item overlays -->
          <button
            v-for="it in pageItems"
            :key="'box-prev-' + it.id"
            type="button"
            @click.stop="openItem(it)"
            :style="boxStyle(it.bbox)"
            class="absolute rounded-xl border-2 transition flex items-end justify-start p-1.5 text-left"
            :class="it.is_unlocked ? 'border-emerald-400/80 bg-emerald-500/10' : 'border-amber-400/45 hover:border-amber-300 bg-black/15 hover:bg-amber-400/10'"
          >
            <span class="px-2 py-0.5 rounded-md bg-black/75 backdrop-blur-sm text-[10px] font-bold text-white truncate max-w-full">
              {{ it.is_unlocked ? '✅' : it.emoji }} {{ it.title }}
            </span>
          </button>

          <div class="absolute bottom-3 right-3 px-3 py-1.5 rounded-full bg-black/75 border border-amber-400/40 text-amber-200 text-xs font-bold backdrop-blur-md opacity-90 group-hover:opacity-100">
            🖥️ Tippen für Vollbild, Zoom &amp; Zeichnen
          </div>
        </div>
      </div>

      <!-- AI Summary & Group Suggestions -->
      <div v-if="activeBoard.ai_summary || pendingGroups.length" class="bg-gray-900 border border-violet-500/30 rounded-3xl p-4 sm:p-5 space-y-3.5">
        <div v-if="activeBoard.ai_summary" class="space-y-1.5">
          <h2 class="text-xs font-extrabold uppercase tracking-wider text-violet-300">✨ KI-Zusammenfassung</h2>
          <p class="text-xs text-gray-200 leading-relaxed">{{ activeBoard.ai_summary }}</p>
          <div v-if="activeBoard.themes?.length" class="flex flex-wrap gap-1.5 pt-1">
            <span v-for="t in activeBoard.themes" :key="t" class="px-2.5 py-0.5 rounded-full bg-violet-500/15 border border-violet-400/30 text-[11px] text-violet-200">
              {{ t }}
            </span>
          </div>
        </div>

        <div v-if="pendingGroups.length" class="space-y-2.5 pt-2 border-t border-gray-800">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h3 class="text-xs font-bold text-amber-200">🎯 Erkannte Ziel-Gruppen übernehmen</h3>
            <button
              type="button"
              @click="acceptAllSelectedGroups"
              :disabled="acceptingAll || !selectedGroupsCount"
              class="px-3.5 py-1.5 rounded-xl bg-amber-400 text-gray-950 text-xs font-black min-h-[36px] disabled:opacity-40"
            >
              {{ acceptingAll ? 'Übernehme…' : `✅ ${selectedGroupsCount} Gruppe(n) übernehmen` }}
            </button>
          </div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            <div
              v-for="g in pendingGroups"
              :key="g.group_key"
              class="p-3 rounded-2xl border space-y-2 transition"
              :class="g.selected ? 'bg-gray-950 border-amber-400/40' : 'bg-gray-950/50 border-gray-800 opacity-60'"
            >
              <div class="flex items-center gap-2">
                <input type="checkbox" v-model="g.selected" class="accent-amber-400 w-4 h-4 shrink-0" />
                <input v-model="g.emoji" class="w-9 bg-gray-900 border border-gray-800 rounded-lg px-1 py-1 text-center text-xs" />
                <input v-model="g.title" class="flex-1 min-w-0 bg-gray-900 border border-gray-800 rounded-lg px-2 py-1 text-xs font-bold text-white" />
              </div>
              <div class="flex flex-wrap items-center gap-2 text-[11px]">
                <select v-model="g.link_goal_id" class="flex-1 bg-gray-900 border border-gray-800 rounded-lg px-2 py-1 text-gray-200">
                  <option value="">+ Als neues Ziel anlegen</option>
                  <option v-for="eg in allGoals" :key="eg.goal_id" :value="eg.goal_id">🔗 Verknüpfen: {{ eg.emoji }} {{ eg.title }}</option>
                </select>
                <span class="text-gray-500 font-mono">{{ g.item_count }} Motiv(e)</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Vision Elements Grid -->
      <div class="space-y-2.5">
        <div class="flex items-center justify-between px-1">
          <h2 class="text-xs font-bold uppercase tracking-wider text-gray-400">
            Elemente auf diesem Vision Board ({{ activeBoard.items?.length || 0 }})
          </h2>
          <button
            type="button"
            @click="showFullscreen = true; drawMode = true"
            class="text-xs font-bold text-amber-300 hover:underline"
          >
            + Bereich markieren
          </button>
        </div>
        <div v-if="activeBoard.items?.length" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          <div
            v-for="it in activeBoard.items"
            :key="'card-' + it.id"
            @click="openItem(it)"
            class="bg-gray-900 border rounded-2xl p-3 flex items-center gap-3 cursor-pointer transition hover:border-amber-400/50"
            :class="it.is_unlocked ? 'border-emerald-500/40 bg-emerald-950/15' : 'border-gray-800'"
          >
            <img
              v-if="it.crop_url"
              :src="it.crop_url"
              :alt="it.title"
              class="w-14 h-14 rounded-xl object-cover shrink-0 border border-gray-800"
              :class="it.is_unlocked ? '' : 'grayscale opacity-75'"
            />
            <div v-else class="w-14 h-14 rounded-xl bg-gray-950 flex items-center justify-center text-2xl shrink-0">
              {{ it.emoji }}
            </div>
            <div class="min-w-0 flex-1 space-y-0.5">
              <p class="text-xs font-bold text-white truncate">{{ it.emoji }} {{ it.title }}</p>
              <p v-if="it.linked_goal_title" class="text-[11px] text-sky-300 truncate">
                🎯 {{ it.linked_goal_emoji }} {{ it.linked_goal_title }}
              </p>
              <p v-else class="text-[11px] text-gray-500">Noch keinem Ziel verknüpft</p>
            </div>
            <button
              type="button"
              @click.stop="toggleItemAchieved(it)"
              class="px-2.5 py-1.5 rounded-xl text-xs font-bold border shrink-0 transition"
              :class="it.is_unlocked ? 'bg-emerald-500/20 border-emerald-400/50 text-emerald-200' : 'bg-gray-950 border-gray-800 text-gray-400 hover:text-white'"
              :title="it.is_unlocked ? 'Freigeschaltet' : 'Als erreicht markieren'"
            >
              {{ it.is_unlocked ? '✅' : '○' }}
            </button>
          </div>
        </div>
      </div>
    </template>

    <!-- FULLSCREEN INTERACTIVE VISION BOARD OVERLAY -->
    <Teleport to="body">
      <div
        v-if="showFullscreen && activeBoard && currentPage"
        class="fixed inset-0 z-[60] bg-gray-950 flex flex-col w-screen h-[100dvh] select-none overflow-hidden"
      >
        <!-- Fullscreen Top Bar -->
        <div class="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 border-b border-gray-800 bg-gray-950/95 backdrop-blur-md text-xs shrink-0">
          <div class="flex flex-wrap items-center gap-2">
            <span class="font-extrabold text-white">🌟 {{ activeBoard.title }}</span>
            <button
              type="button"
              @click="showFullColor = !showFullColor"
              class="px-2.5 py-1.5 rounded-xl border font-semibold min-h-[34px]"
              :class="showFullColor ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-900 border-gray-800 text-gray-300'"
            >
              {{ showFullColor ? '🎨 Vollfarbe' : '✨ Freischalt-Modus' }}
            </button>
            <button
              type="button"
              @click="drawMode = !drawMode"
              class="px-2.5 py-1.5 rounded-xl border font-semibold min-h-[34px]"
              :class="drawMode ? 'bg-sky-500/25 border-sky-400 text-sky-200' : 'bg-gray-900 border-gray-800 text-gray-300'"
            >
              {{ drawMode ? '✏️ Ziehe ein Rechteck…' : '✏️ Bereich markieren' }}
            </button>
          </div>

          <div class="flex items-center gap-1.5">
            <div class="inline-flex items-center rounded-xl bg-gray-900 border border-gray-800 overflow-hidden">
              <button type="button" @click="zoomBy(-0.2)" class="px-2.5 py-1.5 font-bold text-gray-300 hover:text-white min-h-[34px]">−</button>
              <span class="px-1.5 font-mono text-[11px] text-gray-400">{{ Math.round(zoom * 100) }}%</span>
              <button type="button" @click="zoomBy(0.2)" class="px-2.5 py-1.5 font-bold text-gray-300 hover:text-white min-h-[34px]">+</button>
            </div>
            <button type="button" @click="resetZoom" class="px-2.5 py-1.5 rounded-xl bg-gray-900 border border-gray-800 text-gray-300 min-h-[34px]">
              ⌖ Reset
            </button>
            <button
              type="button"
              @click="showFullscreen = false"
              class="px-3 py-1.5 rounded-xl bg-rose-500/20 hover:bg-rose-500/35 border border-rose-400/40 text-rose-100 font-bold min-h-[34px]"
            >
              ✕ Schließen
            </button>
          </div>
        </div>

        <!-- Fullscreen Canvas -->
        <div class="flex-1 relative overflow-hidden flex items-center justify-center p-4 touch-none" :class="drawMode ? 'cursor-crosshair' : 'cursor-grab active:cursor-grabbing'">
          <div
            ref="stageRef"
            @pointerdown="onStagePointerDown"
            class="relative max-w-full max-h-full shadow-2xl rounded-2xl overflow-hidden"
            :style="{ transform: `translate(${panX}px, ${panY}px) scale(${zoom})`, transformOrigin: 'center center' }"
          >
            <img
              :src="currentPage.image_url"
              :alt="activeBoard.title"
              draggable="false"
              class="max-h-[82dvh] max-w-[94vw] w-auto h-auto block pointer-events-none"
              :class="showFullColor ? '' : 'grayscale opacity-40'"
            />
            <template v-if="!showFullColor">
              <img
                v-for="it in unlockedPageItems"
                :key="'unlock-fs-' + it.id"
                :src="currentPage.image_url"
                :alt="it.title"
                draggable="false"
                :style="clipPathStyle(it.bbox)"
                class="absolute inset-0 w-full h-full object-cover pointer-events-none"
              />
            </template>

            <button
              v-for="it in pageItems"
              :key="'box-fs-' + it.id"
              type="button"
              @pointerdown.stop
              @click.stop="openItem(it)"
              :style="boxStyle(it.bbox)"
              class="absolute rounded-xl border-2 transition flex items-end justify-start p-1.5 text-left"
              :class="it.is_unlocked ? 'border-emerald-400/90 bg-emerald-500/10' : 'border-amber-400/55 hover:border-amber-300 bg-black/15 hover:bg-amber-400/10'"
            >
              <span class="px-2 py-0.5 rounded-md bg-black/80 text-[11px] font-bold text-white truncate max-w-full">
                {{ it.is_unlocked ? '✅' : it.emoji }} {{ it.title }}
              </span>
            </button>

            <!-- Active Draw Rectangle -->
            <div
              v-if="drawRect"
              :style="boxStyle(drawRect)"
              class="absolute border-2 border-dashed border-sky-400 bg-sky-400/15 rounded-xl pointer-events-none"
            ></div>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Upload Modal -->
    <Teleport to="body">
      <div v-if="showUploadModal" class="fixed inset-0 bg-black/80 backdrop-blur-sm z-[70] flex items-end sm:items-center justify-center p-0 sm:p-4" @click.self="showUploadModal = false">
        <div class="bg-gray-900 border border-white/10 w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-5 sm:p-6 space-y-4">
          <div class="flex items-center justify-between">
            <h2 class="text-lg font-extrabold text-white">🌟 Vision Board hochladen</h2>
            <button type="button" @click="showUploadModal = false" class="w-9 h-9 rounded-xl bg-gray-800 text-gray-300">✕</button>
          </div>

          <div class="flex items-center gap-1.5">
            <button
              v-for="y in quickUploadYears"
              :key="y"
              type="button"
              @click="setUploadYear(y)"
              class="flex-1 py-2 rounded-xl text-xs font-bold border transition"
              :class="uploadYear === y ? 'bg-amber-400/20 border-amber-400/60 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-400'"
            >
              {{ y }}
            </button>
          </div>

          <input
            v-model="uploadTitle"
            placeholder="Titel (z. B. Vision 2026)"
            class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2.5 text-xs text-white"
          />

          <label class="block p-5 rounded-2xl border-2 border-dashed border-gray-700 hover:border-amber-400/60 bg-gray-950/70 text-center cursor-pointer transition space-y-1.5">
            <div class="text-2xl">📄 🖼️</div>
            <p class="text-xs font-bold text-white">
              {{ uploadFile ? uploadFile.name : 'PDF oder Bild (PNG / JPG / WebP) auswählen' }}
            </p>
            <p class="text-[11px] text-gray-400">Max. 30 MB • PDF bis 10 Seiten</p>
            <input type="file" accept=".pdf,application/pdf,image/*" @change="onFileSelected" class="hidden" />
          </label>

          <div v-if="inspecting" class="text-xs text-amber-300 animate-pulse">Prüfe Datei…</div>
          <div v-else-if="inspectInfo" class="p-3 rounded-xl bg-gray-950 border border-gray-800 text-xs space-y-2">
            <div class="flex items-center justify-between text-gray-300">
              <span>{{ inspectInfo.file_type === 'pdf' ? `PDF · ${inspectInfo.page_count} Seite(n)` : 'Bilddatei' }}</span>
              <span :class="inspectInfo.is_landscape ? 'text-emerald-300' : 'text-amber-300'">
                {{ inspectInfo.is_landscape ? '✓ Querformat' : 'Hochformat' }}
              </span>
            </div>
            <label class="flex items-center gap-2 text-gray-300 cursor-pointer">
              <input type="checkbox" :checked="uploadRotate === 90" @change="uploadRotate = $event.target.checked ? 90 : 0" class="accent-amber-400" />
              <span>Um 90° drehen</span>
            </label>
          </div>

          <label class="flex items-center gap-2 text-xs text-gray-300 cursor-pointer">
            <input type="checkbox" v-model="uploadAutoAnalyze" class="accent-amber-400" />
            <span>Direkt mit Gemini Vision analysieren &amp; Ziele vorschlagen</span>
          </label>

          <div class="flex justify-end gap-2">
            <button type="button" @click="showUploadModal = false" class="px-4 py-2 rounded-xl bg-gray-800 text-xs text-gray-300">Abbrechen</button>
            <button
              type="button"
              @click="submitUpload"
              :disabled="!uploadFile || uploading"
              class="px-5 py-2 rounded-xl bg-amber-400 text-gray-950 text-xs font-black disabled:opacity-40"
            >
              {{ uploading ? 'Lade hoch…' : 'Hochladen' }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Manual Draw Box Modal -->
    <Teleport to="body">
      <div v-if="pendingDrawBox" class="fixed inset-0 bg-black/80 backdrop-blur-sm z-[70] flex items-end sm:items-center justify-center p-0 sm:p-4" @click.self="pendingDrawBox = null">
        <div class="bg-gray-900 border border-white/10 w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-5 space-y-3.5 text-xs">
          <h3 class="text-base font-extrabold text-white">✏️ Neuen Bereich speichern</h3>
          <div class="flex gap-2">
            <input v-model="manualForm.emoji" class="w-12 bg-gray-950 border border-gray-800 rounded-xl px-2 py-2 text-center text-base" />
            <input v-model="manualForm.title" placeholder="Wofür steht dieser Bereich?" class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white" />
          </div>
          <select v-model="manualForm.category" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-gray-200">
            <option v-for="c in categories" :key="c">{{ c }}</option>
          </select>
          <select v-model="manualForm.linked_goal_id" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-gray-200">
            <option value="">Optional: mit Ziel verknüpfen…</option>
            <option v-for="g in allGoals" :key="g.goal_id" :value="g.goal_id">{{ g.emoji }} {{ g.title }}</option>
          </select>
          <div class="flex justify-end gap-2">
            <button type="button" @click="pendingDrawBox = null" class="px-3.5 py-2 rounded-xl bg-gray-800 text-gray-300">Abbrechen</button>
            <button type="button" @click="saveManualBox" :disabled="!manualForm.title.trim() || savingManual" class="px-4 py-2 rounded-xl bg-amber-400 text-gray-950 font-black disabled:opacity-40">
              Speichern
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Vision Item Detail Modal -->
    <Teleport to="body">
      <div v-if="selectedItem" class="fixed inset-0 bg-black/80 backdrop-blur-sm z-[70] flex items-end sm:items-center justify-center p-0 sm:p-4" @click.self="selectedItem = null">
        <div class="bg-gray-900 border border-white/10 w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-5 space-y-4 text-xs">
          <div class="flex items-start justify-between gap-3">
            <div class="flex items-center gap-3 min-w-0">
              <img v-if="selectedItem.crop_url" :src="selectedItem.crop_url" class="w-14 h-14 rounded-xl object-cover border border-gray-800 shrink-0" />
              <div class="min-w-0">
                <h3 class="text-base font-extrabold text-white truncate">{{ selectedItem.emoji }} {{ selectedItem.title }}</h3>
                <span class="text-[11px] text-gray-400">{{ selectedItem.category }}</span>
              </div>
            </div>
            <button type="button" @click="selectedItem = null" class="w-9 h-9 rounded-xl bg-gray-800 text-gray-300 shrink-0">✕</button>
          </div>

          <button
            type="button"
            @click="toggleItemAchieved(selectedItem)"
            class="w-full py-2.5 rounded-2xl border font-bold transition min-h-[42px]"
            :class="selectedItem.is_unlocked ? 'bg-emerald-500/20 border-emerald-400/50 text-emerald-200' : 'bg-gray-950 border-gray-800 text-gray-200 hover:border-emerald-500/40'"
          >
            {{ selectedItem.is_unlocked ? '✅ Auf dem Vision Board freigeschaltet!' : '🏆 Als erreicht markieren & farbig freischalten' }}
          </button>

          <div class="space-y-2">
            <div class="flex gap-2">
              <input v-model="itemForm.emoji" class="w-12 bg-gray-950 border border-gray-800 rounded-xl px-2 py-2 text-center text-base" />
              <input v-model="itemForm.title" class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white" />
            </div>
            <select v-model="itemForm.linked_goal_id" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-gray-200">
              <option value="">Kein Ziel verknüpft</option>
              <option v-for="g in allGoals" :key="g.goal_id" :value="g.goal_id">🎯 {{ g.emoji }} {{ g.title }}</option>
            </select>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-gray-800">
            <button type="button" @click="dismissItem(selectedItem)" class="px-3 py-2 rounded-xl bg-rose-500/15 text-rose-300 font-semibold">
              🗑️ Entfernen
            </button>
            <div class="flex items-center gap-2">
              <button
                v-if="!itemForm.linked_goal_id"
                type="button"
                @click="createGoalFromItem"
                :disabled="savingItem"
                class="px-3 py-2 rounded-xl bg-sky-500/20 border border-sky-400/40 text-sky-200 font-bold"
              >
                + Neues Ziel
              </button>
              <button
                type="button"
                @click="saveItemUpdate"
                :disabled="savingItem"
                class="px-4 py-2 rounded-xl bg-amber-400 text-gray-950 font-black"
              >
                Speichern
              </button>
            </div>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>
