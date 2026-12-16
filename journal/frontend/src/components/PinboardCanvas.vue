<script setup>
import { ref, computed, watch, nextTick, onMounted, onUnmounted } from 'vue'

const props = defineProps({
  wins: { type: Array, default: () => [] },
  allGoals: { type: Array, default: () => [] },
  colorClasses: { type: Object, default: () => ({}) },
  fullscreen: { type: Boolean, default: false },
  disableEsc: { type: Boolean, default: false },
})

const emit = defineEmits(['select-win', 'toggle-favorite', 'update-position', 'batch-positions', 'close'])

const MIN_ZOOM = 0.45
const MAX_ZOOM = 1.5
const CARD_WIDTH = 196

const viewportRef = ref(null)
const clusterMode = ref('category') // 'category' | 'goal'

// Camera state (world -> screen: screen = pan + world * zoom)
const panX = ref(0)
const panY = ref(0)
const zoom = ref(0.85)
const hasUserMovedCamera = ref(false)

// Drag & Pan pointer state
const activePointers = new Map()
const draggingWinId = ref(null)
const dragPos = ref(null)
const isDraggingCard = ref(false)
let dragWinRef = null
let pointerStart = { x: 0, y: 0 }
let cardStartPos = { x: 0, y: 0 }
let panStart = { x: 0, y: 0 }
let isPanning = false
let dragMoved = false
let pinchStartDist = 0
let pinchStartZoom = 1
let pinchStartPan = { x: 0, y: 0 }
let pinchStartMid = { x: 0, y: 0 }

const CATEGORY_ORDER = ['Sport', 'Karriere', 'Uni', 'Sozial', 'Projekt', 'Gesundheit', 'Persönlich']

const CATEGORY_META = {
  Sport: {
    emoji: '🏋️',
    label: 'Sport',
    tint: 'rgba(249, 115, 22, 0.14)',
    border: 'rgba(251, 146, 60, 0.42)',
    pill: 'bg-orange-950/90 border-orange-400/45 text-orange-200',
    stroke: 'rgba(251, 146, 60, 0.42)',
  },
  Karriere: {
    emoji: '💼',
    label: 'Karriere',
    tint: 'rgba(56, 189, 248, 0.14)',
    border: 'rgba(56, 189, 248, 0.42)',
    pill: 'bg-sky-950/90 border-sky-400/45 text-sky-200',
    stroke: 'rgba(56, 189, 248, 0.40)',
  },
  Uni: {
    emoji: '🎓',
    label: 'Uni',
    tint: 'rgba(168, 85, 247, 0.14)',
    border: 'rgba(192, 132, 252, 0.42)',
    pill: 'bg-violet-950/90 border-violet-400/45 text-violet-200',
    stroke: 'rgba(192, 132, 252, 0.40)',
  },
  Sozial: {
    emoji: '🤝',
    label: 'Sozial',
    tint: 'rgba(244, 63, 94, 0.14)',
    border: 'rgba(251, 113, 133, 0.42)',
    pill: 'bg-rose-950/90 border-rose-400/45 text-rose-200',
    stroke: 'rgba(251, 113, 133, 0.40)',
  },
  Projekt: {
    emoji: '🚀',
    label: 'Projekt',
    tint: 'rgba(245, 158, 11, 0.15)',
    border: 'rgba(251, 191, 36, 0.44)',
    pill: 'bg-amber-950/90 border-amber-400/45 text-amber-200',
    stroke: 'rgba(251, 191, 36, 0.42)',
  },
  Gesundheit: {
    emoji: '💚',
    label: 'Gesundheit',
    tint: 'rgba(16, 185, 129, 0.14)',
    border: 'rgba(52, 211, 153, 0.42)',
    pill: 'bg-emerald-950/90 border-emerald-400/45 text-emerald-200',
    stroke: 'rgba(52, 211, 153, 0.40)',
  },
  Persönlich: {
    emoji: '✨',
    label: 'Persönlich',
    tint: 'rgba(234, 179, 8, 0.13)',
    border: 'rgba(250, 204, 21, 0.40)',
    pill: 'bg-yellow-950/90 border-yellow-400/40 text-yellow-200',
    stroke: 'rgba(250, 204, 21, 0.38)',
  },
}

