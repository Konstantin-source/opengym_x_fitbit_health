<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import ProblemBubbleMap from '../components/ProblemBubbleMap.vue'
import BottomSheet from '../components/BottomSheet.vue'

const VAULT_TOKEN_KEY = 'vaultToken'
const IDLE_TIMEOUT_MS = 5 * 60 * 1000 // 5 minutes

// Vault session & status
const loadingStatus = ref(true)
const status = ref({ configured: false, has_webauthn: false, webauthn_count: 0, unlocked: false })
const vaultToken = ref(sessionStorage.getItem(VAULT_TOKEN_KEY) || '')
const isUnlocked = ref(false)
const authError = ref('')
const authBusy = ref(false)

// Setup / Lock PIN state
const pinDigits = ref('')
const setupStep = ref('enter') // 'enter' | 'confirm'
const setupFirstPin = ref('')
const showBiometricOffer = ref(false)

// Idle auto-lock timer
let idleTimer = null
let lastActivityAt = Date.now()
let lastActivityUpdate = 0

// Toast notification
const toastMessage = ref('')
let toastTimer = null

// Data
const themes = ref([])
const settings = ref({
  sensitive_terms: [],
  webauthn_credentials: [],
  analyzed_count: 0,
  total_entries: 0,
  unanalyzed_count: 0,
})

// Toolbar & View state
const viewMode = ref('bubbles') // 'bubbles' | 'list'
const statusFilter = ref('active_easing') // 'active_easing' | 'all'

// Quick Private Input & Speech Recognition
const privateInputOpen = ref(false)
const privateText = ref('')
const analyzingNote = ref(false)
const isDictating = ref(false)
const interimTranscript = ref('')
let speechRecognition = null

const SpeechRecognitionCtor =
  typeof window !== 'undefined' ? window.SpeechRecognition || window.webkitSpeechRecognition : null
const isSpeechSupported = Boolean(SpeechRecognitionCtor)
const isWebAuthnSupported =
  typeof window !== 'undefined' && typeof window.PublicKeyCredential !== 'undefined'

// Backfill state
const backfillRunning = ref(false)
const backfillProgress = ref({ scanned: 0, total: 0, extracted: 0 })

// Theme Detail BottomSheet
const selectedTheme = ref(null)
const detailLoading = ref(false)
const detailTab = ref('decompose') // 'decompose' | 'directions' | 'history'
const detailMentions = ref([])
const editStatus = ref('active')
const editIntensity = ref(5)
const editNotes = ref('')
const editSubFactors = ref([])
const newSubFactorTitle = ref('')
const decomposingTheme = ref(false)
const savingTheme = ref(false)

// Create Theme BottomSheet
const showCreateSheet = ref(false)
const creatingTheme = ref(false)
const createForm = ref({
  title: '',
  category: 'Gedanken & Sorgen',
  emoji: '💭',
  intensity: 6,
  summary: '',
})

// Settings BottomSheet
const showSettings = ref(false)
const newSensitiveTerm = ref('')
const savingSettings = ref(false)
const newDeviceLabel = ref('')
const registeringWebAuthn = ref(false)
const pinChangeNew = ref('')
const pinChangeConfirm = ref('')
const pinChangeMsg = ref('')
const pinChangeError = ref('')
const changingPin = ref(false)

const categoryOptions = [
  'Gedanken & Sorgen',
  'Arbeit & Druck',
  'Beziehungen',
  'Gesundheit & Körper',
  'Zukunft & Finanzen',
  'Selbstbild',
  'Allgemein',
]

const emojiOptions = ['💭', '🌧️', '⚡', '🧭', '🧱', '🫶', '⏳', '🔥', '🌫️', '🪞']

const statusMeta = {
  active: {
    label: 'Aktiv',
    pill: '🔴 Aktiv',
    badgeClass: 'bg-rose-500/15 text-rose-300 border-rose-500/35',
  },
  easing: {
    label: 'Wird leichter',
    pill: '🌤️ Wird leichter',
    badgeClass: 'bg-amber-500/15 text-amber-300 border-amber-500/35',
  },
  resolved: {
    label: 'Gelöst',
    pill: '✅ Gelöst',
    badgeClass: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35',
  },
}

function showToast(msg, duration = 4200) {
  toastMessage.value = msg
  if (toastTimer) clearTimeout(toastTimer)
  toastTimer = setTimeout(() => {
    toastMessage.value = ''
  }, duration)
}

function todayIso() {
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function setToken(token) {
  vaultToken.value = token || ''
  if (token) {
    sessionStorage.setItem(VAULT_TOKEN_KEY, token)
  } else {
    sessionStorage.removeItem(VAULT_TOKEN_KEY)
  }
}

function clearSession(reason = '') {
  stopDictation()
  stopIdleTimer()
  setToken('')
  isUnlocked.value = false
  status.value.unlocked = false
  themes.value = []
  selectedTheme.value = null
  showSettings.value = false
  showCreateSheet.value = false
  showBiometricOffer.value = false
  pinDigits.value = ''
  setupStep.value = 'enter'
  setupFirstPin.value = ''
  if (reason) authError.value = reason
}

async function vaultFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) }
  if (vaultToken.value) {
    headers['X-Vault-Token'] = vaultToken.value
  }
  if (options.body && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json'
  }
  const res = await fetch(url, { ...options, headers })
  if (res.status === 401 || res.status === 403) {
    clearSession('Sitzung abgelaufen – bitte erneut entsperren.')
    throw new Error('Unauthorized')
  }
  return res
}

// --- Auto-lock inactivity timer ---
function stopIdleTimer() {
  if (idleTimer) {
    clearTimeout(idleTimer)
    idleTimer = null
  }
}

function scheduleIdleTimer() {
  stopIdleTimer()
  if (!isUnlocked.value) return
  idleTimer = setTimeout(() => {
    lockVault('Automatisch nach 5 Minuten Inaktivität gesperrt.')
  }, IDLE_TIMEOUT_MS)
}

function markActivity(force = false) {
  if (!isUnlocked.value) return
  const now = Date.now()
  if (!force && now - lastActivityUpdate < 2000) return
  lastActivityAt = now
  lastActivityUpdate = now
  scheduleIdleTimer()
}

function onVisibilityChange() {
  if (document.visibilityState === 'visible' && isUnlocked.value) {
    if (Date.now() - lastActivityAt >= IDLE_TIMEOUT_MS) {
      lockVault('Automatisch nach Inaktivität gesperrt.')
    }
  }
}

// --- Base64URL helpers for WebAuthn ---
function base64urlToBytes(b64u) {
  const padded = b64u.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((b64u.length + 3) % 4)
  const binary = atob(padded)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  return bytes
}

function bytesToBase64url(buffer) {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer)
  let binary = ''
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i])
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

// --- Status & Loaders ---
async function loadStatus() {
  loadingStatus.value = true
  try {
    const headers = vaultToken.value ? { 'X-Vault-Token': vaultToken.value } : {}
    const res = await fetch('/api/vault/status', { headers })
    if (res.ok) {
      const data = await res.json()
      status.value = data
      if (data.unlocked && vaultToken.value) {
        isUnlocked.value = true
        lastActivityAt = Date.now()
        scheduleIdleTimer()
        await Promise.all([loadThemes(), loadSettings()])
      } else {
        isUnlocked.value = false
        if (!data.unlocked && vaultToken.value) {
          setToken('')
        }
      }
    }
  } catch {
    authError.value = 'Gedankenraum-Status konnte nicht geladen werden.'
  } finally {
    loadingStatus.value = false
  }
}

async function loadThemes() {
  try {
    const res = await vaultFetch('/api/vault/themes')
    if (res.ok) {
      const data = await res.json()
      themes.value = data.themes || []
      if (selectedTheme.value) {
        const updated = themes.value.find((t) => t.id === selectedTheme.value.id)
        if (updated) selectedTheme.value = updated
      }
    }
  } catch {}
}

async function loadSettings() {
  try {
    const res = await vaultFetch('/api/vault/settings')
    if (res.ok) {
      settings.value = await res.json()
    }
  } catch {}
}

