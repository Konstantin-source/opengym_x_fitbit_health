<script setup>
import { ref, onUnmounted } from 'vue'

const props = defineProps({
  compact: { type: Boolean, default: false },
  allowUpload: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
})

const emit = defineEmits(['audio-ready'])

const isRecording = ref(false)
const elapsedSeconds = ref(0)
const bars = ref(Array(20).fill(18))
const errorMsg = ref('')

let mediaRecorder = null
let audioChunks = []
let timerInterval = null
let audioCtx = null
let analyser = null
let animFrame = null
let wakeLock = null
let activeStream = null
let chosenMime = 'audio/webm'

function pickSupportedMime() {
  const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg']
  if (typeof MediaRecorder === 'undefined') return ''
  for (const m of candidates) {
    if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(m)) return m
  }
  return ''
}

function formatTime(sec) {
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

async function startRecording() {
  errorMsg.value = ''
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    errorMsg.value = 'Mikrofon im Browser blockiert (HTTPS nötig) – nutze „Sprachmemo hochladen“ oder Tippen.'
    return
  }
  try {
    try {
      activeStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: { ideal: 1 },
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      })
    } catch {
      activeStream = await navigator.mediaDevices.getUserMedia({ audio: true })
    }
    chosenMime = pickSupportedMime()
    const recorderOptions = {}
    if (chosenMime) recorderOptions.mimeType = chosenMime
    recorderOptions.audioBitsPerSecond = 32000
    try {
      mediaRecorder = new MediaRecorder(activeStream, recorderOptions)
    } catch {
      mediaRecorder = chosenMime
        ? new MediaRecorder(activeStream, { mimeType: chosenMime })
        : new MediaRecorder(activeStream)
    }

    audioChunks = []
    mediaRecorder.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) audioChunks.push(e.data)
    }
    mediaRecorder.onstop = () => {
      const finalMime = mediaRecorder.mimeType || chosenMime || 'audio/webm'
      const blob = new Blob(audioChunks, { type: finalMime })
      cleanup()
      if (blob.size > 0) {
        emit('audio-ready', { blob, duration: elapsedSeconds.value, mime: finalMime })
      }
    }

    // Wake Lock while recording
    if (navigator.wakeLock) {
      navigator.wakeLock.request('screen').then((wl) => { wakeLock = wl }).catch(() => {})
    }

    if (navigator.vibrate) navigator.vibrate(25)
    mediaRecorder.start(250)
    isRecording.value = true
    elapsedSeconds.value = 0
    timerInterval = setInterval(() => {
      elapsedSeconds.value += 1
    }, 1000)

    // Live waveform via WebAudio (start AFTER isRecording = true so tick() runs!)
    try {
      const AudioContextCls = window.AudioContext || window.webkitAudioContext
      audioCtx = new AudioContextCls()
      if (audioCtx.state === 'suspended') {
        await audioCtx.resume()
      }
      const source = audioCtx.createMediaStreamSource(activeStream)
      analyser = audioCtx.createAnalyser()
      analyser.fftSize = 128
      analyser.smoothingTimeConstant = 0.72
      source.connect(analyser)
      const dataArray = new Uint8Array(analyser.frequencyBinCount)

      const tick = () => {
        if (!isRecording.value || !analyser) return
        analyser.getByteFrequencyData(dataArray)
        const nextBars = []
        for (let i = 0; i < 20; i++) {
          const distFromCenter = Math.abs(i - 9.5) / 9.5
          const binIdx = 1 + Math.min(15, Math.round(distFromCenter * 12))
          const val = dataArray[binIdx] || 0
          const boosted = Math.min(100, Math.round((val / 185) * 100))
          nextBars.push(Math.max(16, boosted))
        }
        bars.value = nextBars
        animFrame = requestAnimationFrame(tick)
      }
      tick()
    } catch {}
  } catch (err) {
    cleanup()
    errorMsg.value = 'Mikrofon-Zugriff nicht möglich. Nutze „Sprachmemo hochladen“ oder Tippen.'
  }
}

function stopRecording() {
  if (navigator.vibrate) navigator.vibrate(15)
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    mediaRecorder.stop()
  }
  isRecording.value = false
}

function handleFileUpload(event) {
  const file = event.target.files?.[0]
  if (!file) return
  emit('audio-ready', { blob: file, duration: 0, mime: file.type || 'audio/mp4' })
  event.target.value = ''
}

function cleanup() {
  if (timerInterval) clearInterval(timerInterval)
  if (animFrame) cancelAnimationFrame(animFrame)
  if (audioCtx) audioCtx.close().catch(() => {})
  if (wakeLock) wakeLock.release().catch(() => {})
  if (activeStream) activeStream.getTracks().forEach((t) => t.stop())
  timerInterval = null
  animFrame = null
  audioCtx = null
  analyser = null
  wakeLock = null
  activeStream = null
  bars.value = Array(20).fill(18)
}

onUnmounted(() => {
  if (isRecording.value) stopRecording()
  cleanup()
})
</script>

