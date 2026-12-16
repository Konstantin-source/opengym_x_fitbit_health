<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'

const props = defineProps({
  themes: { type: Array, default: () => [] },
  selectedId: { type: Number, default: null },
  fullscreen: { type: Boolean, default: false },
  disableEsc: { type: Boolean, default: false },
})

const emit = defineEmits(['select-theme', 'close'])

const svgRef = ref(null)
const filterCategory = ref('')
const hoveredId = ref(null)

// Camera (pan & zoom)
const viewBoxWidth = 860
const viewBoxHeight = 620
const panX = ref(0)
const panY = ref(0)
const zoom = ref(1)

// Physics simulation state
const simNodes = ref([])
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

const statusLabels = {
  active: { label: 'Aktiv', badgeClass: 'bg-rose-500/20 text-rose-300 border-rose-500/35' },
  easing: { label: 'Wird leichter', badgeClass: 'bg-amber-500/20 text-amber-300 border-amber-500/35' },
  resolved: { label: 'Gelöst', badgeClass: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/35' },
}

const guideRings = [
  { label: 'Nah & Aktiv', radius: 115 },
  { label: 'Präsent', radius: 205 },
  { label: 'Verblassend', radius: 295 },
]

const categories = computed(() => {
  const counts = new Map()
  for (const t of props.themes) {
    const cat = (t.category || 'Allgemein').trim()
    counts.set(cat, (counts.get(cat) || 0) + 1)
  }
  return Array.from(counts.entries()).map(([name, count]) => ({ name, count }))
})

function resolveBubbleRadius(t) {
  const raw = Number(t.bubble_radius)
  if (Number.isFinite(raw) && raw > 0) {
    return Math.max(24, Math.min(72, raw))
  }
  const intensity = Number(t.intensity) || 5
  return Math.round(28 + intensity * 2.8)
}

function resolveTargetRing(t) {
  const raw = Number(t.ring_distance)
  if (Number.isFinite(raw) && raw > 0) {
    if (raw <= 1.5) return 95 + raw * 200
    return Math.max(92, Math.min(315, raw))
  }
  if (t.status === 'resolved') return 295
  if (t.status === 'easing') return 215
  return 130
}

function resolveOpacity(t) {
  const raw = Number(t.bubble_opacity)
  if (Number.isFinite(raw)) {
    return Math.max(0.2, Math.min(1, raw))
  }
  if (t.status === 'resolved') return 0.42
  if (t.status === 'easing') return 0.72
  return 0.96
}

function wrapTitleLines(title, radius) {
  const text = (title || 'Thema').trim()
  const maxChars = Math.max(8, Math.floor((radius * 1.45) / 6.2))
  const words = text.split(/\s+/)
  const lines = []
  let current = ''

  for (const word of words) {
    if (!current) {
      current = word.length > maxChars ? word.slice(0, maxChars - 1) + '…' : word
    } else if ((current + ' ' + word).length <= maxChars) {
      current += ' ' + word
    } else {
      lines.push(current)
      current = word.length > maxChars ? word.slice(0, maxChars - 1) + '…' : word
      if (lines.length >= 2) break
    }
  }
  if (current && lines.length < 2) {
    lines.push(current)
  } else if (current && lines.length === 2 && !lines[1].endsWith('…')) {
    const joined = lines[1]
    if (text.length > lines[0].length + joined.length + 1) {
      lines[1] = joined.slice(0, Math.max(3, maxChars - 1)) + '…'
    }
  }
  return lines.slice(0, 2)
}

function initSimulation() {
  const prevById = Object.fromEntries(simNodes.value.map((n) => [n.id, n]))
  const total = Math.max(1, props.themes.length)

  const next = props.themes.map((t, idx) => {
    const prev = prevById[t.id]
    const r = resolveBubbleRadius(t)
    const targetR = resolveTargetRing(t)
    const angle = (idx / total) * Math.PI * 2 - Math.PI / 2 + ((idx % 2) * 0.14)

    return {
      ...t,
      r,
      targetR,
      baseOpacity: resolveOpacity(t),
      preferredAngle: angle,
      lines: wrapTitleLines(t.title, r),
      x: prev ? prev.x : Math.cos(angle) * targetR,
      y: prev ? prev.y : Math.sin(angle) * targetR,
      vx: prev ? prev.vx * 0.2 : 0,
      vy: prev ? prev.vy * 0.2 : 0,
      fx: null,
      fy: null,
    }
  })

  simNodes.value = next
  simAlpha = 1.0
  startLoop()
}

function stepSimulation() {
  const nodes = simNodes.value
  if (!nodes.length) return

  const k = Math.max(0.06, simAlpha)

  // 1. Radial gravity toward ring_distance + subtle angular dispersion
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
    n.vx += (n.x / dist) * radialDiff * 0.068 * k
    n.vy += (n.y / dist) * radialDiff * 0.068 * k

    const tx = Math.cos(n.preferredAngle) * n.targetR
    const ty = Math.sin(n.preferredAngle) * n.targetR
    n.vx += (tx - n.x) * 0.008 * k
    n.vy += (ty - n.y) * 0.008 * k
  }

  // 2. Repulsion from center focal aura + between all bubble pairs
  for (let i = 0; i < nodes.length; i++) {
    const a = nodes[i]
    const cDist = Math.hypot(a.x, a.y) || 0.001
    const minCenter = a.r + 62
    if (cDist < minCenter && a.fx === null) {
      const push = (minCenter - cDist) * 0.28
      a.vx += (a.x / cDist) * push
      a.vy += (a.y / cDist) * push
    }

    for (let j = i + 1; j < nodes.length; j++) {
      const b = nodes[j]
      const dx = b.x - a.x
      const dy = b.y - a.y
      const dist = Math.hypot(dx, dy) || 0.01
      const minDist = a.r + b.r + 22
      if (dist < minDist) {
        const push = ((minDist - dist) / dist) * 0.48
        if (a.fx === null) {
          a.vx -= dx * push
          a.vy -= dy * push
        }
        if (b.fx === null) {
          b.vx += dx * push
          b.vy += dy * push
        }
      } else if (dist < 195) {
        const rep = (110 / (dist * dist)) * k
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

  // 3. Integrate with damping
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
  () => props.themes,
  () => initSimulation(),
  { deep: true }
)

const simNodeMap = computed(() => {
  const m = {}
  for (const n of simNodes.value) m[n.id] = n
  return m
})

const hoveredNode = computed(() =>
  hoveredId.value !== null ? simNodeMap.value[hoveredId.value] || null : null
)

function isNodeFilteredOut(n) {
  if (!filterCategory.value) return false
  return (n.category || 'Allgemein').trim() !== filterCategory.value
}

function nodeGroupOpacity(n) {
  if (isNodeFilteredOut(n)) return 0.14
  return n.baseOpacity
}

function isHighWeightActive(n) {
  return n.status === 'active' && Number(n.effective_weight ?? 0) >= 0.55
}

function nodeColor(n) {
  return n.color || '#38bdf8'
}

function formatDaysSince(days) {
  if (days === null || days === undefined) return 'Noch kein Datum'
  if (days === 0) return 'Heute erwähnt'
  if (days === 1) return 'Vor 1 Tag'
  return `Vor ${days} Tagen`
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

function onNodePointerDown(n, e) {
  e.stopPropagation()
  activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (beginPinchIfTwoPointers()) return

  draggingNode = n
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
    draggingNode = null
    released.fx = null
    released.fy = null
    if (!dragMoved) {
      emit('select-theme', released)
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
    :class="fullscreen ? 'fixed inset-0 z-[60] flex flex-col w-screen h-[100dvh]' : 'border border-gray-800 rounded-3xl shadow-2xl'"
  >
    <!-- Controls Bar: Category Filter Pills -->
    <div class="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-gray-800 bg-gray-950/90 backdrop-blur-md text-xs shrink-0">
      <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar sm:flex-wrap flex-1 min-w-0 pb-0.5 sm:pb-0">
        <button
          type="button"
          @click="filterCategory = ''"
          class="px-2.5 py-1.5 rounded-full text-[11px] font-semibold border transition shrink-0"
          :class="!filterCategory ? 'bg-white/10 border-white/25 text-white' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
        >
          Alle ({{ themes.length }})
        </button>
        <button
          v-for="cat in categories"
          :key="cat.name"
          type="button"
          @click="filterCategory = filterCategory === cat.name ? '' : cat.name"
          class="px-2.5 py-1.5 rounded-full text-[11px] font-semibold border transition flex items-center gap-1.5 shrink-0"
          :class="filterCategory === cat.name ? 'bg-cyan-500/20 border-cyan-400/50 text-cyan-200' : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'"
        >
          <span>{{ cat.name }}</span>
          <span class="text-[10px] opacity-70 font-mono">{{ cat.count }}</span>
        </button>
      </div>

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
      class="relative bg-[radial-gradient(circle_at_center,_rgba(99,102,241,0.08)_0%,_rgba(3,7,18,0.98)_72%)] select-none touch-none"
      :class="fullscreen ? 'flex-1 min-h-0' : ''"
    >
      <svg
        ref="svgRef"
        :viewBox="`${-viewBoxWidth / 2} ${-viewBoxHeight / 2} ${viewBoxWidth} ${viewBoxHeight}`"
        class="w-full cursor-grab active:cursor-grabbing block"
        :class="fullscreen ? 'h-full' : 'h-[390px] sm:h-[540px]'"
        @pointerdown="onBgPointerDown"
        @wheel="onWheel"
      >
        <defs>
          <radialGradient id="vaultFocusAura" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.34" />
            <stop offset="60%" stop-color="#6366f1" stop-opacity="0.12" />
            <stop offset="100%" stop-color="#090d16" stop-opacity="0" />
          </radialGradient>
          <linearGradient id="vaultCenterGrad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stop-color="#38bdf8" />
            <stop offset="100%" stop-color="#818cf8" />
          </linearGradient>
        </defs>

        <g :transform="`translate(${panX}, ${panY}) scale(${zoom})`">
          <!-- Concentric Guide Rings -->
          <g v-for="ring in guideRings" :key="'ring-' + ring.label">
            <circle
              cx="0"
              cy="0"
              :r="ring.radius"
              fill="none"
              stroke="#1f2937"
              stroke-opacity="0.78"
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

          <!-- Subtle radial tethers from center to active/easing bubbles -->
          <g>
            <line
              v-for="n in simNodes"
              :key="'tether-' + n.id"
              x1="0"
              y1="0"
              :x2="n.x"
              :y2="n.y"
              :stroke="nodeColor(n)"
              :stroke-width="n.status === 'active' ? 1.5 : 1"
              :stroke-dasharray="n.status === 'easing' ? '4 5' : n.status === 'resolved' ? '2 6' : undefined"
              :stroke-opacity="isNodeFilteredOut(n) ? 0.04 : hoveredId === n.id || selectedId === n.id ? 0.65 : n.baseOpacity * 0.22"
              class="transition-opacity duration-200"
            />
          </g>

          <!-- Center Focal Aura: "Fokus / Jetzt" -->
          <g class="pointer-events-none">
            <circle cx="0" cy="0" r="68" fill="url(#vaultFocusAura)" />
            <circle cx="0" cy="0" r="34" fill="#0b1222" stroke="url(#vaultCenterGrad)" stroke-width="2" />
            <text x="0" y="-2" text-anchor="middle" class="fill-sky-200 font-black text-[10px] tracking-wide">
              FOKUS
            </text>
            <text x="0" y="10" text-anchor="middle" class="fill-slate-400 font-mono text-[8px] uppercase tracking-widest">
              Jetzt
            </text>
          </g>

          <!-- Theme Bubbles -->
          <g
            v-for="n in simNodes"
            :key="'bubble-' + n.id"
            :transform="`translate(${n.x}, ${n.y})`"
            class="cursor-pointer transition-opacity duration-200"
            :style="{ opacity: nodeGroupOpacity(n) }"
            @pointerenter="hoveredId = n.id"
            @pointerleave="hoveredId = null"
            @pointerdown="onNodePointerDown(n, $event)"
          >
            <!-- Glow halo ONLY on active high-weight bubbles (effective_weight >= 0.55) -->
            <circle
              v-if="isHighWeightActive(n)"
              cx="0"
              cy="0"
              :r="n.r + 10"
              :fill="nodeColor(n)"
              opacity="0.2"
            />
            <circle
              v-if="isHighWeightActive(n)"
              cx="0"
              cy="0"
              :r="n.r + 5"
              fill="none"
              :stroke="nodeColor(n)"
              stroke-width="1.5"
              opacity="0.55"
            />

            <!-- Selected / Hover Ring -->
            <circle
              v-if="selectedId === n.id || hoveredId === n.id"
              cx="0"
              cy="0"
              :r="n.r + 6"
              fill="none"
              stroke="#ffffff"
              :stroke-opacity="selectedId === n.id ? 0.85 : 0.4"
              stroke-width="2"
            />

            <!-- Main Bubble Circle with Status Visual Encoding -->
            <circle
              cx="0"
              cy="0"
              :r="n.r"
              :fill="nodeColor(n)"
              :fill-opacity="n.status === 'resolved' ? 0.14 : n.status === 'easing' ? 0.2 : 0.26"
              :stroke="n.status === 'resolved' ? '#64748b' : nodeColor(n)"
              :stroke-width="n.status === 'easing' ? 1.5 : n.status === 'resolved' ? 1.4 : 2.2"
              :stroke-dasharray="n.status === 'easing' ? '5 4' : undefined"
              :stroke-opacity="n.status === 'resolved' ? 0.55 : n.status === 'easing' ? 0.8 : 0.95"
            />

            <!-- Emoji -->
            <text
              x="0"
              :y="n.lines.length > 1 ? -n.r * 0.28 : -n.r * 0.16"
              text-anchor="middle"
              dominant-baseline="central"
              class="pointer-events-none select-none"
              :style="{ fontSize: `${Math.max(14, Math.min(22, Math.round(n.r * 0.44)))}px` }"
            >
              {{ n.emoji || '💭' }}
            </text>

            <!-- Wrapped Short Title -->
            <text
              v-for="(line, li) in n.lines"
              :key="li"
              x="0"
              :y="(n.lines.length > 1 ? 4 + li * 11 : 10)"
              text-anchor="middle"
              class="fill-slate-100 font-bold pointer-events-none select-none"
              :style="{ fontSize: `${Math.max(9, Math.min(11, Math.round(n.r * 0.24)))}px` }"
            >
              {{ line }}
            </text>

            <!-- Mention Count Pill -->
            <g v-if="(n.mention_count || 0) > 0" :transform="`translate(${n.r * 0.72}, ${-n.r * 0.72})`">
              <rect
                x="-11"
                y="-8"
                width="22"
                height="16"
                rx="8"
                fill="#090d16"
                :stroke="n.status === 'resolved' ? '#475569' : nodeColor(n)"
                stroke-width="1.3"
              />
              <text
                x="0"
                y="3"
                text-anchor="middle"
                class="fill-white font-mono text-[8px] font-bold pointer-events-none"
              >
                {{ n.mention_count }}×
              </text>
            </g>
          </g>
        </g>
      </svg>

      <!-- Empty State Overlay -->
      <div
        v-if="!themes.length"
        class="absolute inset-x-4 bottom-6 flex justify-center pointer-events-none"
      >
        <div class="bg-gray-950/90 border border-gray-800 rounded-2xl px-5 py-3 text-center max-w-md backdrop-blur-md">
          <p class="text-xs font-bold text-white">Noch keine Themen im Gedankenraum</p>
          <p class="text-[11px] text-gray-400 mt-0.5">
            Scanne deine vergangenen Einträge, schreibe oben einen privaten Gedanken oder lege manuell ein Thema an.
          </p>
        </div>
      </div>

      <!-- Hover Tooltip -->
      <div
        v-if="hoveredNode"
        class="absolute top-3 left-3 bg-gray-950/92 border border-gray-800 rounded-2xl px-3.5 py-2.5 backdrop-blur-md max-w-xs pointer-events-none shadow-xl space-y-1.5"
      >
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-1.5 min-w-0">
            <span class="text-sm shrink-0">{{ hoveredNode.emoji || '💭' }}</span>
            <span class="text-xs font-black text-white truncate">{{ hoveredNode.title }}</span>
          </div>
          <span
            class="px-2 py-0.5 rounded-full text-[10px] font-bold border shrink-0"
            :class="(statusLabels[hoveredNode.status] || statusLabels.active).badgeClass"
          >
            {{ (statusLabels[hoveredNode.status] || statusLabels.active).label }}
          </span>
        </div>
        <div class="flex items-center gap-2 text-[11px] text-gray-300">
          <span>Intensität: <b class="text-white font-mono">{{ hoveredNode.intensity ?? 5 }}/10</b></span>
          <span>•</span>
          <span>{{ formatDaysSince(hoveredNode.days_since) }}</span>
        </div>
        <div class="text-[10px] text-gray-400">
          {{ hoveredNode.category || 'Allgemein' }} • {{ hoveredNode.mention_count || 0 }} Erwähnung(en)
        </div>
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
          <span class="w-3 h-3 rounded-full bg-rose-400/40 ring-2 ring-rose-400/40 inline-block"></span> Aktiv &amp; stark
        </span>
        <span class="flex items-center gap-1.5">
          <span class="w-3 h-3 rounded-full border border-dashed border-amber-400 inline-block"></span> Wird leichter
        </span>
        <span class="flex items-center gap-1.5">
          <span class="w-3 h-3 rounded-full border border-slate-500/70 opacity-60 inline-block"></span> Gelöst
        </span>
      </div>
      <span>Ziehen &amp; Pinch-to-Zoom • Tippen zum Zerlegen</span>
    </div>
  </div>
</template>
