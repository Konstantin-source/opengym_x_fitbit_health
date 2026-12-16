<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'

const props = defineProps({
  nodes: { type: Array, default: () => [] },
  links: { type: Array, default: () => [] },
  fullscreen: { type: Boolean, default: false },
  disableEsc: { type: Boolean, default: false },
})

const emit = defineEmits(['select-person', 'request-merge', 'request-connect', 'connect-family', 'close'])

const svgRef = ref(null)
const layoutMode = ref('circle') // 'circle' | 'recency'
const filterCircle = ref('')
const hoveredId = ref(null)
const draggingNodeId = ref(null)
const mergeTargetId = ref(null)
const connectMode = ref(false)
const connectFirstNode = ref(null)

// Camera (pan & zoom)
const viewBoxWidth = 860
const viewBoxHeight = 620
const panX = ref(0)
const panY = ref(0)
const zoom = ref(1)

// Physics simulation state
const simNodes = ref([]) // [{ ...person, x, y, vx, vy, r, targetR, fx, fy }]
let animFrame = null
let simAlpha = 1

// Pointer & multi-touch pinch-to-zoom state
const activePointers = new Map()
let draggingNode = null
let isPanning = false
let pointerStart = { x: 0, y: 0 }
let panStart = { x: 0, y: 0 }
let dragMoved = false
let pinchStartDist = 0
let pinchStartZoom = 1

const circleConfig = [
  { name: 'Partner·in', radius: 105, color: '#f472b6', angleStart: -Math.PI * 0.65, angleEnd: -Math.PI * 0.35 },
  { name: 'Enge Freunde', radius: 165, color: '#38bdf8', angleStart: -Math.PI * 0.25, angleEnd: Math.PI * 0.35 },
  { name: 'Familie', radius: 215, color: '#fb7185', angleStart: Math.PI * 0.45, angleEnd: Math.PI * 0.95 },
  { name: 'Freunde', radius: 265, color: '#10b981', angleStart: Math.PI * 1.0, angleEnd: Math.PI * 1.45 },
  { name: 'Kolleg·innen', radius: 315, color: '#94a3b8', angleStart: -Math.PI * 1.05, angleEnd: -Math.PI * 0.72 },
]

const circleRingMap = Object.fromEntries(circleConfig.map((c) => [c.name, c]))

const recencyRings = [
  { label: '≤ 7 Tage', radius: 115 },
  { label: '≤ 30 Tage', radius: 205 },
  { label: '> 30 Tage / Neu', radius: 295 },
]

function nodeRadius(p) {
  const base = 20
  const bonus = Math.min(13, Math.sqrt(p.total_count || 0) * 3.5)
  return Math.round(base + bonus)
}

function targetRingRadius(p) {
  if (layoutMode.value === 'recency') {
    if (p.days_since === null || p.days_since === undefined) return 295
    if (p.days_since <= 7) return 105 + (p.days_since / 7) * 35
    if (p.days_since <= 30) return 155 + ((p.days_since - 7) / 23) * 75
    return Math.min(315, 245 + Math.min(70, (p.days_since - 30) * 1.2))
  }
  return (circleRingMap[p.circle] || circleRingMap['Freunde']).radius
}

function initSimulation() {
  const prevById = Object.fromEntries(simNodes.value.map((n) => [n.id, n]))
  const grouped = {}
  for (const p of props.nodes) {
    const key = p.circle || 'Freunde'
    if (!grouped[key]) grouped[key] = []
    grouped[key].push(p)
  }

  const next = []
  props.nodes.forEach((p, globalIdx) => {
    const prev = prevById[p.id]
    const cfg = circleRingMap[p.circle] || circleRingMap['Freunde']
    const siblings = grouped[p.circle || 'Freunde'] || [p]
    const sibIdx = siblings.findIndex((s) => s.id === p.id)
    const t = siblings.length > 1 ? sibIdx / (siblings.length - 1) : 0.5
    const angle = cfg.angleStart + t * (cfg.angleEnd - cfg.angleStart) + ((globalIdx % 3) - 1) * 0.08
    const tr = targetRingRadius(p)

    next.push({
      ...p,
      r: nodeRadius(p),
      targetR: tr,
      preferredAngle: angle,
      x: prev ? prev.x : Math.cos(angle) * tr,
      y: prev ? prev.y : Math.sin(angle) * tr,
      vx: prev ? prev.vx * 0.2 : 0,
      vy: prev ? prev.vy * 0.2 : 0,
      fx: null,
      fy: null,
    })
  })

  simNodes.value = next
  simAlpha = 1.0
  startLoop()
}