const GOAL_PALETTE = [
  {
    tint: 'rgba(245, 158, 11, 0.14)',
    border: 'rgba(251, 191, 36, 0.42)',
    pill: 'bg-amber-950/90 border-amber-400/45 text-amber-200',
    stroke: 'rgba(251, 191, 36, 0.42)',
  },
  {
    tint: 'rgba(16, 185, 129, 0.14)',
    border: 'rgba(52, 211, 153, 0.42)',
    pill: 'bg-emerald-950/90 border-emerald-400/45 text-emerald-200',
    stroke: 'rgba(52, 211, 153, 0.40)',
  },
  {
    tint: 'rgba(56, 189, 248, 0.14)',
    border: 'rgba(56, 189, 248, 0.42)',
    pill: 'bg-sky-950/90 border-sky-400/45 text-sky-200',
    stroke: 'rgba(56, 189, 248, 0.40)',
  },
  {
    tint: 'rgba(168, 85, 247, 0.14)',
    border: 'rgba(192, 132, 252, 0.42)',
    pill: 'bg-violet-950/90 border-violet-400/45 text-violet-200',
    stroke: 'rgba(192, 132, 252, 0.40)',
  },
  {
    tint: 'rgba(244, 63, 94, 0.14)',
    border: 'rgba(251, 113, 133, 0.42)',
    pill: 'bg-rose-950/90 border-rose-400/45 text-rose-200',
    stroke: 'rgba(251, 113, 133, 0.40)',
  },
]

const UNLINKED_STYLE = {
  tint: 'rgba(214, 180, 140, 0.10)',
  border: 'rgba(214, 180, 140, 0.34)',
  pill: 'bg-stone-900/90 border-stone-400/35 text-stone-200',
  stroke: 'rgba(214, 180, 140, 0.34)',
}

const goalLookup = computed(() => {
  const map = new Map()
  for (const g of props.allGoals || []) {
    if (g?.goal_id) map.set(String(g.goal_id), g)
  }
  return map
})

function cardRotation(id) {
  const angles = [-1.6, 1.3, -1.0, 1.5, -0.7, 1.1]
  return angles[Math.abs(Number(id) || 0) % angles.length]
}

function clampZoom(val) {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Number(val.toFixed(3))))
}

function computeClusterMemberOffsets(members) {
  const n = members.length
  if (n === 0) return []
  if (n === 1) return [{ dx: 0, dy: 26 }]
  if (n === 2) return [{ dx: -112, dy: 26 }, { dx: 112, dy: 26 }]
  if (n === 3) return [{ dx: -112, dy: -52 }, { dx: 112, dy: -52 }, { dx: 0, dy: 150 }]
  if (n === 4) {
    return [
      { dx: -112, dy: -74 },
      { dx: 112, dy: -74 },
      { dx: -112, dy: 138 },
      { dx: 112, dy: 138 },
    ]
  }

  // Tidy golden-angle spiral + deterministic separation for 5+ cards
  const pts = members.map((_, i) => {
    const angle = i * 2.3999632 + 0.35
    const r = 118 + Math.sqrt(i) * 62
    return {
      dx: Math.cos(angle) * r,
      dy: Math.sin(angle) * r + 24,
    }
  })

  const minDx = 208
  const minDy = 216
  for (let iter = 0; iter < 24; iter++) {
    for (let i = 0; i < pts.length; i++) {
      for (let j = i + 1; j < pts.length; j++) {
        const dx = pts[j].dx - pts[i].dx
        const dy = pts[j].dy - pts[i].dy
        const ox = minDx - Math.abs(dx)
        const oy = minDy - Math.abs(dy)
        if (ox > 0 && oy > 0) {
          if (ox < oy) {
            const push = (ox / 2 + 1) * (dx >= 0 ? 1 : -1)
            pts[i].dx -= push
            pts[j].dx += push
          } else {
            const push = (oy / 2 + 1) * (dy >= 0 ? 1 : -1)
            pts[i].dy -= push
            pts[j].dy += push
          }
        }
      }
      // Keep lightly pulled toward cluster center
      pts[i].dx *= 0.985
      pts[i].dy = pts[i].dy * 0.985 + 0.3
    }
  }
  return pts.map((p) => ({ dx: Math.round(p.dx), dy: Math.round(p.dy) }))
}

