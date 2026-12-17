<script setup>
import { ref, computed, onUnmounted } from 'vue'

const props = defineProps({
  entryDate: { type: String, required: true },
})

const emit = defineEmits(['close', 'use-transcript'])

const status = ref('idle') // 'idle' | 'connecting' | 'live' | 'error'
const errorMsg = ref('')
const isMuted = ref(false)
const isCoachSpeaking = ref(false)
const elapsedSec = ref(0)
const textMsg = ref('')
const messages = ref([]) // { role: 'user' | 'coach', text: string }

let ws = null
let timer = null
let micStream = null
let micCtx = null
let processorNode = null
let playCtx = null
let nextPlayTime = 0

const formattedTime = computed(() => {
  const m = String(Math.floor(elapsedSec.value / 60)).padStart(2, '0')
  const s = String(elapsedSec.value % 60).padStart(2, '0')
  return `${m}:${s}`
})

const hasTranscript = computed(() => messages.value.some((m) => m.text.trim().length > 0))

function appendTranscript(role, chunk) {
  const clean = (chunk || '').trim()
  if (!clean) return
  const last = messages.value[messages.value.length - 1]
  if (last && last.role === role) {
    last.text = `${last.text} ${clean}`.replace(/\s+/g, ' ').trim()
  } else {
    messages.value.push({ role, text: clean })
  }
}

function downsampleTo16kPcmBase64(float32, inputRate) {
  const targetRate = 16000
  const ratio = inputRate / targetRate
  const newLen = Math.max(1, Math.floor(float32.length / ratio))
  const pcm16 = new Int16Array(newLen)
  for (let i = 0; i < newLen; i++) {
    const idx = Math.min(float32.length - 1, Math.floor(i * ratio))
    const s = Math.max(-1, Math.min(1, float32[idx]))
    pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7fff
  }
  const bytes = new Uint8Array(pcm16.buffer)
  let bin = ''
  for (let i = 0; i < bytes.length; i++) {
    bin += String.fromCharCode(bytes[i])
  }
  return btoa(bin)
}

function playPcm24kBase64(b64) {
  if (!playCtx) {
    playCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 })
    nextPlayTime = playCtx.currentTime
  }
  if (playCtx.state === 'suspended') {
    playCtx.resume()
  }
  const bin = atob(b64)
  const bytes = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
  const pcm16 = new Int16Array(bytes.buffer)
  const float32 = new Float32Array(pcm16.length)
  for (let i = 0; i < pcm16.length; i++) {
    float32[i] = pcm16[i] / 32768.0
  }
  const buf = playCtx.createBuffer(1, float32.length, 24000)
  buf.getChannelData(0).set(float32)
  const src = playCtx.createBufferSource()
  src.buffer = buf
  src.connect(playCtx.destination)
  const startAt = Math.max(playCtx.currentTime, nextPlayTime)
  src.start(startAt)
  nextPlayTime = startAt + buf.duration
  isCoachSpeaking.value = true
  src.onended = () => {
    if (playCtx && playCtx.currentTime >= nextPlayTime - 0.05) {
      isCoachSpeaking.value = false
    }
  }
}