function stepSimulation() {
  const nodes = simNodes.value
  if (!nodes.length) return

  const nodeMap = new Map(nodes.map((n) => [n.id, n]))
  const k = Math.max(0.06, simAlpha)

  // 1. Radial gravity toward target ring + subtle sector guidance
  for (const n of nodes) {
    if (n.fx !== null) {
      n.x = n.fx
      n.y = n.fy
      n.vx = 0
      n.vy = 0
      continue
    }
    const dist = Math.hypot(n.x, n.y) || 0.001
    const radialDiff = n.targetR - dist
    n.vx += (n.x / dist) * radialDiff * 0.065 * k
    n.vy += (n.y / dist) * radialDiff * 0.065 * k

    // Gentle angular pull in circle mode so circles cluster cleanly
    if (layoutMode.value === 'circle') {
      const tx = Math.cos(n.preferredAngle) * n.targetR
      const ty = Math.sin(n.preferredAngle) * n.targetR
      n.vx += (tx - n.x) * 0.014 * k
      n.vy += (ty - n.y) * 0.014 * k
    }
  }

  // 2. Co-occurrence attraction between linked people
  for (const link of props.links) {
    const a = nodeMap.get(link.source)
    const b = nodeMap.get(link.target)
    if (!a || !b) continue
    const dx = b.x - a.x
    const dy = b.y - a.y
    const dist = Math.hypot(dx, dy) || 1
    const desired = Math.max(a.r + b.r + 36, 95 - Math.min(35, link.weight * 8))
    const force = ((dist - desired) * 0.012 * Math.min(3, link.weight)) * k
    const ux = dx / dist
    const uy = dy / dist
    if (a.fx === null) {
      a.vx += ux * force
      a.vy += uy * force
    }
    if (b.fx === null) {
      b.vx -= ux * force
      b.vy -= uy * force
    }
  }

  // 3. Repulsion between all pairs (prevent overlap) + keep clear of center ("Du")
  for (let i = 0; i < nodes.length; i++) {
    const a = nodes[i]
    // Repel from center "Du" node (radius ~36)
    const cDist = Math.hypot(a.x, a.y) || 0.001
    const minCenter = a.r + 58
    if (cDist < minCenter && a.fx === null) {
      const push = (minCenter - cDist) * 0.25
      a.vx += (a.x / cDist) * push
      a.vy += (a.y / cDist) * push
    }

    for (let j = i + 1; j < nodes.length; j++) {
      const b = nodes[j]
      const dx = b.x - a.x
      const dy = b.y - a.y
      const dist = Math.hypot(dx, dy) || 0.01
      const minDist = a.r + b.r + 28
      if (dist < minDist) {
        const push = ((minDist - dist) / dist) * 0.45
        if (a.fx === null) {
          a.vx -= dx * push
          a.vy -= dy * push
        }
        if (b.fx === null) {
          b.vx += dx * push
          b.vy += dy * push
        }
      } else if (dist < 170) {
        const rep = (120 / (dist * dist)) * k
        const ux = dx / dist
        const uy = dy / dist
        if (a.fx === null) {
          a.vx -= ux * rep
          a.vy -= uy * rep
        }
        if (b.fx === null) {
          b.vx += ux * rep
          b.vy += uy * rep
        }
      }
    }
  }

  // 4. Integrate with damping
  for (const n of nodes) {
    if (n.fx !== null) continue
    n.vx *= 0.82
    n.vy *= 0.82
    n.x += n.vx
    n.y += n.vy
  }

  simAlpha *= 0.97
}