const clusterGroups = computed(() => {
  const wins = props.wins || []
  if (!wins.length) return []

  const groupsMap = new Map()

  if (clusterMode.value === 'category') {
    for (const w of wins) {
      const key = (w.category || 'Persönlich').trim() || 'Persönlich'
      if (!groupsMap.has(key)) {
        const meta = CATEGORY_META[key] || {
          emoji: '📌',
          label: key,
          tint: 'rgba(245, 158, 11, 0.13)',
          border: 'rgba(251, 191, 36, 0.38)',
          pill: 'bg-amber-950/90 border-amber-400/40 text-amber-200',
          stroke: 'rgba(251, 191, 36, 0.38)',
        }
        groupsMap.set(key, { key, ...meta, wins: [] })
      }
      groupsMap.get(key).wins.push(w)
    }

    const ordered = []
    for (const cat of CATEGORY_ORDER) {
      if (groupsMap.has(cat)) ordered.push(groupsMap.get(cat))
    }
    for (const [k, g] of groupsMap.entries()) {
      if (!CATEGORY_ORDER.includes(k)) ordered.push(g)
    }
    return ordered
  }

  // Goal cluster mode
  for (const w of wins) {
    const gid = w.goal_id ? String(w.goal_id) : '__unlinked__'
    if (!groupsMap.has(gid)) {
      if (gid === '__unlinked__') {
        groupsMap.set(gid, {
          key: gid,
          emoji: '📌',
          label: 'Sonstige Wins',
          ...UNLINKED_STYLE,
          wins: [],
        })
      } else {
        const goal = goalLookup.value.get(gid)
        const palette = GOAL_PALETTE[groupsMap.size % GOAL_PALETTE.length]
        groupsMap.set(gid, {
          key: gid,
          emoji: goal?.emoji || w.goal_emoji || '🎯',
          label: goal?.title || w.goal_title || 'Verknüpftes Ziel',
          ...palette,
          wins: [],
        })
      }
    }
    groupsMap.get(gid).wins.push(w)
  }

  const goalEntries = Array.from(groupsMap.values()).filter((g) => g.key !== '__unlinked__')
  goalEntries.sort((a, b) => a.label.localeCompare(b.label, 'de'))
  if (groupsMap.has('__unlinked__')) {
    goalEntries.push(groupsMap.get('__unlinked__'))
  }
  return goalEntries
})

const clusterLayout = computed(() => {
  const groups = clusterGroups.value
  const n = groups.length
  if (!n) return { clusters: [], defaultPosById: new Map(), clusterByWinId: new Map() }

  const cols = n <= 1 ? 1 : n === 2 ? 2 : n <= 4 ? 2 : 3
  const rows = Math.ceil(n / cols)
  const spacingX = 540
  const spacingY = 520

  const defaultPosById = new Map()
  const clusterByWinId = new Map()

  const clusters = groups.map((g, idx) => {
    const col = idx % cols
    const row = Math.floor(idx / cols)
    const staggerY = cols > 1 && col % 2 === 1 ? 36 : 0
    const cx = Math.round((col - (cols - 1) / 2) * spacingX)
    const cy = Math.round((row - (rows - 1) / 2) * spacingY + staggerY)

    const sortedWins = [...g.wins].sort((a, b) => {
      if (a.win_date !== b.win_date) return a.win_date < b.win_date ? 1 : -1
      return (a.id || 0) - (b.id || 0)
    })

    const offsets = computeClusterMemberOffsets(sortedWins)
    sortedWins.forEach((w, i) => {
      const def = { x: cx + offsets[i].dx, y: cy + offsets[i].dy }
      defaultPosById.set(w.id, def)
      clusterByWinId.set(w.id, { key: g.key, cx, cy, stroke: g.stroke })
    })

    return {
      ...g,
      cx,
      cy,
      count: g.wins.length,
    }
  })

  return { clusters, defaultPosById, clusterByWinId }
})

function getWinPosition(w) {
  if (draggingWinId.value === w.id && dragPos.value) {
    return dragPos.value
  }
  if (w.board_x != null && w.board_y != null && Number.isFinite(Number(w.board_x)) && Number.isFinite(Number(w.board_y))) {
    return { x: Number(w.board_x), y: Number(w.board_y) }
  }
  return clusterLayout.value.defaultPosById.get(w.id) || { x: 0, y: 0 }
}

const positionedWins = computed(() =>
  (props.wins || []).map((w) => {
    const pos = getWinPosition(w)
    const cluster = clusterLayout.value.clusterByWinId.get(w.id)
    return { win: w, x: pos.x, y: pos.y, cluster }
  })
)

