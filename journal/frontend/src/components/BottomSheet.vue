<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'

const props = defineProps({
  open: { type: Boolean, required: true },
  title: { type: String, default: '' },
  subtitle: { type: String, default: '' },
  desktopDrawer: { type: Boolean, default: true },
  expanded: { type: Boolean, default: false },
})

const emit = defineEmits(['close', 'update:expanded'])

const localExpanded = ref(props.expanded)
const isDragging = ref(false)
const dragOffsetY = ref(0)
const hasEntered = ref(false)
const isMobile = ref(typeof window !== 'undefined' ? window.innerWidth < 768 : true)

let startY = 0
let activePointerId = null
let justDragged = false
let prevBodyOverflow = ''
let mediaQuery = null

function updateIsMobile() {
  isMobile.value = mediaQuery ? mediaQuery.matches : window.innerWidth < 768
}

watch(
  () => props.expanded,
  (val) => {
    localExpanded.value = Boolean(val)
  }
)

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      localExpanded.value = Boolean(props.expanded)
      isDragging.value = false
      dragOffsetY.value = 0
      hasEntered.value = false
      if (typeof document !== 'undefined') {
        prevBodyOverflow = document.body.style.overflow
        document.body.style.overflow = 'hidden'
      }
    } else {
      isDragging.value = false
      dragOffsetY.value = 0
      hasEntered.value = false
      if (typeof document !== 'undefined') {
        document.body.style.overflow = prevBodyOverflow
      }
    }
  },
  { immediate: true }
)

function setExpanded(val) {
  localExpanded.value = val
  emit('update:expanded', val)
}

function toggleExpanded() {
  setExpanded(!localExpanded.value)
}

function onHandleClick() {
  if (justDragged) return
  toggleExpanded()
}

function onPointerDown(e) {
  if (!isMobile.value) return
  if (e.pointerType === 'mouse' && e.button !== 0) return
  // Allow close / expand buttons inside header to handle normal clicks without dragging
  if (e.target.closest('button:not([data-sheet-handle]), a, input, select, textarea')) {
    return
  }

  hasEntered.value = true
  isDragging.value = true
  startY = e.clientY
  dragOffsetY.value = 0
  activePointerId = e.pointerId
  try {
    e.currentTarget.setPointerCapture(e.pointerId)
  } catch {}
}

function onPointerMove(e) {
  if (!isDragging.value || e.pointerId !== activePointerId) return
  dragOffsetY.value = e.clientY - startY
}

function finishDrag(e, cancelled = false) {
  if (!isDragging.value) return
  if (e.pointerId !== activePointerId) return

  const dy = dragOffsetY.value
  isDragging.value = false
  dragOffsetY.value = 0
  activePointerId = null
  try {
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId)
    }
  } catch {}

  if (cancelled) return

  if (Math.abs(dy) > 6) {
    justDragged = true
    setTimeout(() => {
      justDragged = false
    }, 60)
  }

  if (dy < -45) {
    setExpanded(true)
    return
  }

  if (localExpanded.value) {
    if (dy > 180) {
      emit('close')
    } else if (dy > 70) {
      setExpanded(false)
    }
  } else {
    if (dy > 75) {
      emit('close')
    }
  }
}

function onPointerUp(e) {
  finishDrag(e, false)
}

function onPointerCancel(e) {
  finishDrag(e, true)
}

const sheetStyle = computed(() => {
  if (!isMobile.value) return {}

  const baseHeight = localExpanded.value ? '94dvh' : '72dvh'
  const dy = dragOffsetY.value

  let height = baseHeight
  let transform = 'translateY(0)'

  if (isDragging.value) {
    if (dy > 0) {
      transform = `translateY(${Math.round(dy)}px)`
    } else if (dy < 0) {
      if (!localExpanded.value) {
        height = `min(96dvh, calc(72dvh + ${Math.round(-dy)}px))`
      } else {
        height = `min(97dvh, calc(94dvh + ${Math.round(-dy * 0.2)}px))`
      }
    }
  }

  return {
    height,
    maxHeight: '96dvh',
    transform,
    transition: isDragging.value
      ? 'none'
      : 'height 240ms cubic-bezier(0.16, 1, 0.3, 1), transform 240ms cubic-bezier(0.16, 1, 0.3, 1)',
  }
})