function startLoop() {
  if (animFrame) cancelAnimationFrame(animFrame)
  const tick = () => {
    stepSimulation()
    if (simAlpha > 0.015 || draggingNode) {
      animFrame = requestAnimationFrame(tick)
    } else {
      animFrame = null
    }
  }
  animFrame = requestAnimationFrame(tick)
}

watch(
  () => [props.nodes, props.links],
  () => initSimulation(),
  { deep: true }
)

watch(layoutMode, () => {
  for (const n of simNodes.value) {
    n.targetR = targetRingRadius(n)
  }
  simAlpha = 1.0
  startLoop()
})

const simNodeMap = computed(() => {
  const m = {}
  for (const n of simNodes.value) m[n.id] = n
  return m
})

const visibleNodeIds = computed(() => {
  if (!filterCircle.value) return new Set(simNodes.value.map((n) => n.id))
  return new Set(simNodes.value.filter((n) => n.circle === filterCircle.value).map((n) => n.id))
})

const connectedToHovered = computed(() => {
  if (hoveredId.value === null) return null
  const s = new Set([hoveredId.value])
  for (const l of props.links) {
    if (l.source === hoveredId.value) s.add(l.target)
    if (l.target === hoveredId.value) s.add(l.source)
  }
  return s
})

const hoveredNode = computed(() =>
  hoveredId.value !== null ? simNodeMap.value[hoveredId.value] || null : null
)

const hoveredCoLinks = computed(() => {
  if (hoveredId.value === null) return []
  return props.links
    .filter((l) => l.source === hoveredId.value || l.target === hoveredId.value)
    .map((l) => {
      const otherId = l.source === hoveredId.value ? l.target : l.source
      return { ...l, otherName: simNodeMap.value[otherId]?.name || '' }
    })
    .filter((l) => l.otherName)
})

function isNodeDimmed(n) {
  if (filterCircle.value && !visibleNodeIds.value.has(n.id)) return true
  if (connectedToHovered.value && !connectedToHovered.value.has(n.id)) return true
  return false
}

function isLinkDimmed(l) {
  if (filterCircle.value && (!visibleNodeIds.value.has(l.source) || !visibleNodeIds.value.has(l.target))) {
    return true
  }
  if (hoveredId.value !== null && l.source !== hoveredId.value && l.target !== hoveredId.value) {
    return true
  }
  return false
}

function centerLinkWidth(n) {
  return Math.min(4.5, 1.2 + Math.sqrt(n.total_count || 0) * 0.9)
}

function clientToSvg(clientX, clientY) {
  const svg = svgRef.value
  if (!svg) return { x: 0, y: 0 }
  const rect = svg.getBoundingClientRect()
  const scaleX = viewBoxWidth / rect.width
  const scaleY = viewBoxHeight / rect.height
  const rawX = (clientX - rect.left) * scaleX - viewBoxWidth / 2
  const rawY = (clientY - rect.top) * scaleY - viewBoxHeight / 2
  return {
    x: (rawX - panX.value) / zoom.value,
    y: (rawY - panY.value) / zoom.value,
  }
}

function getPinchDistance() {
  const pts = Array.from(activePointers.values())
  if (pts.length < 2) return 0
  return Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y)
}

function beginPinchIfTwoPointers() {
  if (activePointers.size === 2) {
    if (draggingNode) {
      draggingNode.fx = null
      draggingNode.fy = null
      draggingNode = null
    }
    isPanning = false
    pinchStartDist = getPinchDistance() || 1
    pinchStartZoom = zoom.value
    return true
  }
  return false
}

const draggedNodeObj = computed(() =>
  draggingNodeId.value !== null ? simNodeMap.value[draggingNodeId.value] || null : null
)
const mergeTargetObj = computed(() =>
  mergeTargetId.value !== null ? simNodeMap.value[mergeTargetId.value] || null : null
)

function findMergeTarget(dragged) {
  if (!dragged) return null
  let best = null
  let bestDist = Infinity
  for (const n of simNodes.value) {
    if (n.id === dragged.id) continue
    const dist = Math.hypot(n.x - dragged.x, n.y - dragged.y)
    const threshold = (n.r + dragged.r) * 0.95
    if (dist < threshold && dist < bestDist) {
      best = n
      bestDist = dist
    }
  }
  return best
}