const clusterIslands = computed(() => {
  return clusterLayout.value.clusters.map((c) => {
    const memberPositions = c.wins.map((w) => getWinPosition(w))
    // Keep island cleanly framed around center + nearby cards (cards dragged far away still keep pin-string)
    const nearby = memberPositions.filter((p) => Math.hypot(p.x - c.cx, p.y - c.cy) <= 440)
    const pts = nearby.length ? nearby : [{ x: c.cx, y: c.cy }]

    let minX = c.cx - 165
    let maxX = c.cx + 165
    let minY = c.cy - 130
    let maxY = c.cy + 150

    for (const p of pts) {
      minX = Math.min(minX, p.x - 140)
      maxX = Math.max(maxX, p.x + 140)
      minY = Math.min(minY, p.y - 145)
      maxY = Math.max(maxY, p.y + 145)
    }

    return {
      ...c,
      left: minX,
      top: minY,
      width: Math.max(350, maxX - minX),
      height: Math.max(290, maxY - minY),
    }
  })
})

const pinStrings = computed(() => {
  return positionedWins.value
    .filter((item) => item.cluster)
    .map((item) => {
      const { win, x, y, cluster } = item
      const pinTargetY = y - (win.cover_thumb_url ? 108 : 76)
      const midX = (cluster.cx + x) / 2
      const midY = (cluster.cy + pinTargetY) / 2 + 22
      return {
        id: win.id,
        stroke: cluster.stroke,
        d: `M ${cluster.cx} ${cluster.cy} Q ${midX} ${midY} ${x} ${pinTargetY}`,
      }
    })
})

function fitToView() {
  const el = viewportRef.value
  if (!el) return
  const vw = el.clientWidth || 800
  const vh = el.clientHeight || 560

  const islands = clusterIslands.value
  if (!islands.length) {
    zoom.value = 1
    panX.value = vw / 2
    panY.value = vh / 2
    return
  }

  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity

  for (const isl of islands) {
    minX = Math.min(minX, isl.left)
    maxX = Math.max(maxX, isl.left + isl.width)
    minY = Math.min(minY, isl.top - 26)
    maxY = Math.max(maxY, isl.top + isl.height)
  }

  for (const item of positionedWins.value) {
    minX = Math.min(minX, item.x - 115)
    maxX = Math.max(maxX, item.x + 115)
    minY = Math.min(minY, item.y - 135)
    maxY = Math.max(maxY, item.y + 135)
  }

  const boxW = Math.max(320, maxX - minX)
  const boxH = Math.max(260, maxY - minY)
  const padX = vw < 520 ? 28 : 56
  const padY = 64

  const targetZoom = clampZoom(Math.min((vw - padX) / boxW, (vh - padY) / boxH, 1.05))
  const cx = (minX + maxX) / 2
  const cy = (minY + maxY) / 2

  zoom.value = targetZoom
  panX.value = Math.round(vw / 2 - cx * targetZoom)
  panY.value = Math.round((vh + 24) / 2 - cy * targetZoom)
}

function zoomBy(delta) {
  const el = viewportRef.value
  const nextZoom = clampZoom(zoom.value + delta)
  if (!el) {
    zoom.value = nextZoom
    return
  }
  const cx = el.clientWidth / 2
  const cy = el.clientHeight / 2
  const wx = (cx - panX.value) / zoom.value
  const wy = (cy - panY.value) / zoom.value
  zoom.value = nextZoom
  panX.value = cx - wx * nextZoom
  panY.value = cy - wy * nextZoom
  hasUserMovedCamera.value = true
}

function autoCluster() {
  const positions = []
  for (const w of props.wins || []) {
    const def = clusterLayout.value.defaultPosById.get(w.id)
    if (def) {
      positions.push({
        id: w.id,
        board_x: Math.round(def.x),
        board_y: Math.round(def.y),
      })
    }
  }
  if (positions.length) {
    emit('batch-positions', positions)
  }
  hasUserMovedCamera.value = false
  nextTick(() => fitToView())
}

function switchClusterMode(mode) {
  if (clusterMode.value === mode) return
  clusterMode.value = mode
  nextTick(() => fitToView())
}