// --- Lock / Unlock / Setup ---
async function lockVault(reason = '') {
  const token = vaultToken.value
  clearSession(reason)
  if (token) {
    try {
      await fetch('/api/vault/lock', {
        method: 'POST',
        headers: { 'X-Vault-Token': token },
      })
    } catch {}
  }
}

function appendPinDigit(digit) {
  if (authBusy.value) return
  authError.value = ''
  if (pinDigits.value.length >= 4) return
  pinDigits.value += String(digit)

  if (pinDigits.value.length === 4) {
    if (!status.value.configured) {
      handleSetupPinComplete()
    } else {
      submitUnlockPin()
    }
  }
}

function backspacePin() {
  if (authBusy.value) return
  authError.value = ''
  pinDigits.value = pinDigits.value.slice(0, -1)
}

function handleSetupPinComplete() {
  if (setupStep.value === 'enter') {
    setupFirstPin.value = pinDigits.value
    setTimeout(() => {
      pinDigits.value = ''
      setupStep.value = 'confirm'
    }, 120)
    return
  }

  if (pinDigits.value !== setupFirstPin.value) {
    authError.value = 'PINs stimmen nicht überein. Bitte erneut versuchen.'
    pinDigits.value = ''
    setupStep.value = 'enter'
    setupFirstPin.value = ''
    return
  }

  submitSetupPin(pinDigits.value)
}

async function submitSetupPin(pin) {
  authBusy.value = true
  authError.value = ''
  try {
    const res = await fetch('/api/vault/setup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pin }),
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) {
      authError.value = data.detail || 'PIN konnte nicht eingerichtet werden.'
      pinDigits.value = ''
      setupStep.value = 'enter'
      setupFirstPin.value = ''
      return
    }
    setToken(data.vault_token || data.token)
    status.value.configured = true
    status.value.unlocked = true
    isUnlocked.value = true
    pinDigits.value = ''
    setupStep.value = 'enter'
    setupFirstPin.value = ''
    lastActivityAt = Date.now()
    scheduleIdleTimer()
    if (isWebAuthnSupported) {
      showBiometricOffer.value = true
    }
    await Promise.all([loadThemes(), loadSettings()])
  } catch {
    authError.value = 'Verbindungsfehler beim Einrichten der PIN.'
    pinDigits.value = ''
  } finally {
    authBusy.value = false
  }
}

async function submitUnlockPin() {
  const pin = pinDigits.value
  authBusy.value = true
  authError.value = ''
  try {
    const res = await fetch('/api/vault/unlock', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pin }),
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) {
      authError.value = data.detail || 'Falsche PIN.'
      pinDigits.value = ''
      return
    }
    setToken(data.vault_token || data.token)
    status.value.unlocked = true
    isUnlocked.value = true
    pinDigits.value = ''
    lastActivityAt = Date.now()
    scheduleIdleTimer()
    await Promise.all([loadThemes(), loadSettings()])
  } catch {
    authError.value = 'Verbindungsfehler beim Entsperren.'
    pinDigits.value = ''
  } finally {
    authBusy.value = false
  }
}

async function unlockWithBiometrics() {
  if (!isWebAuthnSupported || authBusy.value) return
  authBusy.value = true
  authError.value = ''
  try {
    const chalRes = await fetch('/api/vault/webauthn/challenge', { method: 'POST' })
    if (!chalRes.ok) {
      authError.value = 'Biometrie-Challenge fehlgeschlagen.'
      return
    }
    const chalData = await chalRes.json()
    const challenge = chalData.challenge
    const credIds = chalData.credential_ids || (chalData.allow_credentials || []).map((c) => c.id)
    const allowCredentials = credIds.map((id) => ({
      type: 'public-key',
      id: base64urlToBytes(id),
    }))

    const assertion = await navigator.credentials.get({
      publicKey: {
        challenge: base64urlToBytes(challenge),
        allowCredentials,
        userVerification: 'preferred',
        timeout: 60000,
      },
    })

    if (!assertion) {
      authError.value = 'Biometrische Authentifizierung abgebrochen.'
      return
    }

    const verifyRes = await fetch('/api/vault/webauthn/verify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        id: bytesToBase64url(assertion.rawId),
        credential_id: bytesToBase64url(assertion.rawId),
        challenge,
        client_data_json: bytesToBase64url(assertion.response.clientDataJSON),
        authenticator_data: bytesToBase64url(assertion.response.authenticatorData),
      }),
    })
    const data = await verifyRes.json().catch(() => ({}))
    if (!verifyRes.ok) {
      authError.value = data.detail || 'Biometrie konnte nicht verifiziert werden.'
      return
    }

    setToken(data.vault_token || data.token)
    status.value.unlocked = true
    isUnlocked.value = true
    pinDigits.value = ''
    lastActivityAt = Date.now()
    scheduleIdleTimer()
    await Promise.all([loadThemes(), loadSettings()])
  } catch (err) {
    if (err?.name !== 'AbortError' && err?.name !== 'NotAllowedError') {
      authError.value = 'Biometrie-Entsperrung fehlgeschlagen – nutze deine PIN.'
    }
  } finally {
    authBusy.value = false
  }
}

async function registerBiometricDevice(customLabel = '') {
  if (!isWebAuthnSupported || registeringWebAuthn.value) return
  registeringWebAuthn.value = true
  try {
    const chalRes = await vaultFetch('/api/vault/webauthn/challenge', { method: 'POST' })
    if (!chalRes.ok) throw new Error('Challenge failed')
    const chalData = await chalRes.json()
    const challenge = chalData.challenge
    const credIds = chalData.credential_ids || (chalData.allow_credentials || []).map((c) => c.id)

    const userId = new Uint8Array(16)
    crypto.getRandomValues(userId)

    const excludeCredentials = credIds.map((id) => ({
      type: 'public-key',
      id: base64urlToBytes(id),
    }))

    const cred = await navigator.credentials.create({
      publicKey: {
        challenge: base64urlToBytes(challenge),
        rp: {
          name: 'PulseJournal Gedankenraum',
          id: window.location.hostname,
        },
        user: {
          id: userId,
          name: 'gedankenraum',
          displayName: 'Gedankenraum',
        },
        pubKeyCredParams: [
          { type: 'public-key', alg: -7 },
          { type: 'public-key', alg: -257 },
        ],
        authenticatorSelection: {
          authenticatorAttachment: 'platform',
          userVerification: 'required',
          residentKey: 'preferred',
        },
        excludeCredentials,
        timeout: 60000,
      },
    })

    if (!cred) return

    const label =
      (customLabel || newDeviceLabel.value).trim() ||
      (/iPhone|iPad|Mac/i.test(navigator.userAgent) ? 'Apple Gerät (FaceID / TouchID)' : 'Dieses Gerät')

    const regRes = await vaultFetch('/api/vault/webauthn/register', {
      method: 'POST',
      body: JSON.stringify({
        id: bytesToBase64url(cred.rawId),
        label,
        challenge,
        client_data_json: bytesToBase64url(cred.response.clientDataJSON),
      }),
    })
    if (regRes.ok) {
      const regData = await regRes.json()
      settings.value.webauthn_credentials = regData.credentials || []
      status.value.has_webauthn = settings.value.webauthn_credentials.length > 0
      status.value.webauthn_count = settings.value.webauthn_credentials.length
      newDeviceLabel.value = ''
      showBiometricOffer.value = false
      showToast('👆 Biometrie erfolgreich aktiviert!')
    }
  } catch (err) {
    if (err?.name !== 'AbortError' && err?.name !== 'NotAllowedError') {
      showToast('Biometrie konnte auf diesem Gerät nicht eingerichtet werden.')
    }
  } finally {
    registeringWebAuthn.value = false
  }
}

async function deleteWebAuthnCredential(credId) {
  try {
    const res = await vaultFetch(`/api/vault/webauthn/${encodeURIComponent(credId)}`, {
      method: 'DELETE',
    })
    if (res.ok) {
      await loadSettings()
      status.value.has_webauthn = (settings.value.webauthn_credentials || []).length > 0
      status.value.webauthn_count = (settings.value.webauthn_credentials || []).length
      showToast('Biometrie-Gerät entfernt.')
    }
  } catch {}
}

