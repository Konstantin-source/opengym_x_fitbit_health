<script setup>
import { ref, computed, watch, nextTick, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { useTheme } from '../composables/useTheme'

const props = defineProps({
  open: { type: Boolean, default: false },
  sportUrl: { type: String, default: '/' },
})

const emit = defineEmits(['update:open'])

const router = useRouter()
const { theme, toggleDayNight } = useTheme()

const query = ref('')
const inputRef = ref(null)
const activeIndex = ref(0)
const remoteResults = ref([])
const loadingRemote = ref(false)
let debounceTimer = null

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent || '')

const staticItems = computed(() => [
  { type: 'nav', emoji: '🎙️', title: 'Heute / Einsprechen', subtitle: 'Tageseintrag per Sprache oder Text', keywords: 'heute capture tagebuch aufnahme sprechen', to: '/' },
  { type: 'nav', emoji: '📅', title: 'Kalender', subtitle: 'Alle Tage, Stimmung & Workouts', keywords: 'kalender verlauf tage monat', to: '/calendar' },
  { type: 'nav', emoji: '📝', title: 'Notizen & Gedanken', subtitle: 'Freies Notizbuch für Ideen & Scratchpad', keywords: 'notizen gedanken ideen notes scratchpad aufschreiben', to: '/notes' },
  { type: 'nav', emoji: '🗂️', title: 'Kanban-Board', subtitle: 'Aufgaben, Zeiten & Kategorien', keywords: 'kanban board todos aufgaben tasks', to: '/kanban' },
  { type: 'nav', emoji: '🎯', title: 'Ziele', subtitle: 'Wochenziele & 30-Tage-Fokus-Balance', keywords: 'ziele goals fokus fortschritt', to: '/goals' },
  { type: 'nav', emoji: '🌟', title: 'Vision Board', subtitle: 'Jahres-Vision als PDF/Bild & KI-Analyse', keywords: 'vision board jahresvision ziele', to: '/vision' },
  { type: 'nav', emoji: '📌', title: 'Pinnwand', subtitle: 'Erfolge, Polaroids & Vollbild-Board', keywords: 'pinnwand wins erfolge fotos', to: '/wins' },
  { type: 'nav', emoji: '👥', title: 'Menschen', subtitle: 'Kontakte, Netzwerk & Reconnect-Radar', keywords: 'menschen personen netzwerk freunde familie', to: '/people' },
  { type: 'nav', emoji: '📖', title: 'Rückblick & Insights', subtitle: 'Wochenkompass, Monatsrückblick & Muster', keywords: 'rückblick review wochenkompass insights budget', to: '/review' },
  { type: 'nav', emoji: '💬', title: 'Journal-Chat', subtitle: 'Frag dein Tagebuch, Training & Schlaf', keywords: 'chat ki fragen suche', to: '/chat' },
  { type: 'nav', emoji: '🔒', title: 'Gedankenraum', subtitle: 'PIN-geschützte Reflexion & Blasen-Karte', keywords: 'gedankenraum vault reflexion privat blasen', to: '/vault' },
  { type: 'external', emoji: '🏋️', title: 'Sport öffnen', subtitle: 'Zu Training, Workouts & Fitbit wechseln', keywords: 'sport pulsegym opengym training gym fitbit', href: props.sportUrl },
  {
    type: 'action',
    emoji: theme.value === 'latte' ? '☕' : '☀️',
    title: theme.value === 'latte' ? 'Zu Warm Espresso (Night) wechseln' : 'Zu Warm Latte (Day) wechseln',
    subtitle: 'Design-Modus umschalten',
    keywords: 'theme design dark light day night latte espresso farbe',
    action: () => toggleDayNight(),
  },
])

const filteredNav = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return staticItems.value.slice(0, 8)
  return staticItems.value.filter((item) =>
    `${item.title} ${item.subtitle} ${item.keywords || ''}`.toLowerCase().includes(q)
  )
})

const combinedItems = computed(() => {
  const nav = filteredNav.value
  const remote = query.value.trim().length >= 2 ? remoteResults.value : []
  return [...nav, ...remote]
})

watch(
  () => props.open,
  async (val) => {
    if (val) {
      query.value = ''
      remoteResults.value = []
      activeIndex.value = 0
      await nextTick()
      inputRef.value?.focus()
    }
  }
)