// Pointer / Touch / Wheel Handling
function getPinchInfo() {
  const pts = Array.from(activePointers.values())
  if (pts.length < 2) return null
  const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y)
  const midX = (pts[0].x + pts[1].x) / 2
  const midY = (pts[0].y + pts[1].y) / 2
  return { dist, midX, midY }
}

function startPinchIfTwoPointers() {
  const info = getPinchInfo()
  if (!info) return false
  draggingWinId.value = null
  dragPos.value = null
  isDraggingCard.value = false
  dragWinRef = null
  isPanning = false
  pinchStartDist = info.dist || 1
  pinchStartZoom = zoom.value
  pinchStartPan = { x: panX.value, y: panY.value }
  const rect = viewportRef.value?.getBoundingClientRect()
  pinchStartMid = {
    x: info.midX - (rect?.left || 0),
    y: info.midY - (rect?.top || 0),
  }
  return true
}

function onCardPointerDown(win, e) {
  if (e.button !== undefined && e.button !== 0 && e.pointerType === 'mouse') return
  e.stopPropagation()
  activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (startPinchIfTwoPointers()) return

  const pos = getWinPosition(win)
  dragWinRef = win
  draggingWinId.value = win.id
  dragPos.value = { x: pos.x, y: pos.y }
  cardStartPos = { x: pos.x, y: pos.y }
  pointerStart = { x: e.clientX, y: e.clientY }
  dragMoved = false
  isDraggingCard.value = false
}

function onBgPointerDown(e) {
  if (e.button !== undefined && e.button !== 0 && e.pointerType === 'mouse') return
  activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (startPinchIfTwoPointers()) return

  isPanning = true
  pointerStart = { x: e.clientX, y: e.clientY }
  panStart = { x: panX.value, y: panY.value }
}

function onPointerMove(e) {
  if (activePointers.has(e.pointerId)) {
    activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  }

  if (activePointers.size >= 2 && pinchStartDist > 0) {
    const info = getPinchInfo()
    if (info && info.dist > 0) {
      const nextZoom = clampZoom(pinchStartZoom * (info.dist / pinchStartDist))
      const rect = viewportRef.value?.getBoundingClientRect()
      const curMidX = info.midX - (rect?.left || 0)
      const curMidY = info.midY - (rect?.top || 0)
      const wx = (pinchStartMid.x - pinchStartPan.x) / pinchStartZoom
      const wy = (pinchStartMid.y - pinchStartPan.y) / pinchStartZoom
      zoom.value = nextZoom
      panX.value = curMidX - wx * nextZoom
      panY.value = curMidY - wy * nextZoom
      hasUserMovedCamera.value = true
    }
    return
  }

  if (draggingWinId.value !== null) {
    const dx = e.clientX - pointerStart.x
    const dy = e.clientY - pointerStart.y
    if (!dragMoved && Math.hypot(dx, dy) >= 6) {
      dragMoved = true
      isDraggingCard.value = true
    }
    if (dragMoved) {
      dragPos.value = {
        x: cardStartPos.x + dx / zoom.value,
        y: cardStartPos.y + dy / zoom.value,
      }
    }
  } else if (isPanning) {
    const dx = e.clientX - pointerStart.x
    const dy = e.clientY - pointerStart.y
    if (Math.hypot(dx, dy) >= 3) hasUserMovedCamera.value = true
    panX.value = panStart.x + dx
    panY.value = panStart.y + dy
  }
}

function onPointerUp(e) {
  activePointers.delete(e.pointerId)
  if (activePointers.size < 2) {
    pinchStartDist = 0
  }

  if (draggingWinId.value !== null && dragWinRef) {
    const releasedWin = dragWinRef
    const moved = dragMoved
    const finalPos = dragPos.value

    draggingWinId.value = null
    dragPos.value = null
    isDraggingCard.value = false
    dragWinRef = null
    dragMoved = false

    if (!moved) {
      emit('select-win', releasedWin)
    } else if (finalPos) {
      emit('update-position', {
        id: releasedWin.id,
        board_x: Math.round(finalPos.x),
        board_y: Math.round(finalPos.y),
      })
    }
  }

  isPanning = false
}

