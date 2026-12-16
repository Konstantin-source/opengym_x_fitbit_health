<script setup>
import { ref, computed, onMounted } from 'vue'
import AudioRecorder from '../components/AudioRecorder.vue'

const progressData = ref({ iso_week: '', goals: [] })
const allGoals = ref([])
const showSheet = ref(false)
const editingGoalId = ref(null)
const showArchived = ref(false)

// Voice / Text Goal Assistant
const assistantText = ref('')
const isAnalyzing = ref(false)
const isApplying = ref(false)
const assistantError = ref('')
const assistantWarning = ref('')
const assistantSuccess = ref('')
const proposedResult = ref(null) // { transcript, summary, actions: [{ ...act, selected, aliasesText }] }

const categories = ['Sport', 'Karriere', 'Uni', 'Sozial', 'Projekt', 'Gesundheit', 'Persönlich']
const weekDayLabels = ['M', 'D', 'M', 'D', 'F', 'S', 'S']

const form = ref({
  title: '',
  emoji: '🎯',
  color: '#38bdf8',
  category: 'Persönlich',
  kind: 'hours',
  target_per_week: 3,
  aliasesText: '',
  deadline: '',
})

const archivedGoals = computed(() => allGoals.value.filter((g) => !g.is_active))

const selectedProposedCount = computed(() =>
  (proposedResult.value?.actions || []).filter((a) => a.selected).length
)

async function loadGoals() {
  const [pRes, gRes] = await Promise.all([
    fetch('/api/goals/progress'),
    fetch('/api/goals?include_archived=true'),
  ])
  if (pRes.ok) progressData.value = await pRes.json()
  if (gRes.ok) allGoals.value = await gRes.json()
}

async function runAssistant({ blob = null, duration = 0, text = '' }) {
  assistantError.value = ''
  assistantWarning.value = ''
  assistantSuccess.value = ''
  isAnalyzing.value = true
  try {
    const fd = new FormData()
    if (blob) {
      fd.append('audio_file', blob, 'goals_cmd.webm')
      fd.append('audio_seconds', String(duration || 0))
    }
    if (text) {
      fd.append('text', text)
    }
    const res = await fetch('/api/goals/assistant', { method: 'POST', body: fd })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || `Fehler (${res.status})`)
    }
    const data = await res.json()
    assistantWarning.value = data.warning || ''
    proposedResult.value = {
      transcript: data.transcript || '',
      summary: data.summary || '',
      actions: (data.actions || []).map((a) => ({
        ...a,
        selected: true,
        aliasesText: (a.aliases || []).join(', '),
      })),
    }
    assistantText.value = ''
  } catch (err) {
    assistantError.value = err.message || 'Konnte Eingabe nicht analysieren.'
  } finally {
    isAnalyzing.value = false
  }
}

async function submitAssistantText() {
  if (!assistantText.value.trim()) return
  await runAssistant({ text: assistantText.value.trim() })
}

async function applyProposedActions() {
  if (!proposedResult.value) return
  const chosen = proposedResult.value.actions
    .filter((a) => a.selected)
    .map((a) => ({
      action: a.action,
      goal_id: a.goal_id || null,
      title: (a.title || '').trim(),
      emoji: a.emoji || '🎯',
      color: a.color || '#38bdf8',
      category: a.category || 'Persönlich',
      kind: a.kind === 'count' ? 'count' : 'hours',
      target_per_week: Number(a.target_per_week) || 1,
      aliases: (a.aliasesText || '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
      deadline: a.deadline || null,
      reason: a.reason || '',
    }))
  if (!chosen.length) return

  isApplying.value = true
  assistantError.value = ''
  try {
    const res = await fetch('/api/goals/apply-actions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ actions: chosen }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Änderungen konnten nicht gespeichert werden.')
    }
    const result = await res.json()
    const parts = []
    if (result.created?.length) parts.push(`${result.created.length} angelegt`)
    if (result.updated?.length) parts.push(`${result.updated.length} geändert`)
    if (result.archived?.length) parts.push(`${result.archived.length} archiviert`)
    if (result.unarchived?.length) parts.push(`${result.unarchived.length} reaktiviert`)
    if (result.deleted?.length) parts.push(`${result.deleted.length} gelöscht`)
    assistantSuccess.value = `✓ Ziele aktualisiert (${parts.join(', ') || 'erledigt'}).`
    proposedResult.value = null
    await loadGoals()
  } catch (err) {
    assistantError.value = err.message
  } finally {
    isApplying.value = false
  }
}

