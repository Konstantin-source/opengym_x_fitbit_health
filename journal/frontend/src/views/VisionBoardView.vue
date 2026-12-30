<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import confetti from 'canvas-confetti'

const currentYear = new Date().getFullYear()
const basePrefix = (import.meta.env.BASE_URL || '/').replace(/\/$/, '')
function resolveMediaUrl(url) {
  if (!url) return ''
  if (basePrefix && url.startsWith('/api/')) return `${basePrefix}${url}`
  return url
}
const boards = ref([])
const allGoals = ref([])
const activeYear = ref(null)
const activeBoard = ref(null)
const currentPageNo = ref(1)
const loadingList = ref(true)
const loadingBoard = ref(false)
const errMsg = ref('')
const toastMsg = ref('')

// Top-level scope: 'year' | 'overview'
const viewScope = ref('year')

// Elements organization & filters
const itemsViewMode = ref('grouped') // 'grouped' | 'grid' | 'checklist'
const searchQuery = ref('')
const statusFilter = ref('all') // 'all' | 'open' | 'unlocked' | 'linked' | 'unlinked'
const categoryFilter = ref('all') // 'all' | category name
const collapsedCategories = ref({})

// Board Reflection inline editor
const reflectionOpen = ref(false)
const reflectionDraft = ref('')
const savingReflection = ref(false)

// Create / Upload modal
const showUploadModal = ref(false)
const uploadMode = ref('upload') // 'upload' | 'empty'
const uploadYear = ref(currentYear)
const uploadTitle = ref(`Vision ${currentYear}`)
const uploadMotto = ref('')
const uploadFile = ref(null)
const uploadRotate = ref(0)
const uploadAutoAnalyze = ref(true)
const isDragOver = ref(false)
const inspectInfo = ref(null)
const inspecting = ref(false)
const uploading = ref(false)

// Edit board metadata modal
const showEditBoardModal = ref(false)
const editBoardForm = ref({ title: '', motto: '', reflection: '' })
const savingBoardMeta = ref(false)

// Quick add vision modal (no bbox needed)
const showAddVisionModal = ref(false)
const addVisionForm = ref({ title: '', emoji: '🎯', category: 'Persönlich', description: '', linked_goal_id: '' })
const savingAddVision = ref(false)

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
const manualForm = ref({ title: '', emoji: '🎯', category: 'Persönlich', description: '', linked_goal_id: '' })
const savingManual = ref(false)
const stageRef = ref(null)

// Item detail & AI groups
const selectedItem = ref(null)
const itemForm = ref({ title: '', emoji: '🎯', category: 'Persönlich', description: '', linked_goal_id: '', kind: 'count', target_per_week: 2 })
const savingItem = ref(false)
const editableGroups = ref([])
const acceptAllBusy = ref(false)
const carryingOver = ref(false)
let pollTimer = null

const CATEGORY_META = {
  Sport: { emoji: '🏋️', badge: 'bg-emerald-500/15 border-emerald-400/35 text-emerald-200', bar: 'bg-emerald-400' },
  Gesundheit: { emoji: '💚', badge: 'bg-teal-500/15 border-teal-400/35 text-teal-200', bar: 'bg-teal-400' },
  Karriere: { emoji: '💼', badge: 'bg-sky-500/15 border-sky-400/35 text-sky-200', bar: 'bg-sky-400' },
  Finanzen: { emoji: '💰', badge: 'bg-amber-500/15 border-amber-400/35 text-amber-200', bar: 'bg-amber-400' },
  Uni: { emoji: '🎓', badge: 'bg-indigo-500/15 border-indigo-400/35 text-indigo-200', bar: 'bg-indigo-400' },
  Projekt: { emoji: '🚀', badge: 'bg-violet-500/15 border-violet-400/35 text-violet-200', bar: 'bg-violet-400' },
  Sozial: { emoji: '👥', badge: 'bg-pink-500/15 border-pink-400/35 text-pink-200', bar: 'bg-pink-400' },
  Reisen: { emoji: '✈️', badge: 'bg-cyan-500/15 border-cyan-400/35 text-cyan-200', bar: 'bg-cyan-400' },
  Persönlich: { emoji: '🌟', badge: 'bg-amber-500/15 border-amber-400/35 text-amber-200', bar: 'bg-amber-400' },
}
const DEFAULT_CATEGORIES = Object.keys(CATEGORY_META)

function getCategoryMeta(cat) {
  return CATEGORY_META[cat] || { emoji: '📌', badge: 'bg-gray-800 border-gray-700 text-gray-200', bar: 'bg-amber-400' }
}

const allCategoryOptions = computed(() => {
  const seen = new Set(DEFAULT_CATEGORIES)
  for (const it of activeBoard.value?.items || []) {
    if (it.category) seen.add(it.category)
  }
  return Array.from(seen)
})

const quickUploadYears = computed(() => [
  currentYear - 2,
  currentYear - 1,
  currentYear,
  currentYear + 1,
  currentYear + 2,
])

function boardExistsForYear(y) {
  return boards.value.some((b) => b.year === y)
}

function showToast(msg) {
  toastMsg.value = msg
  setTimeout(() => {
    if (toastMsg.value === msg) toastMsg.value = ''
  }, 4500)
}

function burstUnlockConfetti() {
  try {
    confetti({
      particleCount: 55,
      spread: 60,
      origin: { y: 0.65 },
      colors: ['#fbbf24', '#34d399', '#38bdf8', '#a78bfa'],
    })
  } catch {}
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

watch(
  () => activeBoard.value?.year,
  () => {
    reflectionDraft.value = activeBoard.value?.reflection || ''
    categoryFilter.value = 'all'
    statusFilter.value = 'all'
    searchQuery.value = ''
    collapsedCategories.value = {}
  }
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
  if (activeBoard.value?.stats) {
    return activeBoard.value.stats
  }
  const list = activeBoard.value?.items || []
  const unlocked = list.filter((i) => i.is_unlocked).length
  const linked = list.filter((i) => Boolean(i.linked_goal_id)).length
  return {
    total: list.length,
    unlocked,
    linked,
    progress_pct: list.length ? Math.round((unlocked / list.length) * 100) : 0,
  }
})

const overviewStats = computed(() => {
  const years = boards.value.length
  const total = boards.value.reduce((acc, b) => acc + (b.item_count || 0), 0)
  const unlocked = boards.value.reduce((acc, b) => acc + (b.unlocked_count || 0), 0)
  return {
    years,
    total,
    unlocked,
    pct: total ? Math.round((unlocked / total) * 100) : 0,
  }
})

const categoryChips = computed(() => {
  const map = new Map()
  for (const it of activeBoard.value?.items || []) {
    const c = it.category || 'Persönlich'
    const entry = map.get(c) || { category: c, total: 0, unlocked: 0 }
    entry.total += 1
    if (it.is_unlocked) entry.unlocked += 1
    map.set(c, entry)
  }
  return Array.from(map.values()).sort((a, b) => b.total - a.total || a.category.localeCompare(b.category, 'de'))
})