function onWheel(e) {
  const el = viewportRef.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  const sx = e.clientX - rect.left
  const sy = e.clientY - rect.top
  const factor = e.deltaY < 0 ? 1.1 : 0.91
  const nextZoom = clampZoom(zoom.value * factor)

  const wx = (sx - panX.value) / zoom.value
  const wy = (sy - panY.value) / zoom.value
  zoom.value = nextZoom
  panX.value = sx - wx * nextZoom
  panY.value = sy - wy * nextZoom
  hasUserMovedCamera.value = true
}

watch(
  () => props.wins.length,
  (newLen, oldLen) => {
    if (newLen > 0 && (!oldLen || !hasUserMovedCamera.value)) {
      nextTick(() => fitToView())
    }
  }
)

let prevBodyOverflow = ''

function onKeyDown(e) {
  if (props.fullscreen && !props.disableEsc && e.key === 'Escape') {
    emit('close')
  }
}

function onWindowResize() {
  if (!hasUserMovedCamera.value) {
    fitToView()
  }
}

onMounted(() => {
  if (props.fullscreen && typeof document !== 'undefined') {
    prevBodyOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
  }
  nextTick(() => fitToView())
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
  window.addEventListener('pointercancel', onPointerUp)
  window.addEventListener('keydown', onKeyDown)
  window.addEventListener('resize', onWindowResize)
})

onUnmounted(() => {
  if (props.fullscreen && typeof document !== 'undefined') {
    document.body.style.overflow = prevBodyOverflow
  }
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  window.removeEventListener('pointercancel', onPointerUp)
  window.removeEventListener('keydown', onKeyDown)
  window.removeEventListener('resize', onWindowResize)
})
</script>

