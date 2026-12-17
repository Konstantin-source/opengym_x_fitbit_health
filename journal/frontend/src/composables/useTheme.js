import { ref } from 'vue'

const STORAGE_KEY = 'pulsejournal_theme'
const VALID_THEMES = ['latte', 'espresso', 'night']

function detectInitialTheme() {
  if (typeof window === 'undefined') return 'espresso'
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY)
    if (saved && VALID_THEMES.includes(saved)) return saved
  } catch {}
  if (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) {
    return 'latte'
  }
  return 'espresso'
}

const currentTheme = ref(detectInitialTheme())

function applyThemeToDom(theme) {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  root.setAttribute('data-theme', theme)
  if (theme === 'latte') {
    root.classList.remove('dark')
  } else {
    root.classList.add('dark')
  }
}

// Apply immediately on module load to prevent flash
applyThemeToDom(currentTheme.value)

export const THEME_OPTIONS = [
  { id: 'latte', emoji: '☀️', label: 'Warm Latte', short: 'Latte', desc: 'Helles Pastellbraun (Day Mode)' },
  { id: 'espresso', emoji: '☕', label: 'Warm Espresso', short: 'Espresso', desc: 'Gemütliches Kakaobraun (Night)' },
  { id: 'night', emoji: '🌙', label: 'Pulse Night', short: 'Night', desc: 'Klassisches dunkles Slate' },
]

export function useTheme() {
  function setTheme(nextTheme) {
    if (!VALID_THEMES.includes(nextTheme)) return
    currentTheme.value = nextTheme
    applyThemeToDom(nextTheme)
    try {
      window.localStorage.setItem(STORAGE_KEY, nextTheme)
    } catch {}
  }

  function toggleDayNight() {
    // Smooth primary toggle between Warm Latte (Day) and Warm Espresso (Night)
    if (currentTheme.value === 'latte') {
      setTheme('espresso')
    } else {
      setTheme('latte')
    }
  }

  function cycleTheme() {
    const idx = VALID_THEMES.indexOf(currentTheme.value)
    const next = VALID_THEMES[(idx + 1) % VALID_THEMES.length]
    setTheme(next)
  }

  return {
    theme: currentTheme,
    themes: THEME_OPTIONS,
    setTheme,
    toggleDayNight,
    cycleTheme,
  }
}