watch(query, (val) => {
  activeIndex.value = 0
  if (debounceTimer) clearTimeout(debounceTimer)
  const clean = val.trim()
  if (clean.length < 2) {
    remoteResults.value = []
    loadingRemote.value = false
    return
  }
  loadingRemote.value = true
  debounceTimer = setTimeout(async () => {
    try {
      const res = await fetch(`/api/search?q=${encodeURIComponent(clean)}&limit=4`)
      if (res.ok && query.value.trim() === clean) {
        const data = await res.json()
        remoteResults.value = data.results || []
      }
    } catch {
      remoteResults.value = []
    } finally {
      loadingRemote.value = false
    }
  }, 160)
})

function close() {
  emit('update:open', false)
}

function selectItem(item) {
  if (!item) return
  close()
  if (item.action) {
    item.action()
  } else if (item.href) {
    window.location.href = item.href
  } else if (item.to) {
    router.push(item.to)
  }
}

function onInputKeyDown(e) {
  const list = combinedItems.value
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    if (list.length) activeIndex.value = (activeIndex.value + 1) % list.length
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    if (list.length) activeIndex.value = (activeIndex.value - 1 + list.length) % list.length
  } else if (e.key === 'Enter') {
    e.preventDefault()
    if (list[activeIndex.value]) selectItem(list[activeIndex.value])
  } else if (e.key === 'Escape') {
    e.preventDefault()
    close()
  }
}

function onGlobalKeyDown(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    emit('update:open', !props.open)
  }
}

onMounted(() => {
  window.addEventListener('keydown', onGlobalKeyDown)
})

onUnmounted(() => {
  if (debounceTimer) clearTimeout(debounceTimer)
  window.removeEventListener('keydown', onGlobalKeyDown)
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 z-[80] bg-black/70 backdrop-blur-sm flex items-start justify-center pt-[10vh] px-3 sm:px-4 sheet-fade"
      @click.self="close"
    >
      <div
        class="w-full max-w-lg rounded-3xl border border-slate-800 shadow-2xl overflow-hidden sheet-up"
        :style="{ backgroundColor: 'var(--pj-surface-elevated)' }"
      >
        <!-- Search Input Row -->
        <div class="flex items-center gap-2.5 px-4 py-3 border-b border-slate-800">
          <span class="text-base opacity-70 shrink-0">🔍</span>
          <input
            ref="inputRef"
            v-model="query"
            @keydown="onInputKeyDown"
            placeholder="Suche Bereiche, Tage, Aufgaben, Menschen, Ziele…"
            class="flex-1 bg-transparent text-sm text-white placeholder-slate-400 focus:outline-none"
          />
          <span v-if="loadingRemote" class="text-[11px] text-amber-300 animate-pulse shrink-0">…</span>
          <kbd class="hidden sm:inline-flex items-center px-1.5 py-0.5 rounded-md bg-slate-900 border border-slate-800 text-[10px] font-mono text-slate-400 shrink-0">
            ESC
          </kbd>
        </div>

        <!-- Results List -->
        <div class="max-h-[60dvh] overflow-y-auto p-2 space-y-1">
          <div v-if="!combinedItems.length" class="py-8 text-center text-xs text-slate-400">
            Keine Treffer für „{{ query }}“.
          </div>

          <button
            v-for="(item, idx) in combinedItems"
            :key="(item.type || 'x') + '-' + item.title + '-' + idx"
            type="button"
            @mouseenter="activeIndex = idx"
            @click="selectItem(item)"
            class="w-full flex items-center gap-3 px-3 py-2.5 rounded-2xl text-left transition"
            :class="activeIndex === idx ? 'bg-amber-400/20 text-slate-100' : 'hover:bg-slate-900/80 text-slate-200'"
          >
            <span class="text-lg leading-none shrink-0">{{ item.emoji }}</span>
            <div class="min-w-0 flex-1">
              <div class="text-xs font-bold truncate">{{ item.title }}</div>
              <div class="text-[11px] text-slate-400 truncate">{{ item.subtitle }}</div>
            </div>
            <span class="text-[10px] font-mono text-slate-500 uppercase shrink-0">
              {{ item.type === 'nav' ? 'Bereich' : item.type === 'entry' ? 'Tag' : item.type === 'note' ? 'Notiz' : item.type === 'kanban' ? 'Todo' : item.type === 'person' ? 'Person' : item.type === 'goal' ? 'Ziel' : item.type === 'win' ? 'Win' : '' }}
            </span>
          </button>
        </div>

        <!-- Subtle Footer Hints -->
        <div class="hidden sm:flex items-center justify-between px-4 py-2 border-t border-slate-800/80 text-[10px] text-slate-400 font-mono">
          <span>↑↓ Auswählen · ↵ Öffnen</span>
          <span>Shortcut: {{ isMac ? '⌘K' : 'Strg+K' }}</span>
        </div>
      </div>
    </div>
  </Teleport>
</template>