<template>
  <div
    class="corkboard-bg select-none overflow-hidden"
    :class="fullscreen ? 'fixed inset-0 z-[60] flex flex-col w-screen h-[100dvh]' : 'relative rounded-3xl border border-amber-900/45 shadow-2xl'"
  >
    <!-- Top Floating Canvas Toolbar -->
    <div
      @pointerdown.stop
      class="relative z-20 flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 sm:px-4 border-b border-amber-950/60 bg-stone-950/85 backdrop-blur-md text-xs shrink-0"
    >
      <!-- Cluster Mode Switch -->
      <div class="inline-flex items-center rounded-xl bg-gray-950/90 p-1 border border-amber-500/20">
        <button
          type="button"
          @click="switchClusterMode('category')"
          class="px-2.5 py-1.5 rounded-lg font-semibold transition min-h-[34px]"
          :class="clusterMode === 'category' ? 'bg-amber-400/20 text-amber-200' : 'text-gray-400 hover:text-white'"
        >
          🧩 Thema
        </button>
        <button
          type="button"
          @click="switchClusterMode('goal')"
          class="px-2.5 py-1.5 rounded-lg font-semibold transition min-h-[34px]"
          :class="clusterMode === 'goal' ? 'bg-amber-400/20 text-amber-200' : 'text-gray-400 hover:text-white'"
        >
          🎯 Ziel
        </button>
      </div>

      <!-- Actions: Auto-Cluster + Zoom Controls -->
      <div class="flex items-center gap-1.5 flex-wrap">
        <button
          type="button"
          @click="autoCluster"
          :disabled="!wins.length"
          title="Alle Karten ordentlich in ihre Cluster einsortieren"
          class="px-3 py-1.5 rounded-xl bg-amber-400/15 hover:bg-amber-400/25 border border-amber-400/35 text-amber-200 font-bold transition min-h-[34px] disabled:opacity-40"
        >
          ✨ Auto-Clustern
        </button>

        <div class="inline-flex items-center rounded-xl bg-gray-950/90 border border-gray-800 overflow-hidden">
          <button
            type="button"
            @click="zoomBy(-0.15)"
            title="Herauszoomen"
            class="px-2.5 py-1.5 text-gray-300 hover:text-white hover:bg-gray-800/80 font-bold min-h-[34px] min-w-[34px]"
          >
            −
          </button>
          <span class="px-1.5 text-[11px] font-mono text-gray-400 min-w-[42px] text-center">
            {{ Math.round(zoom * 100) }}%
          </span>
          <button
            type="button"
            @click="zoomBy(0.15)"
            title="Heranzoomen"
            class="px-2.5 py-1.5 text-gray-300 hover:text-white hover:bg-gray-800/80 font-bold min-h-[34px] min-w-[34px]"
          >
            +
          </button>
        </div>

        <button
          type="button"
          @click="fitToView(); hasUserMovedCamera = false"
          title="Alle Cluster einpassen"
          class="px-2.5 py-1.5 rounded-xl bg-gray-950/90 hover:bg-gray-800 border border-gray-800 text-gray-200 font-semibold transition min-h-[34px]"
        >
          ⌖ Einpassen
        </button>

        <button
          v-if="fullscreen"
          type="button"
          @click="emit('close')"
          title="Vollbild-Board schließen (ESC)"
          class="px-3 py-1.5 rounded-xl bg-rose-500/20 hover:bg-rose-500/35 border border-rose-400/40 text-rose-100 font-bold transition min-h-[34px] flex items-center gap-1"
        >
          <span>✕</span>
          <span>Schließen</span>
        </button>
      </div>
    </div>

    <!-- Interactive Pan & Zoom Corkboard Viewport -->
    <div
      ref="viewportRef"
      @pointerdown="onBgPointerDown"
      @wheel.prevent="onWheel"
      class="relative w-full touch-none overflow-hidden cursor-grab active:cursor-grabbing"
      :class="fullscreen ? 'flex-1 h-full' : 'h-[540px] sm:h-[640px]'"
    >
      <!-- Empty State -->
      <div v-if="!wins.length" class="absolute inset-0 flex flex-col items-center justify-center text-center p-6 space-y-2 pointer-events-none">
        <div class="text-4xl">🏆</div>
        <p class="text-sm font-bold text-amber-100">Noch keine Wins auf der Wand</p>
        <p class="text-xs text-amber-100/70 max-w-sm">
          Sprich oben einfach deinen ersten Erfolg ein oder pinne ihn manuell an deine Pinnwand!
        </p>
      </div>

      <!-- World Transform Stage -->
      <div
        v-else
        class="absolute left-0 top-0 will-change-transform"
        :style="{
          transform: `translate(${panX}px, ${panY}px) scale(${zoom})`,
          transformOrigin: '0 0',
        }"
      >
        <!-- Translucent Cluster Islands -->
        <div
          v-for="isl in clusterIslands"
          :key="`island-${isl.key}`"
          class="absolute pointer-events-none rounded-[2.25rem] border-2 border-dashed transition-all duration-200"
          :style="{
            left: `${isl.left}px`,
            top: `${isl.top}px`,
            width: `${isl.width}px`,
            height: `${isl.height}px`,
            borderColor: isl.border,
            background: `radial-gradient(circle at 50% 45%, ${isl.tint}, transparent 78%)`,
          }"
        >
          <!-- Floating Cluster Header Pill -->
          <div
            class="absolute -top-4 left-1/2 -translate-x-1/2 px-3 py-1 rounded-full border shadow-lg backdrop-blur-md flex items-center gap-1.5 whitespace-nowrap text-xs font-bold"
            :class="isl.pill"
          >
            <span>{{ isl.emoji }}</span>
            <span>{{ isl.label }}</span>
            <span class="px-1.5 py-0.5 rounded-full bg-black/30 text-[10px] font-mono opacity-85">{{ isl.count }}</span>
          </div>
        </div>

        <!-- Cluster Center Pins -->
        <div
          v-for="isl in clusterIslands"
          :key="`pin-${isl.key}`"
          class="absolute pointer-events-none -translate-x-1/2 -translate-y-1/2 w-3.5 h-3.5 rounded-full bg-amber-300/80 border-2 border-amber-950 shadow-md ring-4 ring-amber-400/15"
          :style="{ left: `${isl.cx}px`, top: `${isl.cy}px` }"
        ></div>

        <!-- SVG Dashed Pin-Strings connecting Wins to their Cluster Center Pin -->
        <svg class="absolute left-0 top-0 pointer-events-none overflow-visible" width="1" height="1">
          <path
            v-for="str in pinStrings"
            :key="`str-${str.id}`"
            :d="str.d"
            fill="none"
            :stroke="str.stroke"
            stroke-width="1.75"
            stroke-dasharray="6 5"
            stroke-linecap="round"
          />
        </svg>

        <!-- Win Cards -->
        <div
          v-for="item in positionedWins"
          :key="item.win.id"
          @pointerdown="onCardPointerDown(item.win, $event)"
          class="absolute cursor-grab active:cursor-grabbing select-none pt-3"
          :class="
            draggingWinId === item.win.id && isDraggingCard
              ? 'z-30'
              : 'z-10 hover:z-20 transition-shadow'
          "
          :style="{
            width: `${CARD_WIDTH}px`,
            left: `${item.x}px`,
            top: `${item.y}px`,
            transform:
              draggingWinId === item.win.id && isDraggingCard
                ? 'translate(-50%, -50%) scale(1.04) rotate(0deg)'
                : `translate(-50%, -50%) rotate(${cardRotation(item.win.id)}deg)`,
            transition: draggingWinId === item.win.id && isDraggingCard ? 'none' : 'transform 150ms ease',
          }"
        >
          <!-- Red Thumbtack Pin -->
          <div class="w-3.5 h-3.5 rounded-full bg-rose-500 shadow-md border border-rose-300/60 mx-auto -mb-2 relative z-10"></div>

          <!-- Polaroid Card (with photo) -->
          <div
            v-if="item.win.cover_thumb_url"
            class="bg-stone-100 text-gray-900 rounded-lg p-2.5 pb-3.5 space-y-2"
            :class="draggingWinId === item.win.id && isDraggingCard ? 'shadow-[0_24px_45px_rgba(0,0,0,0.65)]' : 'shadow-xl'"
          >
            <img
              :src="item.win.cover_thumb_url"
              :alt="item.win.title"
              draggable="false"
              class="w-full aspect-square object-cover rounded pointer-events-none"
            />
            <div class="flex items-start justify-between gap-1">
              <span class="font-bold text-xs leading-snug line-clamp-2">{{ item.win.emoji }} {{ item.win.title }}</span>
              <button
                type="button"
                @pointerdown.stop
                @click.stop="emit('toggle-favorite', item.win, $event)"
                class="text-sm shrink-0 leading-none p-0.5 hover:scale-110 transition"
                title="Favorit umschalten"
              >
                {{ item.win.is_favorite ? '⭐' : '☆' }}
              </button>
            </div>
            <p v-if="item.win.quote" class="font-handwriting text-base text-gray-700 leading-tight line-clamp-2">
              {{ item.win.quote }}
            </p>
            <div class="flex items-center justify-between text-[10px] text-gray-500 font-mono">
              <span>{{ item.win.win_date }}</span>
              <span v-if="item.win.photos?.length > 1">📷 {{ item.win.photos.length }}</span>
            </div>
          </div>

          <!-- Sticky-Note Card (no photo) -->
          <div
            v-else
            class="rounded-xl p-3.5 border space-y-2"
            :class="[
              colorClasses[item.win.color] || colorClasses.amber || 'bg-amber-950/85 border-amber-500/40 text-amber-50',
              item.win.size === 'big' ? 'py-4' : '',
              draggingWinId === item.win.id && isDraggingCard ? 'shadow-[0_24px_45px_rgba(0,0,0,0.65)]' : 'shadow-xl',
            ]"
          >
            <div class="flex items-start justify-between gap-2">
              <span class="text-xl leading-none">{{ item.win.emoji }}</span>
              <button
                type="button"
                @pointerdown.stop
                @click.stop="emit('toggle-favorite', item.win, $event)"
                class="text-sm opacity-85 hover:opacity-100 hover:scale-110 transition leading-none p-0.5"
                title="Favorit umschalten"
              >
                {{ item.win.is_favorite ? '⭐' : '☆' }}
              </button>
            </div>
            <h3 class="font-bold text-xs sm:text-sm leading-snug line-clamp-2">{{ item.win.title }}</h3>
            <p v-if="item.win.quote" class="font-handwriting text-base sm:text-lg opacity-90 leading-tight line-clamp-2">
              {{ item.win.quote }}
            </p>
            <p v-else-if="item.win.description" class="text-[11px] opacity-80 line-clamp-2">
              {{ item.win.description }}
            </p>

            <div class="flex flex-wrap items-center justify-between gap-1 pt-0.5 text-[10px] opacity-75 font-mono">
              <span>{{ item.win.win_date }}</span>
              <span>{{ item.win.category }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- Subtle bottom-left helper hint -->
      <div class="pointer-events-none absolute bottom-2.5 left-3 px-2.5 py-1 rounded-full bg-black/45 border border-white/10 text-[10px] text-amber-100/70 backdrop-blur-sm">
        Ziehen zum Verschieben • Hintergrund ziehen &amp; Zoomen
      </div>
    </div>
  </div>
</template>