function actionBadge(action) {
  const map = {
    create: { label: '🆕 Neu', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' },
    update: { label: '✏️ Ändern', cls: 'bg-sky-500/15 text-sky-300 border-sky-500/30' },
    archive: { label: '📦 Archivieren', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' },
    unarchive: { label: '♻️ Reaktivieren', cls: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30' },
    delete: { label: '🗑️ Löschen', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' },
  }
  return map[action] || map.create
}

function openCreate() {
  editingGoalId.value = null
  form.value = {
    title: '',
    emoji: '🎯',
    color: '#38bdf8',
    category: 'Persönlich',
    kind: 'count',
    target_per_week: 3,
    aliasesText: '',
    deadline: '',
  }
  showSheet.value = true
}

function openEdit(g) {
  const full = allGoals.value.find((x) => x.goal_id === g.goal_id) || g
  editingGoalId.value = g.goal_id
  form.value = {
    title: full.title,
    emoji: full.emoji,
    color: full.color,
    category: full.category,
    kind: full.kind,
    target_per_week: full.target_per_week,
    aliasesText: (full.aliases || []).join(', '),
    deadline: full.deadline || '',
  }
  showSheet.value = true
}

async function saveGoal() {
  if (!form.value.title.trim()) return
  const payload = {
    title: form.value.title.trim(),
    emoji: form.value.emoji || '🎯',
    color: form.value.color || '#38bdf8',
    category: form.value.category,
    kind: form.value.kind,
    target_per_week: Number(form.value.target_per_week),
    aliases: form.value.aliasesText.split(',').map((s) => s.trim()).filter(Boolean),
    deadline: form.value.deadline || null,
  }
  const url = editingGoalId.value ? `/api/goals/${editingGoalId.value}` : '/api/goals'
  const method = editingGoalId.value ? 'PATCH' : 'POST'
  const res = await fetch(url, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (res.ok) {
    showSheet.value = false
    await loadGoals()
  }
}

async function archiveGoal() {
  if (!editingGoalId.value) return
  if (!confirm('Dieses Ziel wirklich archivieren?')) return
  await fetch(`/api/goals/${editingGoalId.value}`, { method: 'DELETE' })
  showSheet.value = false
  await loadGoals()
}

async function deleteGoalPermanently(goalId, title) {
  if (!confirm(`Ziel „${title}“ wirklich endgültig löschen (inkl. aller Ziel-Logs)?`)) return
  await fetch(`/api/goals/${goalId}?permanent=true`, { method: 'DELETE' })
  showSheet.value = false
  await loadGoals()
}

async function restoreGoal(goalId) {
  await fetch(`/api/goals/${goalId}/restore`, { method: 'POST' })
  await loadGoals()
}

const focusMode = ref('points')
const includeOpenGymInFocus = ref(true)

const hasOpenGymInFocus = computed(() =>
  (progressData.value.focus_30d || []).some((item) => item.opengym_balanced || (item.opengym_auto_days_30d || 0) > 0)
)

const displayedFocus30d = computed(() => {
  const items = progressData.value.focus_30d || []
  if (includeOpenGymInFocus.value || !hasOpenGymInFocus.value) return items
  const manualOnly = items
    .map((item) => ({
      ...item,
      _pts: item.manual_points_30d ?? (item.opengym_balanced ? 0 : item.points_30d),
      _days: item.manual_days_30d ?? (item.opengym_balanced ? 0 : item.active_days_30d),
    }))
    .filter((item) => item._pts > 0 || item._days > 0)
  const totalPts = manualOnly.reduce((acc, i) => acc + i._pts, 0)
  const totalDays = manualOnly.reduce((acc, i) => acc + i._days, 0)
  return manualOnly
    .map((item) => ({
      ...item,
      active_days_30d: item._days,
      share_pct: totalPts > 0 ? Math.round((item._pts / totalPts) * 1000) / 10 : 0,
      days_share_pct: totalDays > 0 ? Math.round((item._days / totalDays) * 1000) / 10 : 0,
    }))
    .sort((a, b) => b._pts - a._pts || b._days - a._days)
})

const depositingKey = ref(null)
const depositFeedback = ref({})

async function quickDeposit(g, tier) {
  const key = `${g.goal_id}:${tier}`
  depositingKey.value = key
  try {
    const res = await fetch(`/api/goals/${g.goal_id}/deposit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tier }),
    })
    if (res.ok) {
      depositFeedback.value = { ...depositFeedback.value, [g.goal_id]: `✓ +${tier}` }
      await loadGoals()
      setTimeout(() => {
        const copy = { ...depositFeedback.value }
        delete copy[g.goal_id]
        depositFeedback.value = copy
      }, 1800)
    }
  } finally {
    depositingKey.value = null
  }
}

function cellStyle(cell, color) {
  if (!cell || !cell.points) {
    return { backgroundColor: 'rgba(255, 255, 255, 0.06)' }
  }
  const opacity = cell.tier === 'S' ? 0.38 : cell.tier === 'M' ? 0.68 : 1
  return {
    backgroundColor: color || '#38bdf8',
    opacity,
  }
}

function momentumClass(state) {
  if (state === 'active') return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
  if (state === 'flowing') return 'bg-sky-500/15 text-sky-300 border-sky-500/30'
  return 'bg-gray-800/80 text-gray-400 border-gray-700/60'
}

function formatNoteDate(iso) {
  if (!iso || iso.length < 10) return iso || ''
  return `${iso.slice(8, 10)}.${iso.slice(5, 7)}.`
}

onMounted(loadGoals)
</script>

<template>
  <div class="space-y-6">
    <!-- Header -->
    <div class="flex items-center justify-between gap-3">
      <div>
        <h1 class="text-2xl font-black text-white tracking-tight">Ziele</h1>
        <p class="text-xs text-gray-400">Einzahlungen & Fokus · ohne Wochenzwang</p>
      </div>
      <button @click="openCreate" class="px-4 py-2.5 rounded-2xl bg-sky-500 text-white text-xs font-bold shadow-lg min-h-[44px]">
        + Manuell anlegen
      </button>
    </div>

    <!-- Voice & Text Goal Assistant -->
    <div class="bg-gray-900/80 border border-indigo-500/30 rounded-3xl p-4 sm:p-5 space-y-3.5 relative">
      <div class="flex items-center justify-between gap-2">
        <div>
          <h2 class="text-sm font-black text-white">🎙️ Ziele einsprechen & verwalten</h2>
          <p class="text-[11px] text-gray-400">
            Z. B. „Ich will 3× pro Woche joggen und 5 Stunden lesen“ oder „Erhöhe Gym auf 4×“ oder „Archiviere Uni“.
          </p>
        </div>
        <span v-if="isAnalyzing" class="text-xs text-sky-300 font-semibold animate-pulse shrink-0">Analysiere…</span>
      </div>

      <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5">
        <AudioRecorder compact allow-upload :disabled="isAnalyzing" @audio-ready="(a) => runAssistant(a)" />
        <div class="flex-1 flex items-center gap-2">
          <input
            v-model="assistantText"
            @keyup.enter="submitAssistantText"
            :disabled="isAnalyzing"
            placeholder="Ziel anlegen, ändern oder archivieren…"
            class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-indigo-400 min-h-[44px]"
          />
          <button
            type="button"
            @click="submitAssistantText"
            :disabled="isAnalyzing || !assistantText.trim()"
            class="px-4 py-2.5 rounded-xl bg-gradient-to-r from-indigo-500 to-sky-500 text-white text-xs font-bold min-h-[44px] disabled:opacity-40 shrink-0"
          >
            ✨ Verstehen
          </button>
        </div>
      </div>

      <div v-if="assistantError" class="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
        {{ assistantError }}
      </div>
      <div v-if="assistantWarning" class="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-200">
        ℹ️ {{ assistantWarning }}
      </div>
      <div v-if="assistantSuccess" class="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-300">
        {{ assistantSuccess }}
      </div>

      <!-- Proposed Goal Actions Preview -->
      <div v-if="proposedResult" class="space-y-3 pt-2 border-t border-gray-800">
        <div class="space-y-1">
          <p v-if="proposedResult.transcript" class="text-[11px] text-gray-400 italic">
            „{{ proposedResult.transcript }}“
          </p>
          <p class="text-xs font-semibold text-indigo-200">{{ proposedResult.summary }}</p>
        </div>

        <div v-if="!proposedResult.actions.length" class="text-xs text-gray-400">
          Keine konkreten Ziel-Aktionen erkannt. Formuliere es gerne etwas genauer.
        </div>

        <div v-else class="space-y-2.5">
          <div
            v-for="(act, idx) in proposedResult.actions"
            :key="idx"
            class="p-3.5 rounded-2xl border space-y-2.5 transition"
            :class="act.selected ? 'bg-gray-950 border-indigo-500/40' : 'bg-gray-950/40 border-gray-800 opacity-50'"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-2 flex-wrap">
                <input type="checkbox" v-model="act.selected" class="accent-indigo-500 w-4 h-4" />
                <span class="px-2 py-0.5 rounded-full text-[10px] font-bold border" :class="actionBadge(act.action).cls">
                  {{ actionBadge(act.action).label }}
                </span>
                <span class="text-xs font-bold text-white">{{ act.emoji }} {{ act.title }}</span>
              </div>
              <span v-if="act.reason" class="text-[11px] text-gray-400">{{ act.reason }}</span>
            </div>

            <!-- Inline edits for create/update -->
            <div v-if="act.selected && (act.action === 'create' || act.action === 'update')" class="space-y-2 text-xs">
              <div class="grid grid-cols-4 sm:grid-cols-6 gap-2">
                <input v-model="act.emoji" class="col-span-1 bg-gray-900 border border-gray-800 rounded-lg px-2 py-2 text-center min-h-[40px]" />
                <input v-model="act.title" placeholder="Titel" class="col-span-3 sm:col-span-3 bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-2 text-white min-h-[40px]" />
                <input type="number" step="0.5" min="0.5" v-model.number="act.target_per_week" class="col-span-2 sm:col-span-1 bg-gray-900 border border-gray-800 rounded-lg px-2 py-2 text-white font-mono min-h-[40px]" />
                <select v-model="act.kind" class="col-span-2 sm:col-span-1 bg-gray-900 border border-gray-800 rounded-lg px-2 py-2 text-white min-h-[40px]">
                  <option value="hours">h / W</option>
                  <option value="count">× / W</option>
                </select>
              </div>
              <div class="grid grid-cols-2 sm:grid-cols-6 gap-2">
                <select v-model="act.category" class="col-span-1 sm:col-span-2 bg-gray-900 border border-gray-800 rounded-lg px-2 py-2 text-white min-h-[40px]">
                  <option v-for="c in categories" :key="c">{{ c }}</option>
                </select>
                <input type="date" v-model="act.deadline" title="Deadline (optional)" class="col-span-1 sm:col-span-1 bg-gray-900 border border-gray-800 rounded-lg px-2 py-2 text-[11px] text-gray-200 min-h-[40px]" />
                <input v-model="act.aliasesText" placeholder="Stichwörter (kommagetrennt)" class="col-span-1 sm:col-span-2 bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-2 text-[11px] text-gray-200 min-h-[40px]" />
                <input type="color" v-model="act.color" class="col-span-1 h-10 w-full bg-gray-900 border border-gray-800 rounded-lg px-1" />
              </div>
            </div>
          </div>
        </div>

        <div class="flex items-center justify-end gap-2 pt-1">
          <button type="button" @click="proposedResult = null" class="px-3.5 py-2 rounded-xl bg-gray-800 text-xs text-gray-300">
            Verwerfen
          </button>
          <button
            type="button"
            @click="applyProposedActions"
            :disabled="isApplying || !selectedProposedCount"
            class="px-5 py-2.5 rounded-xl bg-emerald-500 text-gray-950 text-xs font-black disabled:opacity-40"
          >
            {{ isApplying ? 'Speichere…' : `✅ ${selectedProposedCount} Aktion(en) übernehmen` }}
          </button>
        </div>
      </div>
    </div>

    <!-- Empty State -->
    <div v-if="!progressData.goals.length" class="bg-gray-900/50 border border-dashed border-gray-800 rounded-3xl p-8 text-center space-y-3">
      <div class="text-3xl">🎯</div>
      <h3 class="text-base font-bold text-white">Noch keine aktiven Ziele</h3>
      <p class="text-xs text-gray-400 max-w-md mx-auto">
        Sprich oben einfach deine persönlichen Ziele ein – z. B. „Ich möchte 3× pro Woche trainieren und 6 Stunden an meinem Projekt arbeiten“ – oder lege sie manuell an.
      </p>
    </div>

    <!-- Active Goals: Focus Balance + Deposit Cards -->
    <div v-else class="space-y-5">
      <!-- 30-Day Focus Balance + Gentle Impulse -->
      <div class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-5 space-y-3.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-sm font-bold text-white">30-Tage-Fokus-Balance</h2>
            <p class="text-[11px] text-gray-400">
              Worauf du in den letzten 30 Tagen eingezahlt hast
              <span v-if="hasOpenGymInFocus && includeOpenGymInFocus" class="text-gray-500">· openGym ausbalanciert</span>
            </p>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <button
              v-if="hasOpenGymInFocus"
              type="button"
              @click="includeOpenGymInFocus = !includeOpenGymInFocus"
              class="px-2.5 py-1.5 rounded-xl border text-[11px] font-semibold transition min-h-[34px]"
              :class="includeOpenGymInFocus ? 'bg-pink-500/15 border-pink-500/35 text-pink-200' : 'bg-gray-950 border-gray-800 text-gray-400 hover:text-gray-200'"
              title="Automatische openGym-Workouts in der Balance ein- oder ausblenden"
            >
              🏋️ {{ includeOpenGymInFocus ? 'openGym an' : 'ohne openGym' }}
            </button>
            <div class="inline-flex rounded-xl bg-gray-950 border border-gray-800 p-1 text-[11px] font-semibold">
              <button
                @click="focusMode = 'points'"
                :class="focusMode === 'points' ? 'bg-gray-800 text-white' : 'text-gray-400 hover:text-gray-200'"
                class="px-2.5 py-1.5 rounded-lg transition min-h-[32px]"
              >
                Fokus (S/M/L)
              </button>
              <button
                @click="focusMode = 'days'"
                :class="focusMode === 'days' ? 'bg-gray-800 text-white' : 'text-gray-400 hover:text-gray-200'"
                class="px-2.5 py-1.5 rounded-lg transition min-h-[32px]"
              >
                Aktive Tage
              </button>
            </div>
          </div>
        </div>

        <div v-if="displayedFocus30d.length" class="space-y-2.5">
          <div class="h-3.5 w-full rounded-full bg-gray-950 overflow-hidden flex gap-0.5 p-0.5 border border-gray-800/80">
            <div
              v-for="item in displayedFocus30d"
              :key="item.goal_id"
              class="h-full rounded-full transition-all duration-300"
              :style="{
                width: (focusMode === 'points' ? item.share_pct : item.days_share_pct) + '%',
                backgroundColor: item.color || '#38bdf8',
              }"
              :title="`${item.title}: ${focusMode === 'points' ? item.share_pct + '%' : item.active_days_30d + ' Tage'}`"
            />
          </div>
          <div class="flex flex-wrap gap-2">
            <span
              v-for="item in displayedFocus30d"
              :key="item.goal_id"
              class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-gray-950/90 border border-gray-800 text-[11px] text-gray-300"
            >
              <span class="w-2 h-2 rounded-full shrink-0" :style="{ backgroundColor: item.color || '#38bdf8' }"></span>
              <span>{{ item.emoji }} {{ item.title }}</span>
              <span class="font-mono text-gray-400">
                {{ focusMode === 'points' ? `${item.share_pct}%` : `${item.active_days_30d}T` }}
              </span>
            </span>
          </div>
        </div>
        <p v-else class="text-xs text-gray-500">
          Noch keine Einzahlungen in den letzten 30 Tagen – tippe unten auf + S, + M oder + L.
        </p>

        <div
          v-if="progressData.gentle_impulse"
          class="rounded-2xl bg-sky-500/10 border border-sky-500/20 px-3.5 py-2.5 text-xs text-sky-200 flex items-start gap-2"
        >
          <span class="shrink-0">💡</span>
          <span>{{ progressData.gentle_impulse }}</span>
        </div>
      </div>

      <!-- Deposit Goal Cards -->
      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div
          v-for="g in progressData.goals"
          :key="g.goal_id"
          class="bg-gray-900 border border-gray-800 rounded-3xl p-4 sm:p-5 space-y-4 flex flex-col justify-between"
        >
          <div class="space-y-3.5">
            <!-- Header -->
            <div class="flex items-start justify-between gap-2">
              <div class="flex items-center gap-2.5 min-w-0">
                <span class="text-2xl shrink-0">{{ g.emoji }}</span>
                <div class="min-w-0">
                  <h3 class="text-base font-bold text-white truncate">{{ g.title }}</h3>
                  <span class="text-[11px] text-gray-500 uppercase tracking-wider">{{ g.category }}</span>
                </div>
              </div>
              <div class="flex items-center gap-1.5 shrink-0">
                <span
                  class="text-[11px] font-semibold px-2.5 py-1 rounded-full border"
                  :class="momentumClass(g.momentum_state)"
                >
                  {{ g.momentum_label }}
                </span>
                <button
                  @click="openEdit(g)"
                  class="w-9 h-9 rounded-xl bg-gray-800/80 hover:bg-gray-800 text-gray-300 flex items-center justify-center text-sm"
                  title="Ziel bearbeiten"
                >
                  ✎
                </button>
              </div>
            </div>

            <!-- Deposit Totals -->
            <div class="flex items-baseline justify-between gap-2">
              <div class="flex items-baseline gap-2">
                <span class="text-xl font-black font-mono text-white">{{ g.total_deposits || 0 }}×</span>
                <span class="text-xs text-gray-400">eingezahlt</span>
              </div>
              <div class="text-[11px] font-mono text-gray-400">
                <span v-if="depositFeedback[g.goal_id]" class="text-emerald-400 font-bold mr-2">{{ depositFeedback[g.goal_id] }}</span>
                {{ g.deposits_30d || 0 }}× in 30T · ~{{ g.hours_30d || 0 }}h
              </div>
            </div>

            <!-- 8-Week Heatmap -->
            <div v-if="g.heatmap_8w?.length" class="flex items-center justify-between gap-3 bg-gray-950/60 border border-gray-800/70 rounded-2xl p-3">
              <div class="flex gap-1.5">
                <div v-for="(week, wi) in g.heatmap_8w" :key="wi" class="flex flex-col gap-1">
                  <div
                    v-for="cell in week"
                    :key="cell.date"
                    class="w-3 h-3 sm:w-3.5 sm:h-3.5 rounded-[3px] transition-colors"
                    :style="cellStyle(cell, g.color)"
                    :title="`${cell.date}${cell.tier ? ' · ' + cell.tier : ''}`"
                  />
                </div>
              </div>
              <div class="text-right text-[10px] text-gray-500 space-y-0.5 shrink-0">
                <div>8 Wochen</div>
                <div v-if="g.last_activity_date" class="font-mono text-gray-400">
                  zuletzt {{ formatNoteDate(g.last_activity_date) }}
                </div>
                <div v-else class="text-gray-600">noch ruhig</div>
              </div>
            </div>

            <!-- Recent Diary Notes -->
            <div v-if="g.recent_notes?.length" class="space-y-1.5">
              <div
                v-for="(n, idx) in g.recent_notes"
                :key="idx"
                class="flex items-center gap-2 text-xs text-gray-300 bg-gray-950/40 rounded-xl px-2.5 py-1.5"
              >
                <span class="font-mono text-[10px] text-gray-500 shrink-0">{{ formatNoteDate(n.date) }}</span>
                <span class="text-[10px] font-bold px-1.5 py-0.5 rounded bg-gray-800 text-gray-300 shrink-0">{{ n.tier }}</span>
                <span class="truncate">{{ n.note }}</span>
              </div>
            </div>
          </div>

          <!-- 1-Tap S / M / L Deposit Buttons -->
          <div class="grid grid-cols-3 gap-2 pt-1">
            <button
              v-for="opt in [
                { tier: 'S', sub: '~25m' },
                { tier: 'M', sub: '~1-2h' },
                { tier: 'L', sub: '~3h+' },
              ]"
              :key="opt.tier"
              @click="quickDeposit(g, opt.tier)"
              :disabled="depositingKey === `${g.goal_id}:${opt.tier}`"
              class="min-h-[44px] rounded-2xl bg-gray-950 hover:bg-gray-800 active:scale-[0.98] border border-gray-800 hover:border-gray-700 px-2 py-2 flex flex-col items-center justify-center transition disabled:opacity-50"
            >
              <span class="text-xs font-bold text-white">+ {{ opt.tier }}</span>
              <span class="text-[10px] text-gray-500">{{ opt.sub }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Archived Goals Section -->
    <div v-if="archivedGoals.length" class="space-y-3 pt-2">
      <button
        type="button"
        @click="showArchived = !showArchived"
        class="text-xs font-semibold text-gray-400 hover:text-white flex items-center gap-1.5"
      >
        <span>{{ showArchived ? '▾' : '▸' }}</span>
        <span>📦 Archivierte Ziele ({{ archivedGoals.length }})</span>
      </button>

      <div v-if="showArchived" class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div
          v-for="ag in archivedGoals"
          :key="ag.goal_id"
          class="bg-gray-900/50 border border-gray-800 rounded-2xl p-4 flex items-center justify-between gap-3"
        >
          <div class="min-w-0">
            <span class="text-sm font-bold text-gray-300 block truncate">{{ ag.emoji }} {{ ag.title }}</span>
            <span class="text-[11px] font-mono text-gray-500">{{ ag.target_per_week }} {{ ag.kind === 'hours' ? 'h' : '×' }}/Woche • {{ ag.category }}</span>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <button @click="restoreGoal(ag.goal_id)" class="px-3 py-1.5 rounded-xl bg-indigo-500/15 border border-indigo-500/30 text-indigo-300 text-xs font-semibold">
              ♻️ Reaktivieren
            </button>
            <button @click="deleteGoalPermanently(ag.goal_id, ag.title)" class="px-2.5 py-1.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-400 text-xs">
              🗑️
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Manual Create/Edit Sheet -->
    <div v-if="showSheet" class="fixed inset-0 bg-black/75 backdrop-blur-sm z-50 flex items-end sm:items-center justify-center p-0 sm:p-4 sheet-fade" @click.self="showSheet = false">
      <div class="bg-gray-900 border border-white/10 w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-5 sm:p-6 pb-sheet-safe space-y-4 max-h-[90vh] overflow-y-auto overscroll-contain sheet-up">
        <div class="sheet-handle sm:hidden"></div>
        <div class="flex items-center justify-between">
          <h2 class="text-lg font-extrabold text-white">{{ editingGoalId ? 'Ziel bearbeiten' : 'Neues Ziel' }}</h2>
          <button @click="showSheet = false" class="w-10 h-10 rounded-xl bg-gray-800 text-gray-300 text-base">✕</button>
        </div>

        <div class="grid grid-cols-4 gap-3">
          <div>
            <label class="text-[11px] text-gray-400 block mb-1">Emoji</label>
            <input v-model="form.emoji" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-center text-lg" />
          </div>
          <div class="col-span-3">
            <label class="text-[11px] text-gray-400 block mb-1">Titel</label>
            <input v-model="form.title" placeholder="z. B. Gym & Kraftsport" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-sm text-white" />
          </div>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="text-[11px] text-gray-400 block mb-1">Messart</label>
            <select v-model="form.kind" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-sm text-white">
              <option value="hours">Stunden / Woche</option>
              <option value="count">Anzahl / Woche (×)</option>
            </select>
          </div>
          <div>
            <label class="text-[11px] text-gray-400 block mb-1">Richtwert / Woche (optional)</label>
            <input type="number" step="0.5" min="0.5" v-model.number="form.target_per_week" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-sm text-white" />
          </div>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="text-[11px] text-gray-400 block mb-1">Kategorie</label>
            <select v-model="form.category" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-sm text-white">
              <option v-for="c in categories" :key="c">{{ c }}</option>
            </select>
          </div>
          <div>
            <label class="text-[11px] text-gray-400 block mb-1">Farbe</label>
            <input type="color" v-model="form.color" class="w-full h-10 bg-gray-950 border border-gray-800 rounded-xl px-1 py-1" />
          </div>
        </div>

        <div>
          <label class="text-[11px] text-gray-400 block mb-1">Deadline (optional)</label>
          <input type="date" v-model="form.deadline" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-xs text-white" />
        </div>

        <div>
          <label class="text-[11px] text-gray-400 block mb-1">Stichwörter für die KI (kommagetrennt)</label>
          <input v-model="form.aliasesText" placeholder="gym, training, workout" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-xs text-white" />
        </div>

        <div class="flex items-center justify-between pt-2 border-t border-gray-800">
          <div v-if="editingGoalId" class="flex items-center gap-3">
            <button @click="archiveGoal" class="text-xs text-amber-400 hover:underline">Archivieren</button>
            <button @click="deleteGoalPermanently(editingGoalId, form.title)" class="text-xs text-rose-400 hover:underline">Löschen</button>
          </div>
          <span v-else></span>
          <button @click="saveGoal" class="px-5 py-2.5 rounded-2xl bg-sky-500 text-white text-xs font-bold min-h-[44px]">Speichern</button>
        </div>
      </div>
    </div>
  </div>
</template>