async function startSession() {
  if (status.value === 'connecting' || status.value === 'live') return
  errorMsg.value = ''
  status.value = 'connecting'

  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    })
  } catch (err) {
    status.value = 'error'
    errorMsg.value = 'Mikrofon-Zugriff nicht möglich. Bitte Berechtigung prüfen.'
    return
  }

  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const base = (import.meta.env.BASE_URL || '/').replace(/\/$/, '')
  const wsUrl = `${proto}//${window.location.host}${base}/api/live/ws?entry_date=${encodeURIComponent(props.entryDate)}`

  ws = new WebSocket(wsUrl)

  ws.onopen = () => {
    micCtx = new (window.AudioContext || window.webkitAudioContext)()
    const source = micCtx.createMediaStreamSource(micStream)
    processorNode = micCtx.createScriptProcessor(4096, 1, 1)
    processorNode.onaudioprocess = (e) => {
      if (!ws || ws.readyState !== WebSocket.OPEN || isMuted.value || status.value !== 'live') return
      const input = e.inputBuffer.getChannelData(0)
      const b64 = downsampleTo16kPcmBase64(input, micCtx.sampleRate)
      ws.send(JSON.stringify({ type: 'audio', data: b64 }))
    }
    source.connect(processorNode)
    processorNode.connect(micCtx.destination)
  }

  ws.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data)
      if (msg.type === 'ready') {
        status.value = 'live'
        elapsedSec.value = 0
        timer = setInterval(() => {
          elapsedSec.value += 1
        }, 1000)
      } else if (msg.type === 'audio' && msg.data) {
        playPcm24kBase64(msg.data)
      } else if (msg.type === 'transcript_in' && msg.text) {
        appendTranscript('user', msg.text)
      } else if (msg.type === 'transcript_out' && msg.text) {
        appendTranscript('coach', msg.text)
      } else if (msg.type === 'turn_complete') {
        isCoachSpeaking.value = false
      } else if (msg.type === 'error') {
        errorMsg.value = msg.message || 'Verbindungsfehler.'
        status.value = 'error'
      }
    } catch {}
  }

  ws.onerror = () => {
    if (status.value !== 'idle') {
      errorMsg.value = 'WebSocket-Verbindung fehlgeschlagen.'
      status.value = 'error'
    }
  }

  ws.onclose = () => {
    cleanupAudio()
    if (status.value === 'live' || status.value === 'connecting') {
      status.value = 'idle'
    }
  }
}

function sendTextTurn() {
  const txt = textMsg.value.trim()
  if (!txt || !ws || ws.readyState !== WebSocket.OPEN) return
  appendTranscript('user', txt)
  ws.send(JSON.stringify({ type: 'text', text: txt }))
  textMsg.value = ''
}

function cleanupAudio() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
  if (processorNode) {
    try {
      processorNode.disconnect()
    } catch {}
    processorNode = null
  }
  if (micCtx) {
    try {
      micCtx.close()
    } catch {}
    micCtx = null
  }
  if (micStream) {
    micStream.getTracks().forEach((t) => t.stop())
    micStream = null
  }
  if (playCtx) {
    try {
      playCtx.close()
    } catch {}
    playCtx = null
  }
  isCoachSpeaking.value = false
}

function stopSession() {
  if (ws && ws.readyState === WebSocket.OPEN) {
    try {
      ws.send(JSON.stringify({ type: 'stop' }))
    } catch {}
    ws.close()
  }
  ws = null
  cleanupAudio()
  status.value = 'idle'
}

function useAsEntry() {
  stopSession()
  const lines = messages.value.map((m) => (m.role === 'user' ? m.text : `[Coach: ${m.text}]`))
  emit('use-transcript', lines.join('\n'))
}

function closeModal() {
  stopSession()
  emit('close')
}

onUnmounted(() => {
  stopSession()
})
</script>