// Keyboard support for PIN lock/setup screen
function onWindowKeyDown(e) {
  if (loadingStatus.value || isUnlocked.value) return
  if (e.metaKey || e.ctrlKey || e.altKey) return
  if (/^[0-9]$/.test(e.key)) {
    e.preventDefault()
    appendPinDigit(e.key)
  } else if (e.key === 'Backspace') {
    e.preventDefault()
    backspacePin()
  } else if (e.key === 'Escape') {
    pinDigits.value = ''
  }
}

// --- Filtered & Sorted Themes ---
const filteredThemes = computed(() => {
  const list =
    statusFilter.value === 'all'
      ? themes.value
      : themes.value.filter((t) => t.status !== 'resolved')

  return [...list].sort((a, b) => {
    const wDiff = Number(b.effective_weight ?? 0) - Number(a.effective_weight ?? 0)
    if (Math.abs(wDiff) > 0.01) return wDiff
    return Number(b.intensity ?? 0) - Number(a.intensity ?? 0)
  })
})

const activeCount = computed(() => themes.value.filter((t) => t.status === 'active').length)
const easingCount = computed(() => themes.value.filter((t) => t.status === 'easing').length)

// --- Backfill ---
async function runBackfill() {
  if (backfillRunning.value) return
  backfillRunning.value = true
  const initialTotal = Math.max(1, settings.value.unanalyzed_count || 0)
  backfillProgress.value = { scanned: 0, total: initialTotal, extracted: 0 }

  try {
    let keepGoing = true
    while (keepGoing && isUnlocked.value) {
      const res = await vaultFetch('/api/vault/backfill', {
        method: 'POST',
        body: JSON.stringify({ limit: 10, force: false }),
      })
      if (!res.ok) break
      const data = await res.json()
      const scannedNow = Number(data.scanned_count || 0)
      const remaining = Number(data.remaining_count || 0)
      const extracted = Number(data.extracted_mentions || 0)

      backfillProgress.value.scanned += scannedNow
      backfillProgress.value.extracted += extracted
      backfillProgress.value.total = Math.max(
        backfillProgress.value.total,
        backfillProgress.value.scanned + remaining
      )

      if (remaining <= 0 || scannedNow === 0) {
        keepGoing = false
      }
      markActivity(true)
    }

    await Promise.all([loadThemes(), loadSettings()])
    showToast(
      `✨ Scan abgeschlossen: ${backfillProgress.value.scanned} Einträge geprüft, ${backfillProgress.value.extracted} Impulse gefunden.`
    )
  } catch {
    showToast('Scan unterbrochen.')
  } finally {
    backfillRunning.value = false
  }
}

const backfillPercent = computed(() => {
  if (!backfillProgress.value.total) return 0
  return Math.min(100, Math.round((backfillProgress.value.scanned / backfillProgress.value.total) * 100))
})

// --- Local Dictation & Quick Private Input ---
function stopDictation() {
  if (speechRecognition) {
    try {
      speechRecognition.stop()
    } catch {}
    speechRecognition = null
  }
  isDictating.value = false
  interimTranscript.value = ''
}

function toggleDictation() {
  if (!isSpeechSupported) return
  if (isDictating.value) {
    stopDictation()
    return
  }

  try {
    const rec = new SpeechRecognitionCtor()
    rec.lang = 'de-DE'
    rec.interimResults = true
    rec.continuous = true

    rec.onresult = (event) => {
      markActivity()
      let interim = ''
      let finalChunk = ''
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const res = event.results[i]
        const transcript = res[0]?.transcript || ''
        if (res.isFinal) {
          finalChunk += transcript + ' '
        } else {
          interim += transcript
        }
      }
      interimTranscript.value = interim
      if (finalChunk.trim()) {
        const sep = privateText.value && !/\s$/.test(privateText.value) ? ' ' : ''
        privateText.value += sep + finalChunk.trim()
      }
    }

    rec.onerror = () => {
      stopDictation()
    }

    rec.onend = () => {
      isDictating.value = false
      interimTranscript.value = ''
      speechRecognition = null
    }

    speechRecognition = rec
    rec.start()
    isDictating.value = true
  } catch {
    stopDictation()
  }
}

async function analyzePrivateNote() {
  const text = privateText.value.trim()
  if (!text || analyzingNote.value) return
  stopDictation()
  analyzingNote.value = true
  try {
    const res = await vaultFetch('/api/vault/notes', {
      method: 'POST',
      body: JSON.stringify({ text, entry_date: todayIso() }),
    })
    if (res.ok) {
      const data = await res.json()
      themes.value = data.themes || []
      privateText.value = ''
      privateInputOpen.value = false
      const reps = data.pseudonymized_replacements ?? 0
      const count = data.extracted_count ?? 0
      showToast(`✨ Analysiert • ${reps} Begriffe lokal pseudonymisiert • ${count} Thema/Themen aktualisiert`)
      await loadSettings()
    } else {
      const err = await res.json().catch(() => ({}))
      showToast(err.detail || 'Analyse fehlgeschlagen.')
    }
  } catch {
    showToast('Analyse fehlgeschlagen.')
  } finally {
    analyzingNote.value = false
  }
}

// --- Manual Theme Creation ---
async function createManualTheme() {
  if (!createForm.value.title.trim() || creatingTheme.value) return
  creatingTheme.value = true
  try {
    const res = await vaultFetch('/api/vault/themes', {
      method: 'POST',
      body: JSON.stringify({
        title: createForm.value.title.trim(),
        category: createForm.value.category,
        emoji: createForm.value.emoji,
        intensity: Number(createForm.value.intensity),
        summary: createForm.value.summary.trim(),
      }),
    })
    if (res.ok) {
      const data = await res.json()
      showCreateSheet.value = false
      createForm.value = { title: '', category: 'Gedanken & Sorgen', emoji: '💭', intensity: 6, summary: '' }
      await loadThemes()
      if (data.theme) {
        openThemeDetail(data.theme)
      }
    }
  } finally {
    creatingTheme.value = false
  }
}

// --- Theme Detail BottomSheet ---
async function openThemeDetail(theme) {
  selectedTheme.value = theme
  detailTab.value = 'decompose'
  editStatus.value = theme.status || 'active'
  editIntensity.value = Number(theme.intensity ?? 5)
  editNotes.value = theme.user_notes || ''
  editSubFactors.value = (theme.sub_factors || []).map((sf) => ({ ...sf }))
  detailMentions.value = []
  detailLoading.value = true

  try {
    const res = await vaultFetch(`/api/vault/themes/${theme.id}`)
    if (res.ok) {
      const data = await res.json()
      if (data.theme) {
        selectedTheme.value = data.theme
        editStatus.value = data.theme.status || 'active'
        editIntensity.value = Number(data.theme.intensity ?? 5)
        editNotes.value = data.theme.user_notes || ''
        editSubFactors.value = (data.theme.sub_factors || []).map((sf) => ({ ...sf }))
      }
      detailMentions.value = data.mentions || []
    }
  } finally {
    detailLoading.value = false
  }
}

function closeThemeDetail() {
  selectedTheme.value = null
  detailMentions.value = []
  newSubFactorTitle.value = ''
}