const filteredItems = computed(() => {
  const list = activeBoard.value?.items || []
  const q = searchQuery.value.trim().toLowerCase()
  return list.filter((it) => {
    if (categoryFilter.value !== 'all' && (it.category || 'Persönlich') !== categoryFilter.value) {
      return false
    }
    if (statusFilter.value === 'open' && it.is_unlocked) return false
    if (statusFilter.value === 'unlocked' && !it.is_unlocked) return false
    if (statusFilter.value === 'linked' && !it.linked_goal_id) return false
    if (statusFilter.value === 'unlinked' && it.linked_goal_id) return false
    if (q) {
      const hay = `${it.title || ''} ${it.description || ''} ${it.category || ''} ${it.group_area || ''} ${it.linked_goal_title || ''}`.toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

const groupedFilteredItems = computed(() => {
  const map = new Map()
  for (const it of filteredItems.value) {
    const cat = it.category || 'Persönlich'
    if (!map.has(cat)) {
      map.set(cat, { category: cat, items: [], unlocked: 0 })
    }
    const bucket = map.get(cat)
    bucket.items.push(it)
    if (it.is_unlocked) bucket.unlocked += 1
  }
  return Array.from(map.values()).sort((a, b) => {
    if (b.items.length !== a.items.length) return b.items.length - a.items.length
    return a.category.localeCompare(b.category, 'de')
  })
})

const hasActiveFilters = computed(() => {
  return categoryFilter.value !== 'all' || statusFilter.value !== 'all' || searchQuery.value.trim().length > 0
})

function resetFilters() {
  categoryFilter.value = 'all'
  statusFilter.value = 'all'
  searchQuery.value = ''
}

function toggleCategoryCollapse(cat) {
  collapsedCategories.value = {
    ...collapsedCategories.value,
    [cat]: !collapsedCategories.value[cat],
  }
}

function isBoxDimmed(it) {
  if (categoryFilter.value === 'all') return false
  return (it.category || 'Persönlich') !== categoryFilter.value
}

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

function syncBoardSummary(boardData) {
  if (!boardData) return
  const idx = boards.value.findIndex((b) => b.year === boardData.year)
  const total = boardData.stats?.total ?? (boardData.items?.length || 0)
  const unlocked = boardData.stats?.unlocked ?? (boardData.items?.filter((i) => i.is_unlocked).length || 0)
  const linked = boardData.stats?.linked ?? (boardData.items?.filter((i) => Boolean(i.linked_goal_id)).length || 0)
  const pct = boardData.stats?.progress_pct ?? (total ? Math.round((unlocked / total) * 100) : 0)
  const summary = {
    id: boardData.id,
    year: boardData.year,
    title: boardData.title,
    motto: boardData.motto || '',
    reflection: boardData.reflection || '',
    page_count: boardData.page_count || 0,
    analysis_status: boardData.analysis_status || 'none',
    item_count: total,
    unlocked_count: unlocked,
    linked_count: linked,
    progress_pct: pct,
    themes: boardData.themes || [],
    categories: boardData.categories || [],
    thumb_url: boardData.pages?.[0]?.thumb_url || null,
  }
  if (idx >= 0) {
    boards.value[idx] = { ...boards.value[idx], ...summary }
  } else {
    boards.value.push(summary)
    boards.value.sort((a, b) => b.year - a.year)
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
        await selectYear(target, false)
      } else {
        activeYear.value = null
        activeBoard.value = null
      }
    }
  } finally {
    loadingList.value = false
  }
}

async function selectYear(year, switchToYearView = true) {
  activeYear.value = year
  if (switchToYearView) viewScope.value = 'year'
  errMsg.value = ''
  loadingBoard.value = true
  resetZoom()
  try {
    const res = await fetch(`/api/vision-boards/${year}`)
    if (res.ok) {
      const data = await res.json()
      activeBoard.value = data
      reflectionDraft.value = data.reflection || ''
      currentPageNo.value = data.pages?.[0]?.page_no || 1
      syncBoardSummary(data)
      if (data.analysis_status === 'running') {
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
    if (activeYear.value === year) {
      activeBoard.value = data
      syncBoardSummary(data)
    }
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

function suggestNextYear() {
  if (!boards.value.some((b) => b.year === currentYear)) return currentYear
  if (!boards.value.some((b) => b.year === currentYear + 1)) return currentYear + 1
  const maxYear = Math.max(...boards.value.map((b) => b.year))
  return maxYear + 1
}

function openUpload(presetYear = null, mode = 'upload') {
  const y = presetYear ?? suggestNextYear()
  const existing = boards.value.find((b) => b.year === y)
  uploadMode.value = mode
  uploadYear.value = y
  uploadTitle.value = existing?.title || `Vision ${y}`
  uploadMotto.value = existing?.motto || ''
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
  const existing = boards.value.find((b) => b.year === y)
  if (existing) {
    uploadTitle.value = existing.title
    uploadMotto.value = existing.motto || ''
  } else if (!uploadTitle.value.trim() || uploadTitle.value === prevDefault) {
    uploadTitle.value = `Vision ${y}`
  }
}

async function processSelectedFile(file) {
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

async function onFileSelected(ev) {
  const file = ev.target.files?.[0]
  await processSelectedFile(file)
}

async function onFileDropped(ev) {
  isDragOver.value = false
  const file = ev.dataTransfer?.files?.[0]
  await processSelectedFile(file)
}

async function submitUpload() {
  if (uploading.value) return
  const yearNum = Number(uploadYear.value)
  if (!Number.isInteger(yearNum) || yearNum < 2000 || yearNum > 2100) {
    errMsg.value = 'Bitte ein gültiges Jahr zwischen 2000 und 2100 eingeben.'
    return
  }

  if (uploadMode.value === 'empty') {
    uploading.value = true
    errMsg.value = ''
    try {
      const res = await fetch('/api/vision-boards/empty', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          year: yearNum,
          title: uploadTitle.value.trim() || `Vision ${yearNum}`,
          motto: uploadMotto.value.trim(),
        }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || 'Jahres-Board konnte nicht angelegt werden.')
      }
      const board = await res.json()
      showUploadModal.value = false
      activeYear.value = board.year
      activeBoard.value = board
      viewScope.value = 'year'
      currentPageNo.value = board.pages?.[0]?.page_no || 1
      syncBoardSummary(board)
      showToast(`✨ Digitales Vision Board für ${board.year} angelegt!`)
    } catch (e) {
      errMsg.value = e.message
    } finally {
      uploading.value = false
    }
    return
  }

  if (!uploadFile.value) return
  uploading.value = true
  errMsg.value = ''
  try {
    const fd = new FormData()
    fd.append('year', String(yearNum))
    fd.append('title', uploadTitle.value.trim() || `Vision ${yearNum}`)
    fd.append('motto', uploadMotto.value.trim())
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
    viewScope.value = 'year'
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

function openEditBoard() {
  if (!activeBoard.value) return
  editBoardForm.value = {
    title: activeBoard.value.title || `Vision ${activeBoard.value.year}`,
    motto: activeBoard.value.motto || '',
    reflection: activeBoard.value.reflection || '',
  }
  showEditBoardModal.value = true
}

async function saveBoardMeta(payloadOverride = null) {
  if (!activeBoard.value || savingBoardMeta.value) return
  savingBoardMeta.value = true
  try {
    const body = payloadOverride || {
      title: editBoardForm.value.title.trim() || activeBoard.value.title,
      motto: editBoardForm.value.motto.trim(),
      reflection: editBoardForm.value.reflection.trim(),
    }
    const res = await fetch(`/api/vision-boards/${activeBoard.value.year}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    if (res.ok) {
      const data = await res.json()
      activeBoard.value = data
      reflectionDraft.value = data.reflection || ''
      syncBoardSummary(data)
      showEditBoardModal.value = false
      showToast('✓ Vision Board aktualisiert.')
    }
  } finally {
    savingBoardMeta.value = false
  }
}

async function saveReflection() {
  if (!activeBoard.value || savingReflection.value) return
  savingReflection.value = true
  try {
    const res = await fetch(`/api/vision-boards/${activeBoard.value.year}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reflection: reflectionDraft.value.trim() }),
    })
    if (res.ok) {
      const data = await res.json()
      activeBoard.value = data
      syncBoardSummary(data)
      showToast('📝 Jahres-Reflexion gespeichert.')
    }
  } finally {
    savingReflection.value = false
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
    const data = await res.json()
    activeBoard.value = data
    syncBoardSummary(data)
    showToast('↻ Vision Board um 90° gedreht.')
  }
}

async function deleteBoard() {
  if (!activeBoard.value) return
  if (!confirm(`Vision Board „${activeBoard.value.title}“ (${activeBoard.value.year}) wirklich löschen?`)) return
  const res = await fetch(`/api/vision-boards/${activeBoard.value.year}`, { method: 'DELETE' })
  if (res.ok) {
    showFullscreen.value = false
    showToast('🗑️ Vision Board gelöscht.')
    await loadBoards()
  }
}

async function acceptAllSelectedGroups() {
  if (!activeBoard.value || acceptAllBusy.value) return
  const chosen = pendingGroups.value.filter((g) => g.selected)
  if (!chosen.length) return
  acceptAllBusy.value = true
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
      syncBoardSummary(data.board)
      await loadGoals()
      showToast(`✅ ${data.created_count + data.linked_count} Ziele übernommen!`)
    }
  } finally {
    acceptAllBusy.value = false
  }
}

async function carryOverOpenItems() {
  if (!activeBoard.value || carryingOver.value) return
  const targetYear = activeBoard.value.year + 1
  carryingOver.value = true
  errMsg.value = ''
  try {
    const res = await fetch(`/api/vision-boards/${activeBoard.value.year}/carry-over`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_year: targetYear }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Übernahme fehlgeschlagen.')
    }
    const data = await res.json()
    syncBoardSummary(data.board)
    await selectYear(data.target_year, true)
    if (data.copied_count > 0) {
      showToast(`➡️ ${data.copied_count} offene Vision(en) nach ${data.target_year} übernommen!`)
    } else {
      showToast(`Alle offenen Visionen sind bereits in ${data.target_year} vorhanden.`)
    }
  } catch (e) {
    errMsg.value = e.message
  } finally {
    carryingOver.value = false
  }
}

// Quick add vision modal
function openAddVision(presetCategory = 'Persönlich') {
  addVisionForm.value = {
    title: '',
    emoji: getCategoryMeta(presetCategory).emoji,
    category: presetCategory,
    description: '',
    linked_goal_id: '',
  }
  showAddVisionModal.value = true
}

async function saveQuickVision() {
  if (!activeBoard.value || !addVisionForm.value.title.trim() || savingAddVision.value) return
  savingAddVision.value = true
  try {
    const res = await fetch('/api/vision-items', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        year: activeBoard.value.year,
        page_no: currentPageNo.value || 1,
        title: addVisionForm.value.title.trim(),
        description: addVisionForm.value.description.trim(),
        emoji: addVisionForm.value.emoji || '🎯',
        category: addVisionForm.value.category || 'Persönlich',
        linked_goal_id: addVisionForm.value.linked_goal_id || null,
      }),
    })
    if (res.ok) {
      const data = await res.json()
      activeBoard.value = data
      syncBoardSummary(data)
      showAddVisionModal.value = false
      showToast('✨ Neue Vision hinzugefügt!')
    }
  } finally {
    savingAddVision.value = false
  }
}