<template>
  <div class="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4 sheet-fade" @click.self="closeModal">
    <div
      class="border border-slate-800 w-full sm:max-w-lg rounded-t-3xl sm:rounded-3xl p-5 pb-sheet-safe space-y-4 max-h-[90vh] flex flex-col sheet-up"
      style="background-color: var(--pj-surface-elevated)"
    >
      <div class="sheet-handle sm:hidden"></div>

      <div class="flex items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-extrabold text-white flex items-center gap-2">
            <span>✨ Live-Coach</span>
            <span v-if="status === 'live'" class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/20 text-emerald-300 border border-emerald-500/35">
              LIVE {{ formattedTime }}
            </span>
          </h3>
          <p class="text-[11px] text-slate-400">Freies Gespräch über deinen Tag, Gedanken, Ziele &amp; Todos</p>
        </div>
        <button type="button" @click="closeModal" class="px-2.5 py-1 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-300">
          ✕
        </button>
      </div>

      <!-- Animated Voice Orb + Controls -->
      <div class="flex flex-col items-center justify-center py-3 space-y-3 rounded-2xl bg-slate-950/80 border border-slate-800/80">
        <div
          class="w-20 h-20 rounded-full flex items-center justify-center text-3xl transition-all duration-300"
          :class="status === 'live'
            ? isCoachSpeaking
              ? 'bg-gradient-to-br from-cyan-400 to-indigo-500 shadow-[0_0_32px_rgba(34,211,238,0.5)] scale-105'
              : 'bg-gradient-to-br from-emerald-400 to-cyan-500 shadow-[0_0_28px_rgba(16,185,129,0.45)] animate-pulse'
            : 'bg-slate-900 border border-slate-700 text-slate-300'"
        >
          {{ status === 'live' ? (isCoachSpeaking ? '🔊' : '🎙️') : '✨' }}
        </div>

        <div class="text-xs text-slate-300">
          <span v-if="status === 'idle'">Tippe auf Start und sprich einfach drauflos.</span>
          <span v-else-if="status === 'connecting'" class="text-cyan-300">Verbinde mit Gemini Live…</span>
          <span v-else-if="status === 'live'">{{ isCoachSpeaking ? 'Coach spricht…' : isMuted ? 'Mikrofon stumm' : 'Ich höre zu…' }}</span>
          <span v-else class="text-rose-300">Verbindung beendet</span>
        </div>

        <div class="flex items-center gap-2">
          <button
            v-if="status !== 'live' && status !== 'connecting'"
            type="button"
            @click="startSession"
            class="px-5 py-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 font-bold text-xs min-h-[40px]"
          >
            🎙️ Gespräch starten
          </button>
          <template v-else>
            <button
              type="button"
              @click="isMuted = !isMuted"
              class="px-3.5 py-2 rounded-xl border text-xs font-semibold min-h-[40px]"
              :class="isMuted ? 'bg-amber-500/20 border-amber-500/40 text-amber-200' : 'bg-slate-900 border-slate-700 text-slate-200'"
            >
              {{ isMuted ? '🔇 Stumm' : '🎤 Aktiv' }}
            </button>
            <button
              type="button"
              @click="stopSession"
              class="px-4 py-2 rounded-xl bg-rose-500/20 border border-rose-500/40 text-rose-200 font-bold text-xs min-h-[40px]"
            >
              ⏹ Beenden
            </button>
          </template>
        </div>
      </div>

      <div v-if="errorMsg" class="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
        {{ errorMsg }}
      </div>

      <!-- Live Transcript Feed -->
      <div class="flex-1 min-h-[120px] max-h-52 overflow-y-auto space-y-2 p-3 rounded-2xl bg-slate-950/60 border border-slate-800/70 text-xs">
        <p v-if="!messages.length" class="text-slate-500 text-center py-6">
          Das Gesprächstranskript erscheint hier live…
        </p>
        <div
          v-for="(m, idx) in messages"
          :key="idx"
          class="p-2.5 rounded-xl leading-relaxed"
          :class="m.role === 'user' ? 'bg-emerald-500/10 border border-emerald-500/25 text-emerald-100 ml-4' : 'bg-slate-900 border border-slate-800 text-slate-200 mr-4'"
        >
          <span class="text-[10px] font-bold uppercase tracking-wider block mb-0.5" :class="m.role === 'user' ? 'text-emerald-300' : 'text-cyan-300'">
            {{ m.role === 'user' ? 'Du' : 'Coach' }}
          </span>
          {{ m.text }}
        </div>
      </div>

      <!-- Optional text turn while live -->
      <div v-if="status === 'live'" class="flex items-center gap-2">
        <input
          v-model="textMsg"
          @keyup.enter="sendTextTurn"
          placeholder="Oder kurz tippen…"
          class="flex-1 bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white"
        />
        <button type="button" @click="sendTextTurn" class="px-3 py-2 rounded-xl bg-slate-800 text-xs text-white font-semibold">
          Senden
        </button>
      </div>

      <!-- Parse into Journal Entry -->
      <div class="flex items-center justify-end gap-2 pt-1">
        <button type="button" @click="closeModal" class="px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-300 min-h-[40px]">
          Schließen
        </button>
        <button
          type="button"
          :disabled="!hasTranscript"
          @click="useAsEntry"
          class="px-4 py-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 text-xs font-bold min-h-[40px] disabled:opacity-40"
        >
          ✨ Als Tageseintrag auswerten
        </button>
      </div>
    </div>
  </div>
</template>