function toggleConnectMode() {
  connectMode.value = !connectMode.value
  connectFirstNode.value = null
}

function onNodePointerDown(n, e) {
  e.stopPropagation()
  if (connectMode.value) {
    if (!connectFirstNode.value) {
      connectFirstNode.value = n
    } else if (connectFirstNode.value.id === n.id) {
      connectFirstNode.value = null
    } else {
      emit('request-connect', { source: connectFirstNode.value, target: n })
      connectFirstNode.value = null
    }
    return
  }
  activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (beginPinchIfTwoPointers()) return

  draggingNode = n
  draggingNodeId.value = n.id
  mergeTargetId.value = null
  dragMoved = false
  pointerStart = { x: e.clientX, y: e.clientY }
  const pt = clientToSvg(e.clientX, e.clientY)
  n.fx = pt.x
  n.fy = pt.y
  simAlpha = 0.5
  startLoop()
}

function onBgPointerDown(e) {
  activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (beginPinchIfTwoPointers()) return

  isPanning = true
  pointerStart = { x: e.clientX, y: e.clientY }
  panStart = { x: panX.value, y: panY.value }
}

function onPointerMove(e) {
  if (activePointers.has(e.pointerId)) {
    activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  }

  if (activePointers.size >= 2 && pinchStartDist > 0) {
    const dist = getPinchDistance()
    if (dist > 0) {
      const nextZoom = pinchStartZoom * (dist / pinchStartDist)
      zoom.value = Math.min(2.4, Math.max(0.45, Number(nextZoom.toFixed(2))))
    }
    return
  }

  if (draggingNode) {
    const dx = e.clientX - pointerStart.x
    const dy = e.clientY - pointerStart.y
    if (Math.hypot(dx, dy) > 6) dragMoved = true
    const pt = clientToSvg(e.clientX, e.clientY)
    draggingNode.fx = pt.x
    draggingNode.fy = pt.y
    draggingNode.x = pt.x
    draggingNode.y = pt.y
    const target = dragMoved ? findMergeTarget(draggingNode) : null
    mergeTargetId.value = target ? target.id : null
  } else if (isPanning && svgRef.value) {
    const rect = svgRef.value.getBoundingClientRect()
    const scaleX = viewBoxWidth / rect.width
    const scaleY = viewBoxHeight / rect.height
    panX.value = panStart.x + (e.clientX - pointerStart.x) * scaleX
    panY.value = panStart.y + (e.clientY - pointerStart.y) * scaleY
  }
}

function onPointerUp(e) {
  activePointers.delete(e.pointerId)
  if (activePointers.size < 2) {
    pinchStartDist = 0
  }

  if (draggingNode) {
    const released = draggingNode
    const targetId = mergeTargetId.value
    draggingNode = null
    draggingNodeId.value = null
    mergeTargetId.value = null
    released.fx = null
    released.fy = null
    if (!dragMoved) {
      emit('select-person', released)
    } else if (targetId !== null) {
      const target = simNodeMap.value[targetId]
      if (target && target.id !== released.id) {
        emit('request-merge', { source: released, target })
      }
      simAlpha = 0.45
      startLoop()
    } else {
      simAlpha = 0.45
      startLoop()
    }
  }
  isPanning = false
}

function onWheel(e) {
  e.preventDefault()
  const factor = e.deltaY < 0 ? 1.1 : 0.9
  zoom.value = Math.min(2.4, Math.max(0.45, Number((zoom.value * factor).toFixed(2))))
}

function resetCamera() {
  panX.value = 0
  panY.value = 0
  zoom.value = 1
}

function zoomStep(delta) {
  zoom.value = Math.min(2.4, Math.max(0.45, Number((zoom.value + delta).toFixed(2))))
}

let prevBodyOverflow = ''

function onKeyDown(e) {
  if (props.fullscreen && !props.disableEsc && e.key === 'Escape') {
    emit('close')
  }
}