// Item detail modal
function openItem(it) {
  selectedItem.value = it
  itemForm.value = {
    title: it.title || '',
    emoji: it.emoji || '🎯',
    category: it.category || 'Persönlich',
    description: it.description || '',
    linked_goal_id: it.linked_goal_id || '',
    kind: it.suggestion?.kind || 'count',
    target_per_week: it.suggestion?.target_per_week || 2,
  }
}

async function toggleItemAchieved(it) {
  const nextAchieved = !it.is_achieved
  const res = await fetch(`/api/vision-items/${it.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ is_achieved: nextAchieved }),
  })
  if (res.ok) {
    const data = await res.json()
    activeBoard.value = data
    syncBoardSummary(data)
    if (selectedItem.value?.id === it.id) {
      selectedItem.value = data.items.find((x) => x.id === it.id) || null
    }
    if (nextAchieved) {
      burstUnlockConfetti()
      showToast(`🎉 „${it.title}“ freigeschaltet!`)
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
        description: itemForm.value.description,
        linked_goal_id: itemForm.value.linked_goal_id || null,
      }),
    })
    if (res.ok) {
      const data = await res.json()
      activeBoard.value = data
      syncBoardSummary(data)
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
      const data = await res.json()
      activeBoard.value = data
      syncBoardSummary(data)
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
    const data = await res.json()
    activeBoard.value = data
    syncBoardSummary(data)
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
      manualForm.value = { title: '', emoji: '🎯', category: 'Persönlich', description: '', linked_goal_id: '' }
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
        description: manualForm.value.description.trim(),
        emoji: manualForm.value.emoji || '🎯',
        category: manualForm.value.category,
        bbox: pendingDrawBox.value,
        linked_goal_id: manualForm.value.linked_goal_id || null,
      }),
    })
    if (res.ok) {
      const data = await res.json()
      activeBoard.value = data
      syncBoardSummary(data)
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
        <h1 class="text-2xl font-black text-white tracking-tight flex flex-wrap items-center gap-2">
          <span>🌟 Vision Boards</span>
          <span
            v-if="viewScope === 'year' && activeBoard"
            class="px-2.5 py-0.5 rounded-full text-xs font-mono bg-amber-500/15 border border-amber-400/35 text-amber-200"
          >
            {{ statsCounts.unlocked }}/{{ statsCounts.total }} freigeschaltet
          </span>
          <span
            v-else-if="boards.length"
            class="px-2.5 py-0.5 rounded-full text-xs font-mono bg-amber-500/15 border border-amber-400/35 text-amber-200"
          >
            {{ overviewStats.years }} Jahr(e) · {{ overviewStats.pct }}%
          </span>
        </h1>
        <p class="text-xs text-gray-400 mt-0.5">
          Für jedes Jahr ein eigenes, nach Lebensbereichen gegliedertes Vision Board – mit Collage, Motto, Zielen &amp; Reflexion.
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <div
          v-if="boards.length"
          class="inline-flex items-center rounded-2xl bg-gray-900 border border-gray-800 p-1 text-xs font-bold"
        >
          <button
            type="button"
            @click="viewScope = 'overview'"
            class="px-3 py-1.5 rounded-xl transition min-h-[34px]"
            :class="viewScope === 'overview' ? 'bg-amber-400/20 text-amber-200 border border-amber-400/40' : 'text-gray-400 hover:text-white border border-transparent'"
          >
            📅 Alle Jahre
          </button>
          <button
            type="button"
            @click="viewScope = 'year'"
            class="px-3 py-1.5 rounded-xl transition min-h-[34px]"
            :class="viewScope === 'year' ? 'bg-amber-400/20 text-amber-200 border border-amber-400/40' : 'text-gray-400 hover:text-white border border-transparent'"
          >
            🌟 {{ activeYear || currentYear }}
          </button>
        </div>

        <button
          v-if="viewScope === 'year' && activeBoard && currentPage"
          type="button"
          @click="showFullscreen = true"
          class="px-3.5 py-2 rounded-2xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-400/45 text-amber-200 text-xs font-extrabold min-h-[42px] flex items-center gap-1.5 transition"
        >
          <span>🖥️</span>
          <span class="hidden sm:inline">Vollbild</span>
        </button>

        <button
          type="button"
          @click="openUpload(null, 'upload')"
          class="px-4 py-2 rounded-2xl bg-amber-400 text-gray-950 text-xs font-black min-h-[42px] shadow-lg"
        >
          + Neues Jahr / Upload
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

    <!-- Empty State (no boards at all) -->
    <div v-if="!loadingList && !boards.length" class="bg-gray-900/60 border border-dashed border-gray-800 rounded-3xl p-8 sm:p-12 text-center space-y-4">
      <div class="text-5xl">🌟</div>
      <div class="space-y-1.5">
        <h2 class="text-lg font-extrabold text-white">Starte dein erstes Jahres-Visionboard</h2>
        <p class="text-xs text-gray-400 max-w-md mx-auto leading-relaxed">
          Lade eine Collage als <b>PDF</b> oder <b>Bild</b> hoch (Gemini erkennt &amp; gliedert deine Bereiche automatisch) oder starte direkt <b>digital ohne Bild</b> mit strukturierten Karten nach Lebensbereichen.
        </p>
      </div>
      <div class="flex flex-wrap items-center justify-center gap-2.5 pt-1">
        <button
          type="button"
          @click="openUpload(currentYear, 'upload')"
          class="px-5 py-2.5 rounded-2xl bg-amber-400 text-gray-950 text-xs font-black min-h-[44px]"
        >
          📄 PDF / Bild hochladen
        </button>
        <button
          type="button"
          @click="openUpload(currentYear, 'empty')"
          class="px-5 py-2.5 rounded-2xl bg-gray-800 hover:bg-gray-700 border border-gray-700 text-white text-xs font-bold min-h-[44px]"
        >
          ✨ Digital starten ({{ currentYear }})
        </button>
      </div>
    </div>

    <!-- ========================================================= -->
    <!-- OVERVIEW / MULTI-YEAR GALLERY                             -->
    <!-- ========================================================= -->
    <template v-else-if="viewScope === 'overview'">
      <!-- Overall Multi-Year Stats Bar -->
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
        <div class="bg-gray-900 border border-gray-800 rounded-2xl p-3.5">
          <div class="text-[11px] text-gray-400">Jahres-Boards</div>
          <div class="text-xl font-black text-white mt-0.5 tabular-nums">{{ overviewStats.years }}</div>
        </div>
        <div class="bg-gray-900 border border-gray-800 rounded-2xl p-3.5">
          <div class="text-[11px] text-gray-400">Visionen gesamt</div>
          <div class="text-xl font-black text-amber-300 mt-0.5 tabular-nums">{{ overviewStats.total }}</div>
        </div>
        <div class="bg-gray-900 border border-gray-800 rounded-2xl p-3.5">
          <div class="text-[11px] text-gray-400">Freigeschaltet</div>
          <div class="text-xl font-black text-emerald-300 mt-0.5 tabular-nums">{{ overviewStats.unlocked }}</div>
        </div>
        <div class="bg-gray-900 border border-gray-800 rounded-2xl p-3.5">
          <div class="text-[11px] text-gray-400">Gesamt-Quote</div>
          <div class="text-xl font-black text-sky-300 mt-0.5 tabular-nums">{{ overviewStats.pct }}%</div>
        </div>
      </div>

      <!-- Multi-Year Cards Grid -->
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        <div
          v-for="b in boards"
          :key="'ov-' + b.year"
          @click="selectYear(b.year, true)"
          class="bg-gray-900 border border-gray-800 hover:border-amber-400/55 rounded-3xl overflow-hidden cursor-pointer transition group flex flex-col shadow-lg"
        >
          <!-- Thumbnail or Stylized Digital Cover -->
          <div class="relative aspect-[16/9] bg-gray-950 overflow-hidden">
            <img
              v-if="b.thumb_url"
              :src="resolveMediaUrl(b.thumb_url)"
              :alt="b.title"
              class="w-full h-full object-cover group-hover:scale-105 transition duration-500"
            />
            <div
              v-else
              class="w-full h-full bg-gradient-to-br from-amber-500/20 via-gray-900 to-emerald-500/15 flex flex-col items-center justify-center p-5 text-center"
            >
              <span class="text-4xl font-black tracking-tight text-amber-200/90 font-mono">{{ b.year }}</span>
              <span class="text-xs text-gray-300 mt-1 line-clamp-2 max-w-[85%]">
                {{ b.motto || 'Digitales Jahres-Visionboard' }}
              </span>
            </div>

            <div class="absolute top-3 left-3 px-2.5 py-1 rounded-full bg-black/75 border border-amber-400/40 text-amber-200 text-xs font-mono font-black backdrop-blur-md">
              {{ b.year }}
            </div>
            <div
              v-if="b.page_count > 1"
              class="absolute top-3 right-3 px-2 py-0.5 rounded-full bg-black/75 border border-gray-700 text-gray-200 text-[10px] font-bold backdrop-blur-md"
            >
              {{ b.page_count }} Seiten
            </div>
            <div
              v-else-if="!b.thumb_url"
              class="absolute top-3 right-3 px-2 py-0.5 rounded-full bg-black/60 border border-gray-700 text-gray-300 text-[10px] font-semibold"
            >
              Digital
            </div>
          </div>

          <!-- Card Body -->
          <div class="p-4 flex-1 flex flex-col justify-between gap-3">
            <div class="space-y-1.5">
              <div class="flex items-start justify-between gap-2">
                <h2 class="text-base font-extrabold text-white group-hover:text-amber-200 transition truncate">
                  {{ b.title }}
                </h2>
                <span class="text-[11px] font-mono font-bold text-emerald-300 shrink-0 tabular-nums">
                  {{ b.progress_pct || 0 }}%
                </span>
              </div>
              <p v-if="b.motto" class="text-xs text-amber-200/80 italic line-clamp-2">„{{ b.motto }}“</p>
              <p v-else-if="b.themes?.length" class="text-[11px] text-gray-400 line-clamp-1">
                {{ b.themes.join(' · ') }}
              </p>
            </div>

            <div class="space-y-2.5">
              <!-- Progress bar -->
              <div class="space-y-1">
                <div class="h-1.5 rounded-full bg-gray-800 overflow-hidden">
                  <div
                    class="h-full rounded-full bg-gradient-to-r from-amber-400 to-emerald-400 transition-all duration-500"
                    :style="{ width: `${b.progress_pct || 0}%` }"
                  ></div>
                </div>
                <div class="flex items-center justify-between text-[11px] text-gray-400 tabular-nums">
                  <span>{{ b.unlocked_count || 0 }} / {{ b.item_count || 0 }} freigeschaltet</span>
                  <span>{{ b.linked_count || 0 }} mit Ziel</span>
                </div>
              </div>

              <!-- Top Categories -->
              <div v-if="b.categories?.length" class="flex flex-wrap gap-1">
                <span
                  v-for="cat in b.categories.slice(0, 4)"
                  :key="b.year + '-' + cat.category"
                  class="px-2 py-0.5 rounded-lg text-[10px] font-semibold border"
                  :class="getCategoryMeta(cat.category).badge"
                >
                  {{ getCategoryMeta(cat.category).emoji }} {{ cat.category }} ({{ cat.total }})
                </span>
              </div>
            </div>
          </div>
        </div>

        <!-- Add New Year Dashed Card -->
        <button
          type="button"
          @click="openUpload(suggestNextYear(), 'upload')"
          class="min-h-[240px] bg-gray-900/40 hover:bg-gray-900/80 border-2 border-dashed border-gray-800 hover:border-amber-400/50 rounded-3xl p-6 flex flex-col items-center justify-center gap-2 text-center transition"
        >
          <span class="w-12 h-12 rounded-2xl bg-amber-400/15 border border-amber-400/35 text-amber-300 flex items-center justify-center text-2xl font-black">+</span>
          <span class="text-sm font-extrabold text-white">Neues Jahres-Visionboard</span>
          <span class="text-xs text-gray-400 max-w-[220px]">
            Z. B. für {{ suggestNextYear() }} hochladen oder digital nach Lebensbereichen aufbauen
          </span>
        </button>
      </div>
    </template>

    <!-- ========================================================= -->
    <!-- SINGLE YEAR STRUCTURED VIEW                               -->
    <!-- ========================================================= -->
    <template v-else-if="activeBoard">
      <!-- Horizontal Year Strip -->
      <div class="flex items-center gap-2 overflow-x-auto no-scrollbar pb-1">
        <button
          v-for="b in boards"
          :key="b.year"
          type="button"
          @click="selectYear(b.year, true)"
          class="px-3.5 py-2 rounded-2xl text-xs font-bold border transition shrink-0 min-h-[40px] flex items-center gap-2"
          :class="activeYear === b.year ? 'bg-amber-400/20 border-amber-400/55 text-amber-200' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
        >
          <span class="font-mono font-black">{{ b.year }}</span>
          <span class="hidden sm:inline truncate max-w-[120px]">{{ b.title }}</span>
          <span
            class="px-1.5 py-0.5 rounded-md text-[10px] font-mono tabular-nums"
            :class="activeYear === b.year ? 'bg-amber-400/20 text-amber-100' : 'bg-gray-950 text-gray-400'"
          >
            {{ b.unlocked_count || 0 }}/{{ b.item_count || 0 }}
          </span>
        </button>
        <button
          type="button"
          @click="openUpload(suggestNextYear(), 'empty')"
          class="px-3 py-2 rounded-2xl text-xs font-bold border border-dashed border-gray-700 hover:border-amber-400/50 text-gray-400 hover:text-amber-200 transition shrink-0 min-h-[40px]"
        >
          + Jahr
        </button>
      </div>

      <!-- Year Hero & Progress Card -->
      <div class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-5 space-y-4">
        <div class="flex flex-col md:flex-row md:items-start justify-between gap-3">
          <div class="space-y-1.5 min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <span class="px-2.5 py-0.5 rounded-full bg-amber-400/15 border border-amber-400/40 text-amber-200 text-xs font-mono font-black">
                {{ activeBoard.year }}
              </span>
              <h2 class="text-xl font-black text-white tracking-tight truncate">{{ activeBoard.title }}</h2>
              <button
                type="button"
                @click="openEditBoard"
                class="px-2.5 py-1 rounded-xl bg-gray-950 hover:bg-gray-800 border border-gray-800 text-[11px] font-semibold text-gray-300 transition"
                title="Titel, Motto & Reflexion bearbeiten"
              >
                ✏️ Bearbeiten
              </button>
              <button
                v-if="statsCounts.total > statsCounts.unlocked"
                type="button"
                :disabled="carryingOver"
                @click="carryOverOpenItems"
                class="px-2.5 py-1 rounded-xl bg-sky-500/15 hover:bg-sky-500/25 border border-sky-400/35 text-[11px] font-bold text-sky-200 transition disabled:opacity-50"
                :title="`Offene Visionen ins Jahr ${activeBoard.year + 1} übernehmen`"
              >
                {{ carryingOver ? '⏳ Übernehme…' : `➡️ Offene nach ${activeBoard.year + 1}` }}
              </button>
            </div>
            <p v-if="activeBoard.motto" class="text-sm text-amber-200/90 italic">„{{ activeBoard.motto }}“</p>
            <button
              v-else
              type="button"
              @click="openEditBoard"
              class="text-xs text-gray-400 hover:text-amber-300 transition"
            >
              + Jahres-Motto hinzufügen…
            </button>
            <div v-if="activeBoard.themes?.length" class="flex flex-wrap gap-1.5 pt-1">
              <span
                v-for="t in activeBoard.themes"
                :key="t"
                class="px-2.5 py-0.5 rounded-full bg-violet-500/15 border border-violet-400/30 text-[11px] text-violet-200"
              >
                {{ t }}
              </span>
            </div>
          </div>

          <!-- 4 Compact KPI Pills -->
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 shrink-0">
            <div class="px-3 py-2 rounded-2xl bg-gray-950 border border-gray-800 text-center min-w-[78px]">
              <div class="text-base font-black text-white tabular-nums">{{ statsCounts.total }}</div>
              <div class="text-[10px] text-gray-400">Visionen</div>
            </div>
            <div class="px-3 py-2 rounded-2xl bg-gray-950 border border-gray-800 text-center min-w-[78px]">
              <div class="text-base font-black text-emerald-300 tabular-nums">{{ statsCounts.unlocked }}</div>
              <div class="text-[10px] text-gray-400">Erreicht</div>
            </div>
            <div class="px-3 py-2 rounded-2xl bg-gray-950 border border-gray-800 text-center min-w-[78px]">
              <div class="text-base font-black text-sky-300 tabular-nums">{{ statsCounts.linked }}</div>
              <div class="text-[10px] text-gray-400">Mit Ziel</div>
            </div>
            <div class="px-3 py-2 rounded-2xl bg-gray-950 border border-gray-800 text-center min-w-[78px]">
              <div class="text-base font-black text-amber-300 tabular-nums">{{ categoryChips.length }}</div>
              <div class="text-[10px] text-gray-400">Bereiche</div>
            </div>
          </div>
        </div>

        <!-- Visual Progress Bar -->
        <div class="space-y-1.5">
          <div class="flex items-center justify-between text-[11px]">
            <span class="font-semibold text-gray-300">Jahres-Fortschritt</span>
            <span class="font-mono font-bold text-amber-200 tabular-nums">{{ statsCounts.progress_pct }}%</span>
          </div>
          <div class="h-2.5 rounded-full bg-gray-950 border border-gray-800 overflow-hidden">
            <div
              class="h-full rounded-full bg-gradient-to-r from-amber-400 via-emerald-400 to-cyan-400 transition-all duration-500"
              :style="{ width: `${statsCounts.progress_pct}%` }"
            ></div>
          </div>
        </div>
      </div>

      <!-- Board Canvas OR Digital-Only Prompt -->
      <template v-if="currentPage">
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
            <button
              type="button"
              @click="openUpload(activeBoard.year, 'upload')"
              class="px-3 py-1.5 rounded-xl bg-gray-950 hover:bg-gray-800 border border-gray-800 text-gray-300 font-semibold min-h-[36px]"
              title="PDF oder Bild für dieses Jahr ersetzen"
            >
              📤 Bild ersetzen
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

        <!-- Scroll-Safe Board Preview Card -->
        <div class="bg-gray-900 border border-gray-800 rounded-3xl overflow-hidden shadow-2xl">
          <div class="relative w-full bg-gray-950 cursor-pointer group" @click="showFullscreen = true">
            <img
              :src="resolveMediaUrl(currentPage.image_url)"
              :alt="activeBoard.title"
              class="w-full h-auto block transition duration-300"
              :class="showFullColor ? '' : 'grayscale opacity-40'"
            />
            <template v-if="!showFullColor">
              <img
                v-for="it in unlockedPageItems"
                :key="'unlock-prev-' + it.id"
                :src="resolveMediaUrl(currentPage.image_url)"
                :alt="it.title"
                :style="clipPathStyle(it.bbox)"
                class="absolute inset-0 w-full h-full object-cover pointer-events-none"
              />
            </template>
            <button
              v-for="it in pageItems"
              :key="'box-prev-' + it.id"
              type="button"
              @click.stop="openItem(it)"
              :style="boxStyle(it.bbox)"
              class="absolute rounded-xl border-2 transition flex items-end justify-start p-1.5 text-left"
              :class="[
                it.is_unlocked ? 'border-emerald-400/80 bg-emerald-500/10' : 'border-amber-400/45 hover:border-amber-300 bg-black/15 hover:bg-amber-400/10',
                isBoxDimmed(it) ? 'opacity-20' : 'opacity-100',
              ]"
            >
              <span class="px-2 py-0.5 rounded-md bg-black/75 backdrop-blur-sm text-[10px] font-bold text-white truncate max-w-full">
                {{ it.is_unlocked ? '✅' : it.emoji }} {{ it.title }}
              </span>
            </button>

            <div class="absolute bottom-3 right-3 px-3 py-1.5 rounded-full bg-black/75 border border-amber-400/40 text-amber-200 text-xs font-bold backdrop-blur-md opacity-90 group-hover:opacity-100">
              🖥️ Tippen für Vollbild, Zoom &amp; Zeichnen
            </div>
            <div
              v-if="categoryFilter !== 'all'"
              class="absolute top-3 left-3 px-3 py-1 rounded-full bg-black/80 border border-amber-400/45 text-amber-200 text-[11px] font-bold backdrop-blur-md"
            >
              Filter aktiv: {{ getCategoryMeta(categoryFilter).emoji }} {{ categoryFilter }}
            </div>
          </div>
        </div>
      </template>

      <!-- Clean prompt when year board has no PDF/image yet -->
      <div
        v-else
        class="bg-gray-900/70 border border-dashed border-gray-800 rounded-3xl p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
      >
        <div class="flex items-center gap-3">
          <div class="w-11 h-11 rounded-2xl bg-amber-400/15 border border-amber-400/35 flex items-center justify-center text-xl shrink-0">
            🖼️
          </div>
          <div>
            <div class="text-sm font-extrabold text-white">Digitales Board ohne Bild</div>
            <div class="text-xs text-gray-400">
              Du kannst jederzeit eine Collage (PDF/Bild) hochladen – deine bisherigen Karten bleiben erhalten.
            </div>
          </div>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <button
            type="button"
            @click="openUpload(activeBoard.year, 'upload')"
            class="px-3.5 py-2 rounded-xl bg-amber-400/20 hover:bg-amber-400/30 border border-amber-400/45 text-amber-200 text-xs font-bold min-h-[38px]"
          >
            📄 PDF / Bild ergänzen
          </button>
          <button
            type="button"
            @click="deleteBoard"
            class="px-2.5 py-2 rounded-xl bg-gray-950 hover:bg-rose-500/20 border border-gray-800 text-gray-400 hover:text-rose-300 text-xs min-h-[38px]"
            title="Vision Board löschen"
          >
            🗑️
          </button>
        </div>
      </div>

      <!-- AI Summary & Group Suggestions -->
      <div v-if="activeBoard.ai_summary || pendingGroups.length" class="bg-gray-900 border border-violet-500/30 rounded-3xl p-4 sm:p-5 space-y-3.5">
        <div v-if="activeBoard.ai_summary" class="space-y-1.5">
          <h2 class="text-xs font-extrabold uppercase tracking-wider text-violet-300">✨ KI-Zusammenfassung</h2>
          <p class="text-xs text-gray-200 leading-relaxed">{{ activeBoard.ai_summary }}</p>
        </div>

        <div v-if="pendingGroups.length" class="space-y-2.5 pt-2 border-t border-gray-800">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h3 class="text-xs font-bold text-amber-200">🎯 Erkannte Ziel-Gruppen übernehmen</h3>
            <button
              type="button"
              @click="acceptAllSelectedGroups"
              :disabled="acceptAllBusy || !selectedGroupsCount"
              class="px-3.5 py-1.5 rounded-xl bg-amber-400 text-gray-950 text-xs font-black min-h-[36px] disabled:opacity-40"
            >
              {{ acceptAllBusy ? 'Übernehme…' : `✅ ${selectedGroupsCount} Gruppe(n) übernehmen` }}
            </button>
          </div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            <div
              v-for="g in pendingGroups"
              :key="g.group_key"
              class="p-3 rounded-2xl border space-y-2 transition"
              :class="g.selected ? 'bg-gray-950 border-amber-400/40' : 'bg-gray-950/50 border-gray-800 opacity-60'"
            >
              <div v-if="g.area" class="flex items-center justify-between gap-2">
                <span class="px-2 py-0.5 rounded-md bg-violet-500/15 border border-violet-400/30 text-[10px] font-bold text-violet-200">
                  {{ g.area }}
                </span>
                <span class="text-[10px] text-gray-500 font-mono">{{ g.item_count }} Motiv(e)</span>
              </div>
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
                <span v-if="!g.area" class="text-gray-500 font-mono">{{ g.item_count }} Motiv(e)</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ========================================================= -->
      <!-- STRUCTURED ELEMENTS WORKSPACE                             -->
      <!-- ========================================================= -->
      <div class="space-y-3.5">
        <!-- Workspace Header + View Mode Switcher + Add -->
        <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 px-0.5">
          <div class="flex flex-wrap items-center gap-2">
            <h2 class="text-sm font-extrabold text-white">
              Gegliederte Visionen ({{ filteredItems.length }}<span v-if="hasActiveFilters"> / {{ activeBoard.items?.length || 0 }}</span>)
            </h2>
            <div class="inline-flex items-center rounded-xl bg-gray-900 border border-gray-800 p-0.5 text-[11px] font-bold">
              <button
                type="button"
                @click="itemsViewMode = 'grouped'"
                class="px-2.5 py-1 rounded-lg transition"
                :class="itemsViewMode === 'grouped' ? 'bg-amber-400/20 text-amber-200' : 'text-gray-400 hover:text-white'"
              >
                📂 Bereiche
              </button>
              <button
                type="button"
                @click="itemsViewMode = 'grid'"
                class="px-2.5 py-1 rounded-lg transition"
                :class="itemsViewMode === 'grid' ? 'bg-amber-400/20 text-amber-200' : 'text-gray-400 hover:text-white'"
              >
                ⊞ Raster
              </button>
              <button
                type="button"
                @click="itemsViewMode = 'checklist'"
                class="px-2.5 py-1 rounded-lg transition"
                :class="itemsViewMode === 'checklist' ? 'bg-amber-400/20 text-amber-200' : 'text-gray-400 hover:text-white'"
              >
                ☑️ Liste
              </button>
            </div>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <button
              v-if="currentPage"
              type="button"
              @click="showFullscreen = true; drawMode = true"
              class="px-3 py-1.5 rounded-xl bg-gray-900 hover:bg-gray-800 border border-gray-800 text-xs font-semibold text-gray-200 min-h-[36px]"
            >
              ✏️ Auf Bild markieren
            </button>
            <button
              type="button"
              @click="openAddVision(categoryFilter === 'all' ? 'Persönlich' : categoryFilter)"
              class="px-3.5 py-1.5 rounded-xl bg-amber-400 text-gray-950 text-xs font-black min-h-[36px]"
            >
              + Vision hinzufügen
            </button>
          </div>
        </div>

        <!-- Filter & Search Bar -->
        <div
          v-if="(activeBoard.items?.length || 0) > 0"
          class="bg-gray-900/75 border border-gray-800 rounded-2xl p-3 space-y-2.5"
        >
          <div class="flex flex-col sm:flex-row gap-2">
            <input
              v-model="searchQuery"
              type="text"
              placeholder="Visionen durchsuchen…"
              class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-xs text-white placeholder:text-gray-500"
            />
            <div class="flex items-center gap-1 overflow-x-auto no-scrollbar">
              <button
                v-for="sf in [
                  { id: 'all', label: 'Alle' },
                  { id: 'open', label: 'Offen' },
                  { id: 'unlocked', label: 'Erreicht' },
                  { id: 'linked', label: 'Mit Ziel' },
                  { id: 'unlinked', label: 'Ohne Ziel' },
                ]"
                :key="sf.id"
                type="button"
                @click="statusFilter = sf.id"
                class="px-2.5 py-1.5 rounded-xl text-[11px] font-bold border whitespace-nowrap shrink-0 transition"
                :class="statusFilter === sf.id ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-400 hover:text-white'"
              >
                {{ sf.label }}
              </button>
            </div>
          </div>

          <!-- Category Filter Chips (synced with board highlight) -->
          <div v-if="categoryChips.length > 1" class="flex items-center gap-1.5 overflow-x-auto no-scrollbar pt-0.5">
            <button
              type="button"
              @click="categoryFilter = 'all'"
              class="px-2.5 py-1 rounded-xl text-[11px] font-bold border whitespace-nowrap shrink-0 transition"
              :class="categoryFilter === 'all' ? 'bg-white/10 border-white/25 text-white' : 'bg-gray-950 border-gray-800 text-gray-400 hover:text-white'"
            >
              Alle Bereiche ({{ activeBoard.items.length }})
            </button>
            <button
              v-for="chip in categoryChips"
              :key="chip.category"
              type="button"
              @click="categoryFilter = categoryFilter === chip.category ? 'all' : chip.category"
              class="px-2.5 py-1 rounded-xl text-[11px] font-bold border whitespace-nowrap shrink-0 transition"
              :class="categoryFilter === chip.category ? getCategoryMeta(chip.category).badge : 'bg-gray-950 border-gray-800 text-gray-400 hover:text-white'"
            >
              {{ getCategoryMeta(chip.category).emoji }} {{ chip.category }} ({{ chip.unlocked }}/{{ chip.total }})
            </button>
            <button
              v-if="hasActiveFilters"
              type="button"
              @click="resetFilters"
              class="px-2 py-1 text-[11px] font-semibold text-amber-300 hover:underline whitespace-nowrap shrink-0"
            >
              Zurücksetzen
            </button>
          </div>
        </div>

        <!-- Empty Elements State -->
        <div
          v-if="!activeBoard.items?.length"
          class="bg-gray-900/50 border border-dashed border-gray-800 rounded-3xl p-8 text-center space-y-2.5"
        >
          <div class="text-3xl">🗂️</div>
          <p class="text-xs text-gray-300 font-semibold">Noch keine Vision-Elemente für {{ activeBoard.year }} eingetragen.</p>
          <p class="text-[11px] text-gray-500">
            Füge manuell Visionen nach Lebensbereichen hinzu oder starte die KI-Analyse auf deinem hochgeladenen Board.
          </p>
          <button
            type="button"
            @click="openAddVision('Persönlich')"
            class="px-4 py-2 rounded-xl bg-amber-400 text-gray-950 text-xs font-black min-h-[38px]"
          >
            + Erste Vision anlegen
          </button>
        </div>

        <div
          v-else-if="!filteredItems.length"
          class="bg-gray-900/50 border border-gray-800 rounded-2xl p-6 text-center space-y-2"
        >
          <p class="text-xs text-gray-400">Keine Visionen passen zu deinem aktuellen Filter.</p>
          <button type="button" @click="resetFilters" class="text-xs font-bold text-amber-300 hover:underline">
            Filter zurücksetzen
          </button>
        </div>

        <!-- VIEW 1: GROUPED BY LEBENSBEREICH -->
        <div v-else-if="itemsViewMode === 'grouped'" class="space-y-3">
          <div
            v-for="grp in groupedFilteredItems"
            :key="grp.category"
            class="bg-gray-900/70 border border-gray-800 rounded-3xl overflow-hidden"
          >
            <div class="flex items-center justify-between gap-3 px-4 py-3 bg-gray-900">
              <button
                type="button"
                @click="toggleCategoryCollapse(grp.category)"
                class="flex-1 flex items-center gap-2.5 text-left min-w-0"
              >
                <span class="text-lg leading-none">{{ getCategoryMeta(grp.category).emoji }}</span>
                <span class="text-sm font-extrabold text-white truncate">{{ grp.category }}</span>
                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold border shrink-0" :class="getCategoryMeta(grp.category).badge">
                  {{ grp.unlocked }}/{{ grp.items.length }}
                </span>
                <div class="hidden sm:block w-20 h-1.5 rounded-full bg-gray-800 overflow-hidden shrink-0">
                  <div
                    class="h-full rounded-full transition-all"
                    :class="getCategoryMeta(grp.category).bar"
                    :style="{ width: `${grp.items.length ? Math.round((grp.unlocked / grp.items.length) * 100) : 0}%` }"
                  ></div>
                </div>
                <span class="text-[11px] text-gray-500 ml-1">{{ collapsedCategories[grp.category] ? '▸' : '▾' }}</span>
              </button>

              <button
                type="button"
                @click="openAddVision(grp.category)"
                class="px-2.5 py-1 rounded-xl bg-gray-950 hover:bg-gray-800 border border-gray-800 text-[11px] font-bold text-gray-300 hover:text-amber-200 shrink-0"
                :title="`Neue Vision in ${grp.category}`"
              >
                + {{ grp.category }}
              </button>
            </div>

            <div
              v-if="!collapsedCategories[grp.category]"
              class="p-3 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 border-t border-gray-800/80"
            >
              <div
                v-for="it in grp.items"
                :key="'grp-card-' + it.id"
                @click="openItem(it)"
                class="bg-gray-950/90 border rounded-2xl p-3 flex items-center gap-3 cursor-pointer transition hover:border-amber-400/50"
                :class="it.is_unlocked ? 'border-emerald-500/45 bg-emerald-950/15' : 'border-gray-800'"
              >
                <img
                  v-if="it.crop_url"
                  :src="resolveMediaUrl(it.crop_url)"
                  :alt="it.title"
                  class="w-14 h-14 rounded-xl object-cover shrink-0 border border-gray-800"
                  :class="it.is_unlocked ? '' : 'grayscale opacity-75'"
                />
                <div v-else class="w-14 h-14 rounded-xl bg-gray-900 border border-gray-800 flex items-center justify-center text-2xl shrink-0">
                  {{ it.emoji }}
                </div>
                <div class="min-w-0 flex-1 space-y-0.5">
                  <p class="text-xs font-bold text-white truncate">{{ it.emoji }} {{ it.title }}</p>
                  <p v-if="it.description" class="text-[11px] text-gray-400 line-clamp-1">{{ it.description }}</p>
                  <p v-if="it.linked_goal_title" class="text-[11px] text-sky-300 truncate">
                    🎯 {{ it.linked_goal_emoji }} {{ it.linked_goal_title }}
                  </p>
                  <p v-else class="text-[11px] text-gray-500">Kein Ziel verknüpft</p>
                </div>
                <button
                  type="button"
                  @click.stop="toggleItemAchieved(it)"
                  class="px-2.5 py-1.5 rounded-xl text-xs font-bold border shrink-0 transition min-h-[34px]"
                  :class="it.is_unlocked ? 'bg-emerald-500/20 border-emerald-400/50 text-emerald-200' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
                  :title="it.is_unlocked ? 'Freigeschaltet' : 'Als erreicht markieren'"
                >
                  {{ it.is_unlocked ? '✅' : '○' }}
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- VIEW 2: FLAT GRID -->
        <div v-else-if="itemsViewMode === 'grid'" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          <div
            v-for="it in filteredItems"
            :key="'card-' + it.id"
            @click="openItem(it)"
            class="bg-gray-900 border rounded-2xl p-3 flex items-center gap-3 cursor-pointer transition hover:border-amber-400/50"
            :class="it.is_unlocked ? 'border-emerald-500/40 bg-emerald-950/15' : 'border-gray-800'"
          >
            <img
              v-if="it.crop_url"
              :src="resolveMediaUrl(it.crop_url)"
              :alt="it.title"
              class="w-14 h-14 rounded-xl object-cover shrink-0 border border-gray-800"
              :class="it.is_unlocked ? '' : 'grayscale opacity-75'"
            />
            <div v-else class="w-14 h-14 rounded-xl bg-gray-950 flex items-center justify-center text-2xl shrink-0">
              {{ it.emoji }}
            </div>
            <div class="min-w-0 flex-1 space-y-0.5">
              <p class="text-xs font-bold text-white truncate">{{ it.emoji }} {{ it.title }}</p>
              <span class="inline-block px-1.5 py-0.5 rounded text-[10px] font-semibold border" :class="getCategoryMeta(it.category).badge">
                {{ it.category }}
              </span>
              <p v-if="it.linked_goal_title" class="text-[11px] text-sky-300 truncate">
                🎯 {{ it.linked_goal_emoji }} {{ it.linked_goal_title }}
              </p>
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

        <!-- VIEW 3: COMPACT CHECKLIST -->
        <div v-else class="bg-gray-900 border border-gray-800 rounded-3xl divide-y divide-gray-800/80 overflow-hidden">
          <div
            v-for="it in filteredItems"
            :key="'chk-' + it.id"
            @click="openItem(it)"
            class="px-4 py-3 flex items-center gap-3 cursor-pointer hover:bg-gray-950/60 transition"
          >
            <button
              type="button"
              @click.stop="toggleItemAchieved(it)"
              class="w-7 h-7 rounded-lg text-xs font-bold border shrink-0 flex items-center justify-center transition"
              :class="it.is_unlocked ? 'bg-emerald-500/25 border-emerald-400/60 text-emerald-200' : 'bg-gray-950 border-gray-700 text-gray-500 hover:border-amber-400/50'"
            >
              {{ it.is_unlocked ? '✓' : '' }}
            </button>
            <span class="text-base shrink-0">{{ it.emoji }}</span>
            <div class="min-w-0 flex-1">
              <div class="text-xs font-bold truncate" :class="it.is_unlocked ? 'line-through text-gray-400' : 'text-white'">
                {{ it.title }}
              </div>
              <div v-if="it.description" class="text-[11px] text-gray-500 truncate">{{ it.description }}</div>
            </div>
            <span class="hidden sm:inline-block px-2 py-0.5 rounded-lg text-[10px] font-semibold border shrink-0" :class="getCategoryMeta(it.category).badge">
              {{ getCategoryMeta(it.category).emoji }} {{ it.category }}
            </span>
            <span v-if="it.linked_goal_title" class="hidden md:inline-block text-[11px] text-sky-300 truncate max-w-[160px]">
              🎯 {{ it.linked_goal_title }}
            </span>
          </div>
        </div>
      </div>

      <!-- Jahres-Reflexion (Collapsible Card) -->
      <div class="bg-gray-900 border border-gray-800 rounded-3xl overflow-hidden">
        <button
          type="button"
          @click="reflectionOpen = !reflectionOpen"
          class="w-full px-4 sm:px-5 py-3.5 flex items-center justify-between text-left hover:bg-gray-950/40 transition"
        >
          <div class="flex items-center gap-2 min-w-0">
            <span class="text-base">📝</span>
            <span class="text-sm font-extrabold text-white">Jahres-Reflexion {{ activeBoard.year }}</span>
            <span v-if="activeBoard.reflection" class="text-[11px] text-emerald-300 truncate hidden sm:inline">
              · Gespeichert
            </span>
          </div>
          <span class="text-xs text-gray-400">{{ reflectionOpen ? '▴ Einklappen' : '▾ Öffnen' }}</span>
        </button>
        <div v-if="reflectionOpen" class="px-4 sm:px-5 pb-4 space-y-2.5 border-t border-gray-800/80 pt-3">
          <textarea
            v-model="reflectionDraft"
            rows="4"
            placeholder="Was soll dieses Jahr prägen? Welche Learnings oder Highlights möchtest du festhalten?"
            class="w-full bg-gray-950 border border-gray-800 rounded-2xl px-3.5 py-2.5 text-xs text-white placeholder:text-gray-500 leading-relaxed"
          ></textarea>
          <div class="flex justify-end">
            <button
              type="button"
              @click="saveReflection"
              :disabled="savingReflection"
              class="px-4 py-2 rounded-xl bg-amber-400 text-gray-950 text-xs font-black disabled:opacity-50"
            >
              {{ savingReflection ? 'Speichere…' : 'Reflexion speichern' }}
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
            <span
              v-if="categoryFilter !== 'all'"
              class="px-2.5 py-1 rounded-xl border text-[11px] font-bold"
              :class="getCategoryMeta(categoryFilter).badge"
            >
              {{ getCategoryMeta(categoryFilter).emoji }} {{ categoryFilter }}
            </span>
          </div>

          <div class="flex items-center gap-1.5">
            <template v-if="(activeBoard.pages?.length || 0) > 1">
              <button
                v-for="p in activeBoard.pages"
                :key="'fs-p-' + p.page_no"
                type="button"
                @click="currentPageNo = p.page_no"
                class="px-2 py-1.5 rounded-lg font-mono font-bold border min-h-[34px]"
                :class="currentPageNo === p.page_no ? 'bg-amber-400/20 border-amber-400/50 text-amber-200' : 'bg-gray-900 border-gray-800 text-gray-400'"
              >
                S.{{ p.page_no }}
              </button>
            </template>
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
              :src="resolveMediaUrl(currentPage.image_url)"
              :alt="activeBoard.title"
              draggable="false"
              class="max-h-[82dvh] max-w-[94vw] w-auto h-auto block pointer-events-none"
              :class="showFullColor ? '' : 'grayscale opacity-40'"
            />
            <template v-if="!showFullColor">
              <img
                v-for="it in unlockedPageItems"
                :key="'unlock-fs-' + it.id"
                :src="resolveMediaUrl(currentPage.image_url)"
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
              :class="[
                it.is_unlocked ? 'border-emerald-400/90 bg-emerald-500/10' : 'border-amber-400/55 hover:border-amber-300 bg-black/15 hover:bg-amber-400/10',
                isBoxDimmed(it) ? 'opacity-20' : 'opacity-100',
              ]"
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

    <!-- Create / Upload Year Modal -->
    <Teleport to="body">
      <div v-if="showUploadModal" class="fixed inset-0 bg-black/80 backdrop-blur-sm z-[70] flex items-end sm:items-center justify-center p-0 sm:p-4" @click.self="showUploadModal = false">
        <div class="bg-gray-900 border border-white/10 w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-5 sm:p-6 space-y-4 max-h-[90dvh] overflow-y-auto">
          <div class="flex items-center justify-between">
            <h2 class="text-lg font-extrabold text-white">🌟 Jahres-Visionboard</h2>
            <button type="button" @click="showUploadModal = false" class="w-9 h-9 rounded-xl bg-gray-800 text-gray-300">✕</button>
          </div>

          <!-- Year Picker -->
          <div class="space-y-2">
            <div class="flex items-center gap-1.5">
              <button
                v-for="y in quickUploadYears"
                :key="y"
                type="button"
                @click="setUploadYear(y)"
                class="flex-1 py-2 rounded-xl text-xs font-bold border transition"
                :class="Number(uploadYear) === y ? 'bg-amber-400/20 border-amber-400/60 text-amber-200' : 'bg-gray-950 border-gray-800 text-gray-400'"
              >
                {{ y }}<span v-if="boardExistsForYear(y)" class="ml-0.5 text-emerald-400">✓</span>
              </button>
            </div>
            <div class="flex items-center gap-2 text-xs">
              <span class="text-gray-400 shrink-0">Anderes Jahr:</span>
              <input
                v-model.number="uploadYear"
                type="number"
                min="2015"
                max="2050"
                class="w-24 bg-gray-950 border border-gray-800 rounded-xl px-2.5 py-1.5 text-white font-mono text-xs"
              />
              <span v-if="boardExistsForYear(Number(uploadYear))" class="text-[11px] text-amber-300">
                Existiert bereits (wird ergänzt/ersetzt)
              </span>
            </div>
          </div>

          <div class="space-y-2">
            <input
              v-model="uploadTitle"
              placeholder="Titel (z. B. Vision 2026)"
              class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2.5 text-xs text-white"
            />
            <input
              v-model="uploadMotto"
              placeholder="Jahres-Motto (optional, z. B. Fokus, Gesundheit & Mut)"
              class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2.5 text-xs text-white"
            />
          </div>

          <!-- Mode Tabs -->
          <div class="grid grid-cols-2 gap-1.5 p-1 rounded-2xl bg-gray-950 border border-gray-800 text-xs font-bold">
            <button
              type="button"
              @click="uploadMode = 'upload'"
              class="py-2 rounded-xl transition"
              :class="uploadMode === 'upload' ? 'bg-amber-400/20 text-amber-200 border border-amber-400/40' : 'text-gray-400 border border-transparent'"
            >
              📄 PDF / Bild hochladen
            </button>
            <button
              type="button"
              @click="uploadMode = 'empty'"
              class="py-2 rounded-xl transition"
              :class="uploadMode === 'empty' ? 'bg-amber-400/20 text-amber-200 border border-amber-400/40' : 'text-gray-400 border border-transparent'"
            >
              ✨ Digital starten
            </button>
          </div>

          <template v-if="uploadMode === 'upload'">
            <label
              @dragover.prevent="isDragOver = true"
              @dragleave.prevent="isDragOver = false"
              @drop.prevent="onFileDropped"
              class="block p-5 rounded-2xl border-2 border-dashed text-center cursor-pointer transition space-y-1.5"
              :class="isDragOver ? 'border-amber-400 bg-amber-400/10' : 'border-gray-700 hover:border-amber-400/60 bg-gray-950/70'"
            >
              <div class="text-2xl">📄 🖼️</div>
              <p class="text-xs font-bold text-white">
                {{ uploadFile ? uploadFile.name : 'PDF oder Bild hierher ziehen oder auswählen' }}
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
          </template>

          <div v-else class="p-4 rounded-2xl bg-gray-950 border border-gray-800 text-xs text-gray-300 leading-relaxed">
            Legt direkt ein leeres, nach Lebensbereichen gegliedertes Vision Board für <b>{{ uploadYear }}</b> an. Du kannst sofort Visionen eintragen und später optional jederzeit ein PDF oder Bild ergänzen.
          </div>

          <div class="flex justify-end gap-2">
            <button type="button" @click="showUploadModal = false" class="px-4 py-2 rounded-xl bg-gray-800 text-xs text-gray-300">Abbrechen</button>
            <button
              type="button"
              @click="submitUpload"
              :disabled="(uploadMode === 'upload' && !uploadFile) || uploading"
              class="px-5 py-2 rounded-xl bg-amber-400 text-gray-950 text-xs font-black disabled:opacity-40"
            >
              {{ uploading ? 'Speichere…' : uploadMode === 'empty' ? 'Board anlegen' : 'Hochladen' }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Edit Board Metadata Modal -->
    <Teleport to="body">
      <div v-if="showEditBoardModal" class="fixed inset-0 bg-black/80 backdrop-blur-sm z-[70] flex items-end sm:items-center justify-center p-0 sm:p-4" @click.self="showEditBoardModal = false">
        <div class="bg-gray-900 border border-white/10 w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-5 space-y-3.5 text-xs">
          <div class="flex items-center justify-between">
            <h3 class="text-base font-extrabold text-white">✏️ Vision Board {{ activeBoard?.year }} bearbeiten</h3>
            <button type="button" @click="showEditBoardModal = false" class="w-9 h-9 rounded-xl bg-gray-800 text-gray-300">✕</button>
          </div>
          <div class="space-y-2.5">
            <div>
              <label class="text-[11px] text-gray-400 block mb-1">Titel</label>
              <input v-model="editBoardForm.title" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white" />
            </div>
            <div>
              <label class="text-[11px] text-gray-400 block mb-1">Jahres-Motto</label>
              <input v-model="editBoardForm.motto" placeholder="z. B. Fokus, Balance & neue Abenteuer" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white" />
            </div>
            <div>
              <label class="text-[11px] text-gray-400 block mb-1">Jahres-Reflexion</label>
              <textarea v-model="editBoardForm.reflection" rows="4" placeholder="Gedanken & Ausblick für dieses Jahr…" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white"></textarea>
            </div>
          </div>
          <div class="flex justify-end gap-2">
            <button type="button" @click="showEditBoardModal = false" class="px-3.5 py-2 rounded-xl bg-gray-800 text-gray-300">Abbrechen</button>
            <button type="button" @click="saveBoardMeta()" :disabled="savingBoardMeta" class="px-4 py-2 rounded-xl bg-amber-400 text-gray-950 font-black disabled:opacity-40">
              Speichern
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Quick Add Vision Modal (Digital Card, no bbox required) -->
    <Teleport to="body">
      <div v-if="showAddVisionModal" class="fixed inset-0 bg-black/80 backdrop-blur-sm z-[70] flex items-end sm:items-center justify-center p-0 sm:p-4" @click.self="showAddVisionModal = false">
        <div class="bg-gray-900 border border-white/10 w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-5 space-y-3.5 text-xs">
          <div class="flex items-center justify-between">
            <h3 class="text-base font-extrabold text-white">✨ Vision zu {{ activeBoard?.year }} hinzufügen</h3>
            <button type="button" @click="showAddVisionModal = false" class="w-9 h-9 rounded-xl bg-gray-800 text-gray-300">✕</button>
          </div>
          <div class="flex gap-2">
            <input v-model="addVisionForm.emoji" class="w-12 bg-gray-950 border border-gray-800 rounded-xl px-2 py-2 text-center text-base" />
            <input v-model="addVisionForm.title" placeholder="Was möchtest du erreichen oder erleben?" class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white" />
          </div>
          <select v-model="addVisionForm.category" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-gray-200">
            <option v-for="c in allCategoryOptions" :key="c" :value="c">{{ getCategoryMeta(c).emoji }} {{ c }}</option>
          </select>
          <textarea v-model="addVisionForm.description" rows="2" placeholder="Notiz / Warum ist dir das wichtig? (optional)" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white"></textarea>
          <select v-model="addVisionForm.linked_goal_id" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-gray-200">
            <option value="">Optional: mit Ziel verknüpfen…</option>
            <option v-for="g in allGoals" :key="g.goal_id" :value="g.goal_id">🎯 {{ g.emoji }} {{ g.title }}</option>
          </select>
          <div class="flex justify-end gap-2">
            <button type="button" @click="showAddVisionModal = false" class="px-3.5 py-2 rounded-xl bg-gray-800 text-gray-300">Abbrechen</button>
            <button type="button" @click="saveQuickVision" :disabled="!addVisionForm.title.trim() || savingAddVision" class="px-4 py-2 rounded-xl bg-amber-400 text-gray-950 font-black disabled:opacity-40">
              Hinzufügen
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
            <option v-for="c in allCategoryOptions" :key="c" :value="c">{{ getCategoryMeta(c).emoji }} {{ c }}</option>
          </select>
          <textarea v-model="manualForm.description" rows="2" placeholder="Kurze Beschreibung (optional)" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white"></textarea>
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
              <img v-if="selectedItem.crop_url" :src="resolveMediaUrl(selectedItem.crop_url)" class="w-14 h-14 rounded-xl object-cover border border-gray-800 shrink-0" />
              <div class="min-w-0">
                <h3 class="text-base font-extrabold text-white truncate">{{ selectedItem.emoji }} {{ selectedItem.title }}</h3>
                <span class="inline-block mt-0.5 px-2 py-0.5 rounded-md text-[10px] font-semibold border" :class="getCategoryMeta(selectedItem.category).badge">
                  {{ getCategoryMeta(selectedItem.category).emoji }} {{ selectedItem.category }}
                </span>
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
            <select v-model="itemForm.category" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-gray-200">
              <option v-for="c in allCategoryOptions" :key="c" :value="c">{{ getCategoryMeta(c).emoji }} {{ c }}</option>
            </select>
            <textarea v-model="itemForm.description" rows="2" placeholder="Notiz / Beschreibung (optional)" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-white"></textarea>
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