function onKeyDown(e) {
  if (props.open && e.key === 'Escape') {
    emit('close')
  }
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    mediaQuery = window.matchMedia('(max-width: 767px)')
    updateIsMobile()
    mediaQuery.addEventListener?.('change', updateIsMobile)
    window.addEventListener('keydown', onKeyDown)
  }
})

onUnmounted(() => {
  if (typeof window !== 'undefined') {
    mediaQuery?.removeEventListener?.('change', updateIsMobile)
    window.removeEventListener('keydown', onKeyDown)
  }
  if (typeof document !== 'undefined' && props.open) {
    document.body.style.overflow = prevBodyOverflow
  }
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 bg-black/75 backdrop-blur-sm z-[70] flex items-end sheet-fade"
      :class="desktopDrawer ? 'md:items-stretch md:justify-end' : 'md:items-center md:justify-center md:p-4'"
      @click.self="emit('close')"
    >
      <div
        role="dialog"
        aria-modal="true"
        :aria-label="title || 'Details'"
        class="bg-gray-900 border-t border-white/10 w-full rounded-t-3xl flex flex-col overflow-hidden shadow-2xl"
        :class="[
          !hasEntered ? 'sheet-up' : '',
          desktopDrawer
            ? 'md:border-t-0 md:border-l md:max-w-lg md:rounded-none md:h-full md:max-h-full'
            : 'md:border md:max-w-lg md:rounded-3xl md:max-h-[88dvh]',
        ]"
        :style="sheetStyle"
        @animationend="hasEntered = true"
      >
        <!-- Top Drag Zone (handle pill + header, touch-none only here) -->
        <div
          class="shrink-0 touch-none select-none border-b border-gray-800 px-4 sm:px-6 pt-3 pb-3"
          @pointerdown="onPointerDown"
          @pointermove="onPointerMove"
          @pointerup="onPointerUp"
          @pointercancel="onPointerCancel"
        >
          <button
            type="button"
            data-sheet-handle
            class="md:hidden w-full flex justify-center py-1 -mt-1 mb-1.5 cursor-grab active:cursor-grabbing focus:outline-none"
            :aria-label="localExpanded ? 'Sheet verkleinern' : 'Sheet vergrößern'"
            @click="onHandleClick"
          >
            <span class="sheet-handle !mb-0"></span>
          </button>

          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
              <span v-if="subtitle" class="text-xs font-mono text-gray-400 block truncate">{{ subtitle }}</span>
              <h2 v-if="title" class="text-lg sm:text-xl font-extrabold text-white truncate">{{ title }}</h2>
            </div>
            <div class="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                class="md:hidden w-10 h-10 rounded-xl bg-gray-800/90 hover:bg-gray-800 text-gray-300 font-bold flex items-center justify-center active:scale-95 transition"
                :aria-label="localExpanded ? 'Verkleinern' : 'Vollbild'"
                :title="localExpanded ? 'Verkleinern' : 'Vollbild'"
                @click="toggleExpanded"
              >{{ localExpanded ? '⤡' : '⤢' }}</button>
              <button
                type="button"
                @click="emit('close')"
                class="w-10 h-10 rounded-xl bg-gray-800 hover:bg-gray-700 text-gray-300 font-bold flex items-center justify-center active:scale-95 transition"
                aria-label="Schließen"
              >✕</button>
            </div>
          </div>
        </div>

        <!-- Scrollable Content Slot -->
        <div class="flex-1 min-h-0 overflow-y-auto overscroll-contain px-4 sm:px-6 pt-4 pb-sheet-safe">
          <slot />
        </div>
      </div>
    </div>
  </Teleport>
</template>