async function persistSubFactors() {
  if (!selectedTheme.value) return
  try {
    const res = await vaultFetch(`/api/vault/themes/${selectedTheme.value.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ sub_factors: editSubFactors.value }),
    })
    if (res.ok) {
      const data = await res.json()
      if (data.theme) {
        selectedTheme.value = data.theme
        editSubFactors.value = (data.theme.sub_factors || []).map((sf) => ({ ...sf }))
      }
      await loadThemes()
    }
  } catch {}
}

async function toggleSubFactor(sf) {
  sf.resolved = !sf.resolved
  await persistSubFactors()
}

async function addCustomSubFactor() {
  const title = newSubFactorTitle.value.trim()
  if (!title || !selectedTheme.value) return
  editSubFactors.value.push({
    id: `sf_${Date.now().toString(36)}`,
    title,
    kind: 'eigener_punkt',
    detail: '',
    weight: 0.5,
    resolved: false,
  })
  newSubFactorTitle.value = ''
  await persistSubFactors()
}

async function removeSubFactor(idx) {
  editSubFactors.value.splice(idx, 1)
  await persistSubFactors()
}

async function decomposeWithAi() {
  if (!selectedTheme.value || decomposingTheme.value) return
  decomposingTheme.value = true
  try {
    const res = await vaultFetch(`/api/vault/themes/${selectedTheme.value.id}/decompose`, {
      method: 'POST',
    })
    if (res.ok) {
      const data = await res.json()
      if (data.theme) {
        selectedTheme.value = data.theme
        editSubFactors.value = (data.theme.sub_factors || []).map((sf) => ({ ...sf }))
        showToast('✨ Thema pseudonymisiert zerlegt & neue Denkrichtungen ergänzt.')
      }
      await loadThemes()
    } else {
      const err = await res.json().catch(() => ({}))
      showToast(err.detail || 'KI-Zerlegung fehlgeschlagen.')
    }
  } finally {
    decomposingTheme.value = false
  }
}

async function saveThemeDetails() {
  if (!selectedTheme.value || savingTheme.value) return
  savingTheme.value = true
  try {
    const res = await vaultFetch(`/api/vault/themes/${selectedTheme.value.id}`, {
      method: 'PATCH',
      body: JSON.stringify({
        status: editStatus.value,
        intensity: Number(editIntensity.value),
        user_notes: editNotes.value,
        sub_factors: editSubFactors.value,
      }),
    })
    if (res.ok) {
      const data = await res.json()
      if (data.theme) {
        selectedTheme.value = data.theme
      }
      await loadThemes()
      showToast('Gespeichert.')
    }
  } finally {
    savingTheme.value = false
  }
}

async function deleteSelectedTheme() {
  if (!selectedTheme.value) return
  if (!confirm(`Thema "${selectedTheme.value.title}" wirklich aus dem Gedankenraum löschen?`)) return
  const res = await vaultFetch(`/api/vault/themes/${selectedTheme.value.id}`, {
    method: 'DELETE',
  })
  if (res.ok) {
    closeThemeDetail()
    await loadThemes()
    showToast('Thema gelöscht.')
  }
}

// --- Settings: Sensitive Terms & Change PIN ---
async function saveSensitiveTerms(terms) {
  savingSettings.value = true
  try {
    const res = await vaultFetch('/api/vault/settings', {
      method: 'PUT',
      body: JSON.stringify({ sensitive_terms: terms }),
    })
    if (res.ok) {
      settings.value = await res.json()
    }
  } finally {
    savingSettings.value = false
  }
}

async function addSensitiveTerm() {
  const term = newSensitiveTerm.value.trim()
  if (!term) return
  const current = settings.value.sensitive_terms || []
  if (!current.includes(term)) {
    newSensitiveTerm.value = ''
    await saveSensitiveTerms([...current, term])
  } else {
    newSensitiveTerm.value = ''
  }
}

async function removeSensitiveTerm(term) {
  const next = (settings.value.sensitive_terms || []).filter((t) => t !== term)
  await saveSensitiveTerms(next)
}

async function changePin() {
  pinChangeError.value = ''
  pinChangeMsg.value = ''
  if (!/^\d{4,8}$/.test(pinChangeNew.value)) {
    pinChangeError.value = 'Bitte 4 bis 8 Ziffern eingeben.'
    return
  }
  if (pinChangeNew.value !== pinChangeConfirm.value) {
    pinChangeError.value = 'Die beiden PINs stimmen nicht überein.'
    return
  }
  changingPin.value = true
  try {
    const res = await vaultFetch('/api/vault/setup', {
      method: 'POST',
      body: JSON.stringify({ pin: pinChangeNew.value }),
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) {
      pinChangeError.value = data.detail || 'PIN konnte nicht geändert werden.'
      return
    }
    if (data.vault_token) setToken(data.vault_token)
    pinChangeNew.value = ''
    pinChangeConfirm.value = ''
    pinChangeMsg.value = 'PIN erfolgreich aktualisiert.'
  } finally {
    changingPin.value = false
  }
}

function formatDaysSince(days) {
  if (days === null || days === undefined) return 'Neu'
  if (days === 0) return 'Heute'
  if (days === 1) return 'Vor 1 Tag'
  return `Vor ${days} Tagen`
}

watch(isUnlocked, (unlocked) => {
  if (unlocked) {
    lastActivityAt = Date.now()
    scheduleIdleTimer()
  } else {
    stopIdleTimer()
  }
})

const activityEvents = ['pointerdown', 'keydown', 'touchstart', 'scroll', 'mousemove']
const onActivity = () => markActivity(false)

onMounted(() => {
  loadStatus()
  window.addEventListener('keydown', onWindowKeyDown)
  document.addEventListener('visibilitychange', onVisibilityChange)
  for (const ev of activityEvents) {
    window.addEventListener(ev, onActivity, { passive: true })
  }
})

onUnmounted(() => {
  stopDictation()
  stopIdleTimer()
  if (toastTimer) clearTimeout(toastTimer)
  window.removeEventListener('keydown', onWindowKeyDown)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  for (const ev of activityEvents) {
    window.removeEventListener(ev, onActivity)
  }
})
</script>

<template>
  <div class="space-y-5">
    <!-- Toast -->
    <div
      v-if="toastMessage"
      class="fixed bottom-24 md:bottom-6 left-1/2 -translate-x-1/2 z-50 px-4 py-2.5 rounded-2xl bg-slate-900/95 border border-emerald-400/40 text-xs font-semibold text-emerald-200 shadow-2xl backdrop-blur-xl max-w-[92vw] text-center sheet-up"
    >
      {{ toastMessage }}
    </div>

    <!-- Loading Status -->
    <div v-if="loadingStatus" class="glass-card rounded-3xl p-10 text-center space-y-3 max-w-md mx-auto mt-8">
      <div class="text-3xl animate-pulse">🔒</div>
      <p class="text-sm font-bold text-white">Gedankenraum wird initialisiert…</p>
    </div>

    <!-- LOCK / SETUP SCREEN -->
    <div v-else-if="!isUnlocked" class="max-w-sm mx-auto mt-4 sm:mt-8">
      <div class="glass-card rounded-3xl p-6 sm:p-7 space-y-6 text-center">
        <div class="space-y-2">
          <div class="w-14 h-14 mx-auto rounded-2xl bg-gradient-to-br from-indigo-500/25 to-cyan-500/20 border border-indigo-400/35 flex items-center justify-center text-2xl shadow-lg">
            🔒
          </div>
          <h1 class="text-xl font-black text-white tracking-tight">
            <template v-if="!status.configured">
              {{ setupStep === 'enter' ? 'Gedankenraum einrichten' : 'PIN bestätigen' }}
            </template>
            <template v-else>Gedankenraum geschützt</template>
          </h1>
          <p class="text-xs text-slate-400 leading-relaxed">
            <template v-if="!status.configured">
              {{
                setupStep === 'enter'
                  ? 'Lege eine 4-stellige PIN fest. Alle Analysen werden vorab lokal pseudonymisiert.'
                  : 'Bitte gib deine 4-stellige PIN zur Bestätigung erneut ein.'
              }}
            </template>
            <template v-else>
              Problemfelder, Ängste &amp; Reflexion • Sperrt automatisch nach 5 Min. Inaktivität.
            </template>
          </p>
        </div>

        <!-- Biometrics Unlock Button -->
        <button
          v-if="status.configured && status.has_webauthn && isWebAuthnSupported"
          type="button"
          :disabled="authBusy"
          @click="unlockWithBiometrics"
          class="w-full py-3.5 px-4 rounded-2xl bg-gradient-to-r from-emerald-500/25 to-cyan-500/25 hover:from-emerald-500/35 hover:to-cyan-500/35 border border-emerald-400/45 text-emerald-100 text-sm font-extrabold transition flex items-center justify-center gap-2 shadow-lg active:scale-[0.98] disabled:opacity-50"
        >
          <span>👆</span>
          <span>Mit Fingerabdruck / FaceID entsperren</span>
        </button>

        <!-- 4-Dot Visual PIN Indicator -->
        <div class="flex items-center justify-center gap-4 py-1" aria-label="PIN Eingabe">
          <div
            v-for="idx in 4"
            :key="idx"
            class="w-4 h-4 rounded-full border-2 transition-all duration-150"
            :class="
              pinDigits.length >= idx
                ? 'bg-cyan-400 border-cyan-300 scale-110 shadow-[0_0_12px_rgba(34,211,238,0.6)]'
                : 'bg-slate-900/80 border-slate-700'
            "
          ></div>
        </div>

        <p v-if="authError" class="text-xs font-semibold text-rose-400 bg-rose-500/10 border border-rose-500/25 rounded-xl px-3 py-2">
          {{ authError }}
        </p>

        <!-- Touch Numeric Keypad -->
        <div class="grid grid-cols-3 gap-2.5 max-w-[260px] mx-auto select-none">
          <button
            v-for="n in [1, 2, 3, 4, 5, 6, 7, 8, 9]"
            :key="n"
            type="button"
            :disabled="authBusy"
            @click="appendPinDigit(n)"
            class="h-14 rounded-2xl bg-slate-900/90 hover:bg-slate-800 active:scale-95 border border-slate-800 text-lg font-bold text-white transition disabled:opacity-50"
          >
            {{ n }}
          </button>
          <button
            type="button"
            :disabled="authBusy || (!pinDigits.length && setupStep === 'enter')"
            @click="pinDigits = ''; setupStep = 'enter'; setupFirstPin = ''"
            class="h-14 rounded-2xl bg-slate-950/70 hover:bg-slate-900 active:scale-95 border border-slate-800/80 text-[11px] font-semibold text-slate-400 transition disabled:opacity-30"
          >
            Leeren
          </button>
          <button
            type="button"
            :disabled="authBusy"
            @click="appendPinDigit(0)"
            class="h-14 rounded-2xl bg-slate-900/90 hover:bg-slate-800 active:scale-95 border border-slate-800 text-lg font-bold text-white transition disabled:opacity-50"
          >
            0
          </button>
          <button
            type="button"
            :disabled="authBusy || !pinDigits.length"
            @click="backspacePin"
            class="h-14 rounded-2xl bg-slate-950/70 hover:bg-slate-900 active:scale-95 border border-slate-800/80 text-base font-bold text-slate-300 transition disabled:opacity-30"
            aria-label="Löschen"
          >
            ⌫
          </button>
        </div>

        <p class="text-[11px] text-slate-500">
          Tipp: Funktioniert per Touch-Tastenfeld oder Zahlentasten auf der Tastatur.
        </p>
      </div>
    </div>

    <!-- UNLOCKED GEDANKENRAUM -->
    <template v-else>
      <!-- Header -->
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div class="space-y-1">
          <div class="flex flex-wrap items-center gap-2.5">
            <h1 class="text-2xl font-black text-white tracking-tight">Gedankenraum</h1>
            <span class="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-500/15 border border-emerald-500/35 text-emerald-300">
              Geschützt • Pseudonymisiert
            </span>
          </div>
          <p class="text-xs text-slate-400">
            {{ activeCount }} aktiv • {{ easingCount }} wird leichter •
            {{ settings.analyzed_count }}/{{ settings.total_entries }} Tagebuch-Einträge gescannt
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button
            type="button"
            :disabled="backfillRunning"
            @click="runBackfill"
            class="px-3.5 py-2 rounded-2xl bg-indigo-500/20 hover:bg-indigo-500/30 border border-indigo-400/40 text-indigo-200 text-xs font-bold transition min-h-[40px] disabled:opacity-50"
          >
            {{ backfillRunning ? '⏳ Scanne…' : '✨ Vergangenheit scannen' }}
            <span v-if="settings.unanalyzed_count > 0 && !backfillRunning" class="ml-1 text-[10px] opacity-80">
              ({{ settings.unanalyzed_count }})
            </span>
          </button>
          <button
            type="button"
            @click="showSettings = true"
            class="px-3.5 py-2 rounded-2xl bg-slate-900 hover:bg-slate-800 border border-slate-700 text-slate-200 text-xs font-semibold transition min-h-[40px]"
          >
            ⚙️ Datenschutz &amp; Biometrie
          </button>
          <button
            type="button"
            @click="lockVault('')"
            class="px-3.5 py-2 rounded-2xl bg-slate-900 hover:bg-rose-500/20 border border-slate-700 hover:border-rose-500/40 text-slate-200 hover:text-rose-200 text-xs font-semibold transition min-h-[40px]"
          >
            🔒 Sperren
          </button>
        </div>
      </div>

      <!-- 1-Tap Biometrics Offer Banner after Setup -->
      <div
        v-if="showBiometricOffer && isWebAuthnSupported && !status.has_webauthn"
        class="glass-card rounded-3xl p-4 border-emerald-500/35 flex flex-col sm:flex-row sm:items-center justify-between gap-3 sheet-up"
      >
        <div class="flex items-center gap-3">
          <span class="text-2xl">👆</span>
          <div>
            <p class="text-xs font-bold text-white">Fingerabdruck / FaceID für 1-Tap Entsperren aktivieren?</p>
            <p class="text-[11px] text-slate-400">Spart beim nächsten Öffnen die PIN-Eingabe.</p>
          </div>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <button
            type="button"
            @click="showBiometricOffer = false"
            class="px-3 py-2 rounded-xl bg-slate-800 text-xs text-slate-300"
          >
            Später
          </button>
          <button
            type="button"
            :disabled="registeringWebAuthn"
            @click="registerBiometricDevice()"
            class="px-4 py-2 rounded-xl bg-emerald-500 text-slate-950 text-xs font-extrabold disabled:opacity-50"
          >
            {{ registeringWebAuthn ? 'Richte ein…' : 'Jetzt aktivieren' }}
          </button>
        </div>
      </div>

      <!-- Backfill Progress Bar -->
      <div v-if="backfillRunning" class="glass-card rounded-2xl p-4 space-y-2 border-indigo-500/35">
        <div class="flex items-center justify-between text-xs">
          <span class="font-bold text-indigo-200">✨ Durchsuche vergangene Einträge (pseudonymisiert)…</span>
          <span class="font-mono text-slate-300">
            {{ backfillProgress.scanned }} / {{ backfillProgress.total }} ({{ backfillPercent }}%)
          </span>
        </div>
        <div class="h-2 w-full rounded-full bg-slate-900 overflow-hidden">
          <div
            class="h-full rounded-full bg-gradient-to-r from-indigo-400 to-cyan-400 transition-all duration-300"
            :style="{ width: `${backfillPercent}%` }"
          ></div>
        </div>
        <p class="text-[11px] text-slate-400">
          Bisher {{ backfillProgress.extracted }} Erwähnung(en) zugeordnet.
        </p>
      </div>

      <!-- Quick Private Input ("🔒 Privater Gedanke / Diktat") -->
      <div class="glass-card rounded-3xl overflow-hidden">
        <button
          type="button"
          @click="privateInputOpen = !privateInputOpen"
          class="w-full px-4 sm:px-5 py-3.5 flex items-center justify-between text-left hover:bg-white/[0.02] transition"
        >
          <div class="flex items-center gap-2.5">
            <span class="text-base">🔒</span>
            <div>
              <span class="text-xs sm:text-sm font-bold text-white block">Privater Gedanke / Diktat</span>
              <span class="text-[11px] text-slate-400">Bleibt im geschützten Gedankenraum • Namen/Begriffe lokal pseudonymisiert</span>
            </div>
          </div>
          <span class="text-xs text-slate-400 font-semibold px-2.5 py-1 rounded-xl bg-slate-900/90 border border-slate-800">
            {{ privateInputOpen ? 'Einklappen ▲' : 'Öffnen ▼' }}
          </span>
        </button>

        <div v-if="privateInputOpen" class="px-4 sm:px-5 pb-4 pt-1 space-y-3 border-t border-slate-800/70">
          <textarea
            v-model="privateText"
            rows="4"
            placeholder="Was beschäftigt dich gerade wirklich? Schreib es frei herunter oder diktiere lokal…"
            class="w-full bg-slate-950/90 border border-slate-800 focus:border-cyan-500/50 rounded-2xl p-3.5 text-sm text-white placeholder-slate-500 outline-none resize-y"
          ></textarea>

          <p v-if="isDictating && interimTranscript" class="text-xs text-cyan-300 italic px-1">
            🎙️ {{ interimTranscript }}
          </p>

          <div class="flex flex-wrap items-center justify-between gap-2">
            <button
              v-if="isSpeechSupported"
              type="button"
              @click="toggleDictation"
              class="px-3.5 py-2.5 rounded-2xl text-xs font-bold border transition flex items-center gap-2 min-h-[42px]"
              :class="
                isDictating
                  ? 'bg-rose-500/20 border-rose-400/50 text-rose-200 animate-pulse'
                  : 'bg-slate-900 border-slate-700 text-slate-200 hover:bg-slate-800'
              "
            >
              <span>🎙️</span>
              <span>{{ isDictating ? 'Diktat stoppen' : 'Lokal diktieren' }}</span>
            </button>
            <span v-else class="text-[11px] text-slate-500">
              Lokales Diktat (SpeechRecognition) in diesem Browser nicht verfügbar.
            </span>

            <button
              type="button"
              :disabled="!privateText.trim() || analyzingNote"
              @click="analyzePrivateNote"
              class="px-4 py-2.5 rounded-2xl bg-gradient-to-r from-cyan-500 to-indigo-500 hover:from-cyan-400 hover:to-indigo-400 text-slate-950 text-xs font-extrabold transition min-h-[42px] disabled:opacity-40 ml-auto"
            >
              {{ analyzingNote ? '⏳ Analysiere…' : '✨ Pseudonymisiert analysieren' }}
            </button>
          </div>
        </div>
      </div>

      <!-- Toolbar -->
      <div class="flex flex-wrap items-center justify-between gap-2.5">
        <div class="flex flex-wrap items-center gap-2">
          <!-- View Switch -->
          <div class="inline-flex rounded-xl bg-gray-900 p-1 border border-gray-800 text-xs">
            <button
              type="button"
              @click="viewMode = 'bubbles'"
              class="px-3 py-1.5 rounded-lg font-semibold transition"
              :class="viewMode === 'bubbles' ? 'bg-cyan-500/20 text-cyan-300' : 'text-gray-400 hover:text-white'"
            >
              🫧 Blasen
            </button>
            <button
              type="button"
              @click="viewMode = 'list'"
              class="px-3 py-1.5 rounded-lg font-semibold transition"
              :class="viewMode === 'list' ? 'bg-cyan-500/20 text-cyan-300' : 'text-gray-400 hover:text-white'"
            >
              📋 Liste
            </button>
          </div>

          <!-- Status Filter -->
          <div class="inline-flex rounded-xl bg-gray-900 p-1 border border-gray-800 text-xs">
            <button
              type="button"
              @click="statusFilter = 'active_easing'"
              class="px-3 py-1.5 rounded-lg font-semibold transition"
              :class="statusFilter === 'active_easing' ? 'bg-indigo-500/20 text-indigo-300' : 'text-gray-400 hover:text-white'"
            >
              Aktiv &amp; Leichter
            </button>
            <button
              type="button"
              @click="statusFilter = 'all'"
              class="px-3 py-1.5 rounded-lg font-semibold transition"
              :class="statusFilter === 'all' ? 'bg-indigo-500/20 text-indigo-300' : 'text-gray-400 hover:text-white'"
            >
              Alle (inkl. Gelöst)
            </button>
          </div>
        </div>

        <button
          type="button"
          @click="showCreateSheet = true"
          class="px-4 py-2 rounded-2xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 text-xs font-extrabold transition min-h-[40px]"
        >
          + Manuell anlegen
        </button>
      </div>

      <!-- Main Content: Bubble Map OR List -->
      <ProblemBubbleMap
        v-if="viewMode === 'bubbles'"
        :themes="filteredThemes"
        :selected-id="selectedTheme?.id ?? null"
        @select-theme="openThemeDetail"
      />

      <div v-else class="space-y-3">
        <div
          v-if="!filteredThemes.length"
          class="bg-gray-900/50 border border-dashed border-gray-800 rounded-3xl p-8 text-center space-y-2"
        >
          <div class="text-3xl">🫧</div>
          <p class="text-sm font-bold text-white">Keine Themen in dieser Ansicht</p>
          <p class="text-xs text-gray-400">
            Scanne deine Vergangenheit, verfasse einen privaten Gedanken oder lege manuell ein Thema an.
          </p>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <button
            v-for="t in filteredThemes"
            :key="t.id"
            type="button"
            @click="openThemeDetail(t)"
            class="glass-card rounded-2xl p-4 text-left hover:border-cyan-400/40 transition space-y-2.5"
            :style="{ opacity: Math.max(0.55, Number(t.bubble_opacity ?? 1)) }"
          >
            <div class="flex items-start justify-between gap-2">
              <div class="flex items-center gap-2.5 min-w-0">
                <span class="text-2xl shrink-0">{{ t.emoji || '💭' }}</span>
                <div class="min-w-0">
                  <h3 class="text-sm font-extrabold text-white truncate">{{ t.title }}</h3>
                  <span class="text-[11px] text-slate-400">
                    {{ t.category || 'Allgemein' }} • {{ formatDaysSince(t.days_since) }} • {{ t.mention_count || 0 }}×
                  </span>
                </div>
              </div>
              <span
                class="px-2.5 py-0.5 rounded-full text-[10px] font-bold border shrink-0"
                :class="(statusMeta[t.status] || statusMeta.active).badgeClass"
              >
                {{ (statusMeta[t.status] || statusMeta.active).label }}
              </span>
            </div>

            <p v-if="t.summary" class="text-xs text-slate-300 line-clamp-2 leading-relaxed">
              {{ t.summary }}
            </p>

            <div class="flex items-center justify-between gap-3 pt-1">
              <div class="flex-1 h-1.5 rounded-full bg-slate-800 overflow-hidden">
                <div
                  class="h-full rounded-full"
                  :style="{
                    width: `${Math.min(100, (Number(t.intensity || 5) / 10) * 100)}%`,
                    backgroundColor: t.color || '#38bdf8',
                  }"
                ></div>
              </div>
              <span class="text-[11px] font-mono text-slate-300 shrink-0">{{ t.intensity ?? 5 }}/10</span>
            </div>
          </button>
        </div>
      </div>
    </template>

    <!-- THEME DETAIL BOTTOM SHEET -->
    <BottomSheet
      :open="!!selectedTheme"
      :title="selectedTheme ? `${selectedTheme.emoji || '💭'} ${selectedTheme.title}` : ''"
      :subtitle="selectedTheme ? `${selectedTheme.category || 'Allgemein'} • ${selectedTheme.mention_count || 0} Erwähnungen • ${formatDaysSince(selectedTheme.days_since)}` : ''"
      @close="closeThemeDetail"
    >
      <div v-if="selectedTheme" class="space-y-5 text-xs">
        <p v-if="selectedTheme.summary" class="text-xs text-slate-300 leading-relaxed bg-slate-950/70 border border-slate-800 rounded-2xl p-3.5">
          {{ selectedTheme.summary }}
        </p>

        <!-- Status Pills -->
        <div class="space-y-2">
          <label class="text-[11px] font-bold uppercase tracking-wider text-slate-400 block">Status</label>
          <div class="grid grid-cols-3 gap-2">
            <button
              v-for="st in ['active', 'easing', 'resolved']"
              :key="st"
              type="button"
              @click="editStatus = st"
              class="py-2 px-2.5 rounded-xl text-xs font-bold border transition text-center"
              :class="
                editStatus === st
                  ? statusMeta[st].badgeClass
                  : 'bg-slate-950/80 border-slate-800 text-slate-400 hover:text-white'
              "
            >
              {{ statusMeta[st].pill }}
            </button>
          </div>
        </div>

        <!-- Intensity Slider -->
        <div class="space-y-2 bg-slate-950/70 border border-slate-800 rounded-2xl p-3.5">
          <div class="flex items-center justify-between">
            <label class="text-[11px] font-bold uppercase tracking-wider text-slate-400">Aktuelle Belastung / Intensität</label>
            <span class="font-mono font-extrabold text-sm text-cyan-300">{{ editIntensity }} / 10</span>
          </div>
          <input
            v-model.number="editIntensity"
            type="range"
            min="1"
            max="10"
            step="1"
            class="w-full text-cyan-400"
          />
        </div>

        <!-- 3 Tabs -->
        <div class="grid grid-cols-3 gap-1 bg-slate-950 p-1 rounded-2xl border border-slate-800">
          <button
            type="button"
            @click="detailTab = 'decompose'"
            class="py-2 px-2 rounded-xl font-bold transition text-[11px]"
            :class="detailTab === 'decompose' ? 'bg-cyan-500/20 text-cyan-200' : 'text-slate-400 hover:text-white'"
          >
            🧩 Zerlegen
          </button>
          <button
            type="button"
            @click="detailTab = 'directions'"
            class="py-2 px-2 rounded-xl font-bold transition text-[11px]"
            :class="detailTab === 'directions' ? 'bg-indigo-500/20 text-indigo-200' : 'text-slate-400 hover:text-white'"
          >
            💡 Denkrichtungen
          </button>
          <button
            type="button"
            @click="detailTab = 'history'"
            class="py-2 px-2 rounded-xl font-bold transition text-[11px]"
            :class="detailTab === 'history' ? 'bg-emerald-500/20 text-emerald-200' : 'text-slate-400 hover:text-white'"
          >
            📅 Verlauf &amp; Zitate
          </button>
        </div>

        <!-- Tab 1: Zerlegen (sub_factors) -->
        <div v-if="detailTab === 'decompose'" class="space-y-3">
          <div v-if="!editSubFactors.length" class="p-4 rounded-2xl bg-slate-950/60 border border-dashed border-slate-800 text-slate-400 text-center">
            Noch keine Teilaspekte. Zerlege das Thema mit KI oder füge eigene Punkte hinzu.
          </div>

          <div v-else class="space-y-2">
            <div
              v-for="(sf, idx) in editSubFactors"
              :key="sf.id || idx"
              class="flex items-start gap-2.5 p-3 rounded-2xl bg-slate-950/80 border border-slate-800"
            >
              <input
                type="checkbox"
                :checked="sf.resolved"
                @change="toggleSubFactor(sf)"
                class="mt-0.5 w-4 h-4 rounded accent-emerald-400 shrink-0 cursor-pointer"
              />
              <div class="flex-1 min-w-0 space-y-0.5">
                <div class="flex items-center gap-2 flex-wrap">
                  <span
                    class="font-semibold text-xs"
                    :class="sf.resolved ? 'line-through text-slate-500' : 'text-slate-100'"
                  >
                    {{ sf.title }}
                  </span>
                  <span v-if="sf.kind" class="px-1.5 py-0.5 rounded-md bg-slate-900 border border-slate-800 text-[10px] text-slate-400">
                    {{ sf.kind }}
                  </span>
                </div>
                <p v-if="sf.detail" class="text-[11px] text-slate-400 leading-relaxed">{{ sf.detail }}</p>
              </div>
              <button
                type="button"
                @click="removeSubFactor(idx)"
                class="text-slate-500 hover:text-rose-400 px-1.5 py-0.5 shrink-0"
                title="Entfernen"
              >
                ✕
              </button>
            </div>
          </div>

          <!-- Add custom sub-factor -->
          <div class="flex gap-2">
            <input
              v-model="newSubFactorTitle"
              @keyup.enter="addCustomSubFactor"
              placeholder="Eigenen Teilaspekt hinzufügen…"
              class="flex-1 bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white placeholder-slate-500"
            />
            <button
              type="button"
              :disabled="!newSubFactorTitle.trim()"
              @click="addCustomSubFactor"
              class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-white font-bold disabled:opacity-40"
            >
              +
            </button>
          </div>

          <button
            type="button"
            :disabled="decomposingTheme"
            @click="decomposeWithAi"
            class="w-full py-2.5 px-4 rounded-2xl bg-indigo-500/20 hover:bg-indigo-500/30 border border-indigo-400/40 text-indigo-200 font-bold transition disabled:opacity-50"
          >
            {{ decomposingTheme ? '⏳ Zerlege pseudonymisiert…' : '✨ Mit KI tiefer zerlegen (pseudonymisiert)' }}
          </button>
        </div>

        <!-- Tab 2: Denkrichtungen -->
        <div v-else-if="detailTab === 'directions'" class="space-y-2.5">
          <div
            v-if="!(selectedTheme.suggestions && selectedTheme.suggestions.length)"
            class="p-4 rounded-2xl bg-slate-950/60 border border-dashed border-slate-800 text-slate-400 text-center space-y-2"
          >
            <p>Noch keine Denkrichtungen hinterlegt.</p>
            <button
              type="button"
              :disabled="decomposingTheme"
              @click="decomposeWithAi"
              class="px-3.5 py-2 rounded-xl bg-indigo-500/20 border border-indigo-400/40 text-indigo-200 font-bold"
            >
              ✨ Denkrichtungen generieren
            </button>
          </div>

          <div
            v-for="(s, idx) in selectedTheme.suggestions || []"
            :key="idx"
            class="p-3.5 rounded-2xl bg-slate-950/80 border border-indigo-500/25 space-y-1.5"
          >
            <div class="flex items-center justify-between gap-2">
              <h4 class="text-xs font-extrabold text-white">{{ s.title }}</h4>
              <span v-if="s.perspective" class="px-2 py-0.5 rounded-full bg-indigo-500/15 border border-indigo-400/30 text-[10px] text-indigo-200 shrink-0">
                {{ s.perspective }}
              </span>
            </div>
            <p v-if="s.prompt" class="text-xs text-slate-300 leading-relaxed">{{ s.prompt }}</p>
          </div>
        </div>

        <!-- Tab 3: Verlauf & Zitate -->
        <div v-else class="space-y-2.5">
          <div v-if="detailLoading" class="text-center text-slate-400 py-4">Lade Verlauf…</div>
          <div
            v-else-if="!detailMentions.length"
            class="p-4 rounded-2xl bg-slate-950/60 border border-dashed border-slate-800 text-slate-400 text-center"
          >
            Noch keine Erwähnungen aus Einträgen verknüpft.
          </div>
          <div
            v-for="m in detailMentions"
            :key="m.id"
            class="p-3.5 rounded-2xl bg-slate-950/80 border border-slate-800 space-y-2"
          >
            <div class="flex items-center justify-between gap-2 text-[11px]">
              <span class="font-mono font-bold text-slate-300">{{ m.entry_date }}</span>
              <div class="flex items-center gap-1.5">
                <span v-if="m.source" class="px-2 py-0.5 rounded-full bg-slate-900 border border-slate-700 text-[10px] text-slate-400">
                  {{ m.source }}
                </span>
                <span class="px-2 py-0.5 rounded-full bg-cyan-500/15 border border-cyan-500/30 text-cyan-200 font-mono text-[10px]">
                  {{ m.intensity }}/10
                </span>
              </div>
            </div>
            <p v-if="m.quote" class="text-xs text-slate-200 italic leading-relaxed border-l-2 border-cyan-500/50 pl-2.5">
              „{{ m.quote }}“
            </p>
            <p v-if="m.own_part" class="text-[11px] text-amber-200/90 bg-amber-500/10 border border-amber-500/20 rounded-xl px-2.5 py-1.5">
              <span class="font-bold">Eigener Anteil:</span> {{ m.own_part }}
            </p>
          </div>
        </div>

        <!-- Eigene Notizen -->
        <div class="space-y-1.5 pt-2 border-t border-slate-800">
          <label class="text-[11px] font-bold uppercase tracking-wider text-slate-400 block">Eigene Notizen</label>
          <textarea
            v-model="editNotes"
            rows="3"
            placeholder="Deine persönlichen Gedanken, Erkenntnisse oder nächsten Schritte…"
            class="w-full bg-slate-950 border border-slate-800 rounded-2xl p-3 text-xs text-white placeholder-slate-500"
          ></textarea>
        </div>

        <!-- Save & Delete -->
        <div class="flex items-center justify-between gap-3 pt-1">
          <button
            type="button"
            @click="deleteSelectedTheme"
            class="px-3.5 py-2.5 rounded-xl bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/30 text-rose-300 font-bold transition"
          >
            Löschen
          </button>
          <button
            type="button"
            :disabled="savingTheme"
            @click="saveThemeDetails"
            class="px-5 py-2.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-extrabold transition disabled:opacity-50"
          >
            {{ savingTheme ? 'Speichere…' : 'Speichern' }}
          </button>
        </div>
      </div>
    </BottomSheet>

    <!-- CREATE THEME BOTTOM SHEET -->
    <BottomSheet
      :open="showCreateSheet"
      title="Neues Thema anlegen"
      subtitle="Manuell im Gedankenraum festhalten"
      @close="showCreateSheet = false"
    >
      <div class="space-y-4 text-xs">
        <div>
          <label class="text-slate-400 block mb-1 font-semibold">Titel</label>
          <input
            v-model="createForm.title"
            placeholder="z. B. Überforderung im Projekt"
            class="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2.5 text-sm text-white"
          />
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label class="text-slate-400 block mb-1 font-semibold">Kategorie</label>
            <select v-model="createForm.category" class="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2.5 text-white">
              <option v-for="c in categoryOptions" :key="c" :value="c">{{ c }}</option>
            </select>
          </div>
          <div>
            <label class="text-slate-400 block mb-1 font-semibold">Intensität ({{ createForm.intensity }}/10)</label>
            <input v-model.number="createForm.intensity" type="range" min="1" max="10" class="w-full text-cyan-400 mt-2" />
          </div>
        </div>

        <div>
          <label class="text-slate-400 block mb-1.5 font-semibold">Emoji</label>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="em in emojiOptions"
              :key="em"
              type="button"
              @click="createForm.emoji = em"
              class="w-9 h-9 rounded-xl border text-base flex items-center justify-center transition"
              :class="createForm.emoji === em ? 'bg-cyan-500/20 border-cyan-400' : 'bg-slate-950 border-slate-800'"
            >
              {{ em }}
            </button>
          </div>
        </div>

        <div>
          <label class="text-slate-400 block mb-1 font-semibold">Kurzbeschreibung (optional)</label>
          <textarea
            v-model="createForm.summary"
            rows="2"
            placeholder="Worum geht es im Kern?"
            class="w-full bg-slate-950 border border-slate-800 rounded-xl p-3 text-white"
          ></textarea>
        </div>

        <div class="flex justify-end gap-2 pt-1">
          <button type="button" @click="showCreateSheet = false" class="px-4 py-2.5 rounded-xl bg-slate-800 text-slate-300 font-semibold">
            Abbrechen
          </button>
          <button
            type="button"
            :disabled="!createForm.title.trim() || creatingTheme"
            @click="createManualTheme"
            class="px-5 py-2.5 rounded-xl bg-cyan-500 text-slate-950 font-extrabold disabled:opacity-40"
          >
            {{ creatingTheme ? 'Speichere…' : 'Anlegen' }}
          </button>
        </div>
      </div>
    </BottomSheet>

    <!-- SETTINGS BOTTOM SHEET (Datenschutz & Biometrie) -->
    <BottomSheet
      :open="showSettings"
      title="Datenschutz &amp; Biometrie"
      subtitle="Lokale Pseudonymisierung, Geräte &amp; PIN"
      @close="showSettings = false"
    >
      <div class="space-y-6 text-xs">
        <!-- Sensitive Terms -->
        <div class="space-y-3 bg-slate-950/70 border border-slate-800 rounded-2xl p-4">
          <div>
            <h3 class="text-xs font-extrabold text-white">🛡️ Sensible Begriffe (lokale Pseudonymisierung)</h3>
            <p class="text-[11px] text-slate-400 mt-0.5">
              Diese Wörter (z. B. Firmenname, Nachname, Ort) werden vor jedem KI-Aufruf lokal durch Platzhalter ersetzt.
            </p>
          </div>

          <div v-if="(settings.sensitive_terms || []).length" class="flex flex-wrap gap-1.5">
            <span
              v-for="term in settings.sensitive_terms"
              :key="term"
              class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-500/15 border border-emerald-500/35 text-emerald-200 font-semibold"
            >
              <span>{{ term }}</span>
              <button
                type="button"
                @click="removeSensitiveTerm(term)"
                class="text-emerald-300/70 hover:text-rose-300"
                title="Begriff entfernen"
              >
                ✕
              </button>
            </span>
          </div>
          <p v-else class="text-[11px] text-slate-500">Noch keine eigenen Begriffe hinterlegt (Personen aus Kontakten werden automatisch geschützt).</p>

          <div class="flex gap-2">
            <input
              v-model="newSensitiveTerm"
              @keyup.enter="addSensitiveTerm"
              placeholder="Begriff hinzufügen (z. B. Firma XYZ)…"
              class="flex-1 bg-slate-900 border border-slate-800 rounded-xl px-3 py-2 text-white placeholder-slate-500"
            />
            <button
              type="button"
              :disabled="!newSensitiveTerm.trim() || savingSettings"
              @click="addSensitiveTerm"
              class="px-3.5 py-2 rounded-xl bg-emerald-500/20 border border-emerald-400/40 text-emerald-200 font-bold disabled:opacity-40"
            >
              Hinzufügen
            </button>
          </div>
        </div>

        <!-- WebAuthn Devices -->
        <div class="space-y-3 bg-slate-950/70 border border-slate-800 rounded-2xl p-4">
          <div>
            <h3 class="text-xs font-extrabold text-white">👆 Biometrie-Geräte (WebAuthn / Passkey)</h3>
            <p class="text-[11px] text-slate-400 mt-0.5">
              Entsperre den Gedankenraum per Fingerabdruck, FaceID oder Windows Hello.
            </p>
          </div>

          <div v-if="(settings.webauthn_credentials || []).length" class="space-y-2">
            <div
              v-for="cred in settings.webauthn_credentials"
              :key="cred.id"
              class="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-slate-900 border border-slate-800"
            >
              <div class="min-w-0">
                <p class="font-bold text-white truncate">{{ cred.label || 'Biometrie-Gerät' }}</p>
                <p v-if="cred.created_at" class="text-[10px] text-slate-400 font-mono truncate">{{ cred.created_at }}</p>
              </div>
              <button
                type="button"
                @click="deleteWebAuthnCredential(cred.id)"
                class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-800 text-rose-300 hover:bg-rose-500/15 shrink-0"
              >
                Entfernen
              </button>
            </div>
          </div>
          <p v-else class="text-[11px] text-slate-500">Noch kein Biometrie-Gerät verknüpft.</p>

          <div v-if="isWebAuthnSupported" class="flex flex-col sm:flex-row gap-2 pt-1">
            <input
              v-model="newDeviceLabel"
              placeholder="Gerätename (optional)"
              class="flex-1 bg-slate-900 border border-slate-800 rounded-xl px-3 py-2 text-white placeholder-slate-500"
            />
            <button
              type="button"
              :disabled="registeringWebAuthn"
              @click="registerBiometricDevice()"
              class="px-4 py-2 rounded-xl bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-400/40 text-cyan-200 font-bold disabled:opacity-50"
            >
              {{ registeringWebAuthn ? 'Richte ein…' : '👆 Gerät hinzufügen' }}
            </button>
          </div>
          <p v-else class="text-[11px] text-slate-500">WebAuthn wird in diesem Browser / Kontext nicht unterstützt.</p>
        </div>

        <!-- Change PIN -->
        <div class="space-y-3 bg-slate-950/70 border border-slate-800 rounded-2xl p-4">
          <h3 class="text-xs font-extrabold text-white">🔑 PIN ändern</h3>
          <div class="grid grid-cols-2 gap-2">
            <input
              v-model="pinChangeNew"
              type="password"
              inputmode="numeric"
              maxlength="8"
              placeholder="Neue PIN (4–8 Ziffern)"
              class="bg-slate-900 border border-slate-800 rounded-xl px-3 py-2 text-white"
            />
            <input
              v-model="pinChangeConfirm"
              type="password"
              inputmode="numeric"
              maxlength="8"
              placeholder="PIN wiederholen"
              class="bg-slate-900 border border-slate-800 rounded-xl px-3 py-2 text-white"
            />
          </div>
          <p v-if="pinChangeError" class="text-[11px] text-rose-400">{{ pinChangeError }}</p>
          <p v-if="pinChangeMsg" class="text-[11px] text-emerald-300">{{ pinChangeMsg }}</p>
          <div class="flex justify-end">
            <button
              type="button"
              :disabled="changingPin"
              @click="changePin"
              class="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-white font-bold disabled:opacity-50"
            >
              {{ changingPin ? 'Speichere…' : 'PIN speichern' }}
            </button>
          </div>
        </div>
      </div>
    </BottomSheet>
  </div>
</template>