<template>
  <!-- Compact inline mode (used for follow-up answers & assistants) -->
  <div v-if="compact" class="flex flex-col gap-1.5">
    <div class="flex items-center gap-2">
      <button
        v-if="!isRecording"
        @click="startRecording"
        :disabled="disabled"
        type="button"
        class="px-3.5 py-2.5 rounded-xl bg-sky-500/15 border border-sky-500/30 text-sky-300 hover:bg-sky-500/25 active:scale-95 transition text-xs font-bold flex items-center gap-1.5 min-h-[44px] disabled:opacity-50 shrink-0"
      >
        🎙️ Einsprechen
      </button>
      <button
        v-else
        @click="stopRecording"
        type="button"
        class="px-3.5 py-2.5 rounded-xl bg-rose-500 text-white text-xs font-bold flex items-center gap-2 animate-pulse min-h-[44px] shrink-0 tabular-nums"
      >
        ⏹ Stopp ({{ formatTime(elapsedSeconds) }})
      </button>
      <label
        v-if="allowUpload && !isRecording"
        title="Sprachmemo hochladen"
        class="cursor-pointer px-3 py-2.5 rounded-xl bg-gray-950 border border-gray-800 hover:border-gray-700 active:scale-95 transition text-gray-300 text-xs font-semibold flex items-center justify-center min-w-[44px] min-h-[44px] shrink-0"
      >
        📎
        <input type="file" accept="audio/*" :disabled="disabled" @change="handleFileUpload" class="hidden" />
      </label>
    </div>
    <p v-if="errorMsg" class="text-[11px] text-amber-300">{{ errorMsg }}</p>
  </div>

  <!-- Hero mode (Start page) -->
  <div v-else class="flex flex-col items-center justify-center space-y-5 w-full">
    <div class="relative flex items-center justify-center py-2">
      <!-- Outer multi-layered ambient pulse rings -->
      <div
        v-if="isRecording"
        class="absolute w-48 h-48 rounded-full bg-rose-500/20 animate-ping"
      ></div>
      <div
        v-if="isRecording"
        class="absolute w-44 h-44 rounded-full border border-rose-400/35 animate-pulse"
      ></div>
      <template v-else>
        <div class="absolute w-48 h-48 rounded-full bg-sky-500/10 blur-xl animate-pulse"></div>
        <div class="absolute w-40 h-40 rounded-full border border-sky-400/20"></div>
      </template>

      <button
        type="button"
        :disabled="disabled"
        @click="isRecording ? stopRecording() : startRecording()"
        class="relative z-10 w-36 h-36 sm:w-40 sm:h-40 rounded-full flex flex-col items-center justify-center transition transform active:scale-95 shadow-2xl disabled:opacity-50 ring-4"
        :class="isRecording
          ? 'bg-gradient-to-br from-rose-500 via-rose-500 to-orange-500 text-white ring-rose-500/25 shadow-[0_0_48px_rgba(244,63,94,0.55)]'
          : 'bg-gradient-to-br from-sky-500 via-cyan-500 to-emerald-500 text-white ring-sky-400/20 shadow-[0_0_48px_rgba(14,165,233,0.4)] hover:brightness-110'"
      >
        <span class="text-4xl sm:text-5xl mb-1.5">{{ isRecording ? '⏹' : '🎙️' }}</span>
        <span class="text-xs font-extrabold tracking-wider uppercase tabular-nums">
          {{ isRecording ? formatTime(elapsedSeconds) : 'Aufnehmen' }}
        </span>
      </button>
    </div>

    <!-- Live Waveform or Upload Pill -->
    <div v-if="isRecording" class="flex flex-col items-center gap-2">
      <div class="flex items-center justify-center gap-1 h-11 px-4">
        <div
          v-for="(h, idx) in bars"
          :key="idx"
          class="w-1.5 rounded-full bg-gradient-to-t from-rose-500 via-amber-400 to-amber-200 transition-all duration-75"
          :style="{ height: `${h}%` }"
        ></div>
      </div>
      <span class="text-[11px] font-semibold text-rose-300/90">Tippen zum Stoppen</span>
    </div>

    <div v-else class="flex flex-col items-center gap-2.5">
      <span class="text-xs text-gray-400 font-medium">Tippe aufs Mikrofon & erzähl einfach los</span>
      <label class="cursor-pointer px-4 py-2.5 rounded-2xl bg-gray-950/80 border border-white/10 hover:border-white/20 active:scale-95 text-xs font-semibold text-gray-300 transition min-h-[44px] flex items-center gap-2 shadow-sm">
        <span>📎</span>
        <span>Sprachmemo hochladen</span>
        <input type="file" accept="audio/*" @change="handleFileUpload" class="hidden" />
      </label>
    </div>

    <p v-if="errorMsg" class="text-xs text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded-xl px-4 py-2 text-center max-w-sm">
      {{ errorMsg }}
    </p>
  </div>
</template>
