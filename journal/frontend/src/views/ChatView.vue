<script setup>
import { ref, nextTick, onMounted } from 'vue'

const messages = ref([])
const inputText = ref('')
const isLoading = ref(false)
const errorMsg = ref('')
const status = ref(null)
const listEndRef = ref(null)

const quickPrompts = [
  'Wie ist meine Erholung & Readiness heute?',
  'Wie hat sich mein Schlaf auf mein Training ausgewirkt?',
  'Welche Muskeln sind heute frisch fürs Gym?',
  'Fasse meine letzten 7 Tage zusammen',
  'Worauf habe ich diesen Monat am meisten eingezahlt?',
]

async function loadStatus() {
  try {
    const res = await fetch('/api/chat/status')
    if (res.ok) status.value = await res.json()
  } catch {}
}

async function scrollToBottom() {
  await nextTick()
  listEndRef.value?.scrollIntoView({ behavior: 'smooth', block: 'end' })
}

async function sendMessage(textOverride = null) {
  const text = (textOverride ?? inputText.value).trim()
  if (!text || isLoading.value) return

  errorMsg.value = ''
  const history = messages.value.slice(-8).map((m) => ({
    role: m.role,
    content: m.content,
  }))
  messages.value.push({ role: 'user', content: text })
  if (!textOverride) inputText.value = ''
  isLoading.value = true
  await scrollToBottom()

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, history }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || `Fehler (${res.status})`)
    }
    const data = await res.json()
    messages.value.push({ role: 'assistant', content: data.reply || '' })
  } catch (err) {
    errorMsg.value = err?.message || 'Antwort konnte nicht geladen werden.'
  } finally {
    isLoading.value = false
    await scrollToBottom()
  }
}

function clearChat() {
  messages.value = []
  errorMsg.value = ''
}

onMounted(loadStatus)
</script>

<template>
  <div class="space-y-4 pb-6">
    <!-- Header -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-2xl font-black text-white tracking-tight">💬 Frag dein Journal</h1>
        <p class="text-xs text-gray-400">Fragen zu Gesundheit, Schlaf, Training &amp; deinen Einträgen</p>
      </div>

      <div class="flex items-center gap-2">
        <button
          v-if="messages.length"
          type="button"
          @click="clearChat"
          class="px-3 py-2 rounded-xl bg-gray-900 border border-gray-800 text-xs font-semibold text-gray-300 hover:text-white min-h-[38px]"
        >
          Neu
        </button>
      </div>
    </div>

    <!-- Live Data Source Badges -->
    <div v-if="status" class="flex flex-wrap gap-2 text-[11px]">
      <span
        class="px-2.5 py-1 rounded-full border font-medium"
        :class="status.health_connected ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300' : 'bg-gray-900 border-gray-800 text-gray-400'"
      >
        🩺 PulseGym Health: {{ status.health_connected ? 'Verbunden' : 'Offline' }}
      </span>
      <span class="px-2.5 py-1 rounded-full bg-orange-500/10 border border-orange-500/30 text-orange-200 font-medium">
        🏋️ openGym: {{ status.workouts_14d }} Trainings (14T)
      </span>
      <span class="px-2.5 py-1 rounded-full bg-sky-500/10 border border-sky-500/30 text-sky-200 font-medium">
        📓 {{ status.entries_count }} Einträge
      </span>
    </div>

    <!-- Empty State + Quick Prompts -->
    <div v-if="!messages.length" class="bg-gray-900 border border-gray-800 rounded-3xl p-5 space-y-4">
      <div class="space-y-1">
        <h2 class="text-sm font-bold text-white">Stell eine Frage an deine Daten</h2>
        <p class="text-xs text-gray-400">
          Der Chat kombiniert deine PulseGym-Werte (Readiness, Schlaf, HRV, Ruhepuls, Schritte, Muskel-Regeneration), openGym-Workouts und Tagebucheinträge.
        </p>
      </div>
      <div class="flex flex-wrap gap-2">
        <button
          v-for="q in quickPrompts"
          :key="q"
          type="button"
          @click="sendMessage(q)"
          class="text-left px-3.5 py-2.5 rounded-2xl bg-gray-950 hover:bg-gray-800 border border-gray-800 hover:border-gray-700 text-xs text-gray-200 transition active:scale-[0.98]"
        >
          {{ q }}
        </button>
      </div>
    </div>

    <!-- Messages -->
    <div v-else class="space-y-3">
      <div
        v-for="(m, idx) in messages"
        :key="idx"
        class="flex"
        :class="m.role === 'user' ? 'justify-end' : 'justify-start'"
      >
        <div
          class="max-w-[90%] sm:max-w-[80%] rounded-3xl px-4 py-3 text-sm leading-relaxed whitespace-pre-wrap"
          :class="
            m.role === 'user'
              ? 'bg-emerald-500/20 border border-emerald-500/35 text-emerald-50 rounded-br-lg'
              : 'bg-gray-900 border border-gray-800 text-gray-100 rounded-bl-lg'
          "
        >
          {{ m.content }}
        </div>
      </div>

      <div v-if="isLoading" class="flex justify-start">
        <div class="rounded-3xl rounded-bl-lg px-4 py-3 bg-gray-900 border border-gray-800 text-xs text-gray-400 animate-pulse">
          ⏳ Analysiere deine Daten…
        </div>
      </div>
    </div>

    <!-- Error -->
    <div v-if="errorMsg" class="p-3 rounded-2xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
      {{ errorMsg }}
    </div>

    <div ref="listEndRef"></div>

    <!-- Sticky Composer -->
    <form
      @submit.prevent="sendMessage()"
      class="sticky bottom-[calc(5.25rem+env(safe-area-inset-bottom,0px))] md:bottom-4 z-30 bg-gray-900/95 backdrop-blur-md border border-white/10 rounded-2xl p-2 flex items-center gap-2 shadow-2xl"
    >
      <input
        v-model="inputText"
        type="text"
        placeholder="Frag nach Schlaf, Readiness, Training, Zielen…"
        :disabled="isLoading"
        class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3.5 py-2.5 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-emerald-500/50 min-h-[44px]"
      />
      <button
        type="submit"
        :disabled="isLoading || !inputText.trim()"
        class="px-4 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs min-h-[44px] disabled:opacity-40 transition shrink-0"
      >
        Senden
      </button>
    </form>
  </div>
</template>