onMounted(() => {
  if (props.fullscreen && typeof document !== 'undefined') {
    prevBodyOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
  }
  initSimulation()
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
  window.addEventListener('pointercancel', onPointerUp)
  window.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  if (animFrame) cancelAnimationFrame(animFrame)
  if (props.fullscreen && typeof document !== 'undefined') {
    document.body.style.overflow = prevBodyOverflow
  }
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  window.removeEventListener('pointercancel', onPointerUp)
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <div
    class="bg-gray-900 overflow-hidden"
    :class="fullscreen ? 'fixed inset-0 z-[60] flex flex-col w-screen h-[100dvh]' : 'border border-gray-800 rounded-3xl shadow-2xl space-y-0'"
  >
    <!-- Graph Controls Bar -->
    <div class="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-gray-800 bg-gray-950/90 backdrop-blur-md text-xs shrink-0">
      <!-- Layout Mode Switch -->
      <div class="inline-flex rounded-xl bg-gray-900 p-1 border border-gray-800">
        <button
          type="button"
          @click="layoutMode = 'circle'"
          class="px-2.5 py-1 rounded-lg font-semibold transition"
          :class="layoutMode === 'circle' ? 'bg-pink-500/20 text-pink-300' : 'text-gray-400 hover:text-white'"
        >
          🎯 Nach Kreis
        </button>
        <button
          type="button"
          @click="layoutMode = 'recency'"
          class="px-2.5 py-1 rounded-lg font-semibold transition"
          :class="layoutMode === 'recency' ? 'bg-sky-500/20 text-sky-300' : 'text-gray-400 hover:text-white'"
        >
          ⏱️ Nach Aktualität
        </button>
      </div>

      <!-- Circle Filter Pills (horizontally scrollable on mobile) -->
      <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar sm:flex-wrap flex-1 min-w-0 pb-0.5 sm:pb-0">
        <button
          type="button"
          @click="filterCircle = ''"
          class="px-2.5 py-1.5 rounded-full text-[11px] font-semibold border transition shrink-0"
          :class="!filterCircle ? 'bg-white/10 border-white/25 text-white' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
        >
          Alle ({{ nodes.length }})
        </button>
        <button
          v-for="c in circleConfig"
          :key="c.name"
          type="button"
          @click="filterCircle = filterCircle === c.name ? '' : c.name"
          class="px-2.5 py-1.5 rounded-full text-[11px] font-semibold border transition flex items-center gap-1.5 shrink-0"
          :class="filterCircle === c.name ? 'bg-gray-800 border-gray-500 text-white' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
        >
          <span class="w-2 h-2 rounded-full" :style="{ backgroundColor: c.color }"></span>
          <span>{{ c.name }}</span>
        </button>
      </div>

        <button
          type="button"
          @click="toggleConnectMode"
          class="px-2.5 py-1.5 rounded-xl font-semibold border transition min-h-[34px] shrink-0"
          :class="connectMode ? 'bg-violet-500/25 border-violet-400 text-violet-200' : 'bg-gray-900 border-gray-800 text-gray-300 hover:text-white'"
          title="Zwei Personen durch Antippen miteinander verbinden"
        >
          {{ connectMode ? '🔗 Verbinden aktiv' : '🔗 Verbinden' }}
        </button>

        <button
          type="button"
          @click="emit('connect-family')"
          class="px-2.5 py-1.5 rounded-xl bg-rose-500/15 hover:bg-rose-500/25 border border-rose-400/35 text-rose-200 font-semibold transition min-h-[34px] shrink-0"
          title="Alle Personen im Kreis Familie miteinander verbinden"
        >
          👨‍👩‍👧‍👦 Familie vernetzen
        </button>

      <button
        v-if="fullscreen"
        type="button"
        @click="emit('close')"
        title="Vollbild schließen (ESC)"
        class="px-3 py-1.5 rounded-xl bg-rose-500/20 hover:bg-rose-500/35 border border-rose-400/40 text-rose-100 font-bold transition min-h-[34px] flex items-center gap-1 shrink-0"
      >
        <span>✕</span>
        <span>Schließen</span>
      </button>
    </div>

    <!-- Interactive SVG Canvas -->
    <div
      class="relative bg-[radial-gradient(circle_at_center,_rgba(56,189,248,0.06)_0%,_rgba(3,7,18,0.98)_72%)] select-none touch-none"
      :class="fullscreen ? 'flex-1 min-h-0' : ''"
    >
      <svg
        ref="svgRef"
        :viewBox="`${-viewBoxWidth / 2} ${-viewBoxHeight / 2} ${viewBoxWidth} ${viewBoxHeight}`"
        class="w-full cursor-grab active:cursor-grabbing block"
        :class="fullscreen ? 'h-full' : 'h-[380px] sm:h-[540px]'"
        @pointerdown="onBgPointerDown"
        @wheel="onWheel"
      >
        <defs>
          <radialGradient id="meAura" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.35" />
            <stop offset="100%" stop-color="#38bdf8" stop-opacity="0" />
          </radialGradient>
          <linearGradient id="meNodeGrad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stop-color="#38bdf8" />
            <stop offset="100%" stop-color="#10b981" />
          </linearGradient>
        </defs>

        <g :transform="`translate(${panX}, ${panY}) scale(${zoom})`">
          <!-- Concentric Guide Rings -->
          <template v-if="layoutMode === 'circle'">
            <g v-for="ring in circleConfig" :key="'ring-' + ring.name">
              <circle
                cx="0"
                cy="0"
                :r="ring.radius"
                fill="none"
                :stroke="filterCircle === ring.name ? ring.color : '#1f2937'"
                :stroke-opacity="filterCircle === ring.name ? 0.55 : 0.75"
                stroke-width="1"
                stroke-dasharray="4 6"
              />
              <text
                x="0"
                :y="-ring.radius + 12"
                text-anchor="middle"
                class="fill-gray-600 text-[9px] font-mono uppercase tracking-wider pointer-events-none"
              >
                {{ ring.name }}
              </text>
            </g>
          </template>

          <template v-else>
            <g v-for="ring in recencyRings" :key="'rec-' + ring.label">
              <circle
                cx="0"
                cy="0"
                :r="ring.radius"
                fill="none"
                stroke="#1f2937"
                stroke-width="1"
                stroke-dasharray="4 6"
              />
              <text
                x="0"
                :y="-ring.radius + 12"
                text-anchor="middle"
                class="fill-gray-600 text-[9px] font-mono uppercase tracking-wider pointer-events-none"
              >
                {{ ring.label }}
              </text>
            </g>
          </template>

          <!-- Edges: Center ("Du") -> Each Person -->
          <g>
            <line
              v-for="n in simNodes"
              :key="'me-' + n.id"
              x1="0"
              y1="0"
              :x2="n.x"
              :y2="n.y"
              :stroke="n.overdue_reconnect ? '#f59e0b' : n.color"
              :stroke-width="centerLinkWidth(n)"
              :stroke-dasharray="n.overdue_reconnect ? '5 5' : undefined"
              :stroke-opacity="isNodeDimmed(n) ? 0.06 : hoveredId === n.id ? 0.85 : 0.28"
              class="transition-opacity duration-200"
            />
          </g>

          <!-- Co-occurrence Edges: Person <-> Person (shared days or wins) -->
          <g>
            <template v-for="l in links" :key="`co-${l.source}-${l.target}`">
              <line
                v-if="simNodeMap[l.source] && simNodeMap[l.target]"
                :x1="simNodeMap[l.source].x"
                :y1="simNodeMap[l.source].y"
                :x2="simNodeMap[l.target].x"
                :y2="simNodeMap[l.target].y"
                stroke="#a78bfa"
                :stroke-width="Math.min(4, 1.3 + l.weight * 0.7)"
                :stroke-opacity="isLinkDimmed(l) ? 0.05 : hoveredId !== null ? 0.85 : 0.48"
                stroke-linecap="round"
                class="transition-opacity duration-200"
              />
            </template>
          </g>

          <!-- Center Node: "Du" -->
          <g>
            <circle cx="0" cy="0" r="64" fill="url(#meAura)" />
            <circle cx="0" cy="0" r="30" fill="url(#meNodeGrad)" stroke="#030712" stroke-width="4" />
            <text x="0" y="4" text-anchor="middle" class="fill-gray-950 font-black text-xs pointer-events-none">
              DU
            </text>
          </g>

          <!-- Person Nodes -->
          <g
            v-for="n in simNodes"
            :key="'node-' + n.id"
            :transform="`translate(${n.x}, ${n.y})`"
            class="cursor-pointer transition-opacity duration-200"
            :style="{ opacity: isNodeDimmed(n) ? 0.18 : 1 }"
            @pointerenter="hoveredId = n.id"
            @pointerleave="hoveredId = null"
            @pointerdown="onNodePointerDown(n, $event)"
          >
            <!-- Merge Target Halo -->
            <circle
              v-if="mergeTargetId === n.id"
              cx="0"
              cy="0"
              :r="n.r + 10"
              fill="rgba(244, 114, 182, 0.2)"
              stroke="#f472b6"
              stroke-width="2.5"
              stroke-dasharray="5 3"
            />

            <!-- Connect Source Halo -->
            <circle
              v-if="connectFirstNode?.id === n.id"
              cx="0"
              cy="0"
              :r="n.r + 10"
              fill="rgba(167, 139, 250, 0.22)"
              stroke="#a78bfa"
              stroke-width="2.5"
            />

            <!-- Pulsing Reconnect Halo -->
            <circle
              v-if="n.overdue_reconnect"
              cx="0"
              cy="0"
              :r="n.r + 7"
              fill="none"
              stroke="#f59e0b"
              stroke-width="2"
              stroke-dasharray="4 3"
              opacity="0.85"
            />

            <!-- Hover Halo -->
            <circle
              v-if="hoveredId === n.id"
              cx="0"
              cy="0"
              :r="n.r + 6"
              :fill="n.color"
              opacity="0.22"
            />

            <!-- Main Node Circle -->
            <circle
              cx="0"
              cy="0"
              :r="n.r"
              :fill="n.color"
              stroke="#030712"
              stroke-width="3"
            />

            <!-- Initials -->
            <text
              x="0"
              y="4"
              text-anchor="middle"
              class="fill-gray-950 font-black text-[11px] pointer-events-none"
            >
              {{ n.name.slice(0, 2).toUpperCase() }}
            </text>

            <!-- Interaction Count Badge -->
            <g v-if="n.total_count > 0" :transform="`translate(${n.r * 0.72}, ${-n.r * 0.72})`">
              <circle cx="0" cy="0" r="9" fill="#030712" :stroke="n.color" stroke-width="1.5" />
              <text x="0" y="3" text-anchor="middle" class="fill-white font-mono text-[8px] font-bold pointer-events-none">
                {{ n.total_count }}
              </text>
            </g>

            <!-- Name Pill below Node -->
            <g :transform="`translate(0, ${n.r + 14})`">
              <rect
                :x="-Math.max(28, n.name.length * 4.2)"
                y="-9"
                :width="Math.max(56, n.name.length * 8.4)"
                height="16"
                rx="8"
                fill="#030712"
                fill-opacity="0.82"
              />
              <text
                x="0"
                y="2"
                text-anchor="middle"
                class="fill-gray-100 text-[10px] font-semibold pointer-events-none"
              >
                {{ n.name }}
              </text>
            </g>
          </g>
        </g>
      </svg>

      <!-- Merge Drop Banner -->
      <div
        v-if="draggedNodeObj && mergeTargetObj"
        class="pointer-events-none absolute top-3 left-1/2 -translate-x-1/2 z-20 px-4 py-2 rounded-full bg-pink-950/95 border border-pink-400/60 text-xs font-bold text-pink-100 shadow-2xl whitespace-nowrap"
      >
        🔀 Loslassen, um „{{ draggedNodeObj.name }}“ in „{{ mergeTargetObj.name }}“ zu verschmelzen
      </div>

      <!-- Connect Mode Banner -->
      <div
        v-else-if="connectMode"
        class="pointer-events-none absolute top-3 left-1/2 -translate-x-1/2 z-20 px-4 py-2 rounded-full bg-violet-950/95 border border-violet-400/60 text-xs font-bold text-violet-100 shadow-2xl whitespace-nowrap"
      >
        {{ connectFirstNode ? `🔗 Tippe eine zweite Person an, um sie mit „${connectFirstNode.name}“ zu verbinden` : '🔗 Verbinden-Modus: Tippe erst Person A, dann Person B an' }}
      </div>

      <!-- Empty State Overlay -->
      <div
        v-if="!nodes.length"
        class="absolute inset-x-4 bottom-6 flex justify-center pointer-events-none"
      >
        <div class="bg-gray-950/90 border border-gray-800 rounded-2xl px-5 py-3 text-center max-w-md backdrop-blur-md">
          <p class="text-xs font-bold text-white">Dein soziales Netzwerk wartet auf die ersten Verbindungen</p>
          <p class="text-[11px] text-gray-400 mt-0.5">
            Füge oben Personen hinzu oder erwähne Namen beim Einsprechen – gemeinsame Tage & Wins verknüpfen sie automatisch miteinander.
          </p>
        </div>
      </div>

      <!-- Hover Info Tooltip Card -->
      <div
        v-if="hoveredNode"
        class="absolute top-3 left-3 bg-gray-950/92 border border-gray-800 rounded-2xl px-3.5 py-2.5 backdrop-blur-md max-w-xs pointer-events-none shadow-xl space-y-1"
      >
        <div class="flex items-center gap-2">
          <span class="w-2.5 h-2.5 rounded-full shrink-0" :style="{ backgroundColor: hoveredNode.color }"></span>
          <span class="text-xs font-black text-white">{{ hoveredNode.name }}</span>
          <span class="text-[10px] text-gray-400">• {{ hoveredNode.circle }}</span>
        </div>
        <p class="text-[11px] text-gray-300">
          {{ hoveredNode.days_since !== null ? `Zuletzt vor ${hoveredNode.days_since} Tagen` : 'Noch kein Kontakt geloggt' }}
          • <b>{{ hoveredNode.total_count }}×</b> gesamt
        </p>
        <p v-if="hoveredNode.overdue_reconnect" class="text-[11px] text-amber-300 font-semibold">
          🤝 Reconnect fällig (alle {{ hoveredNode.reconnect_every_days }} Tage)
        </p>
        <p v-if="hoveredCoLinks.length" class="text-[10px] text-violet-300">
          🔗 Verbunden mit: {{ hoveredCoLinks.map((c) => c.contexts?.length ? `${c.otherName} (${c.contexts[0]})` : `${c.otherName} (${c.weight}×)`).join(', ') }}
        </p>
      </div>

      <!-- Zoom & Recenter Controls -->
      <div class="absolute bottom-3 right-3 flex items-center gap-1.5 bg-gray-950/85 border border-gray-800 rounded-2xl p-1 backdrop-blur-md">
        <button type="button" @click="zoomStep(0.2)" class="w-10 h-10 rounded-xl hover:bg-gray-800 text-gray-200 font-bold text-base" title="Heranzoomen">+</button>
        <button type="button" @click="zoomStep(-0.2)" class="w-10 h-10 rounded-xl hover:bg-gray-800 text-gray-200 font-bold text-base" title="Herauszoomen">−</button>
        <button type="button" @click="resetCamera" class="px-3 h-10 rounded-xl hover:bg-gray-800 text-gray-300 text-xs font-semibold" title="Zentrieren">⌖</button>
      </div>
    </div>

    <!-- Subtle Legend Footer -->
    <div class="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 border-t border-gray-800 bg-gray-950/60 text-[11px] text-gray-400">
      <div class="flex flex-wrap items-center gap-4">
        <span class="flex items-center gap-1.5">
          <span class="w-4 h-0.5 bg-violet-400 inline-block rounded"></span> Gemeinsame Erlebnisse / Verbindungen
        </span>
        <span class="flex items-center gap-1.5">
          <span class="w-3 h-3 rounded-full border border-dashed border-amber-400 inline-block"></span> Reconnect fällig
        </span>
      </div>
      <span>Ziehen & Pinch-to-Zoom • Tippen für Details</span>
    </div>
  </div>
</template>
