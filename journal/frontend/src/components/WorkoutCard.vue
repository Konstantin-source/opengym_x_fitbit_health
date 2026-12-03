<script setup>
import { ref, computed } from 'vue'
import confetti from 'canvas-confetti'

const props = defineProps({
  workouts: { type: Array, default: () => [] },
  bodyweight: { type: Object, default: null },
  entryDate: { type: String, default: '' },
  existingWins: { type: Array, default: () => [] },
})

const emit = defineEmits(['win-pinned'])

const expandedIds = ref({})
const pinnedKeys = ref({})
const pinningKey = ref('')

const totalPrs = computed(() =>
  (props.workouts || []).reduce((acc, w) => acc + (w.prs?.length || 0), 0)
)

function toggleExpand(id) {
  expandedIds.value = { ...expandedIds.value, [id]: !expandedIds.value[id] }
}

function fmtNum(val, decimals = 0) {
  if (val === null || val === undefined) return '0'
  return Number(val).toLocaleString('de-DE', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })
}

function prWinTitle(pr, w) {
  const unit = w?.unit || 'kg'
  if (pr.weight && pr.reps) {
    return `PR: ${pr.exercise_name} ${fmtNum(pr.weight, Number.isInteger(pr.weight) ? 0 : 1)}${unit} × ${pr.reps}`
  }
  if (pr.weight) {
    return `PR: ${pr.exercise_name} ${fmtNum(pr.weight, 1)}${unit}`
  }
  return `PR: ${pr.exercise_name}`
}

function prKey(w, pr) {
  return `${w.id}:${pr.exercise_id}:${prWinTitle(pr, w)}`
}

function isPinned(w, pr) {
  const key = prKey(w, pr)
  if (pinnedKeys.value[key]) return true
  const title = prWinTitle(pr, w)
  return (props.existingWins || []).some((win) => win.title === title)
}

async function pinPrWin(w, pr) {
  const key = prKey(w, pr)
  if (isPinned(w, pr) || pinningKey.value === key) return
  pinningKey.value = key
  try {
    const res = await fetch('/api/wins', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        win_date: props.entryDate || w.date,
        title: prWinTitle(pr, w),
        description: `Neue Bestleistung in '${w.name}' (openGym).`,
        category: 'Sport',
        size: 'medium',
        emoji: '🏆',
        color: 'amber',
        quote: pr.summary || '',
        source: 'opengym',
      }),
    })
    if (res.ok) {
      pinnedKeys.value = { ...pinnedKeys.value, [key]: true }
      confetti({ particleCount: 55, spread: 60, origin: { y: 0.7 } })
      emit('win-pinned')
    }
  } finally {
    pinningKey.value = ''
  }
}
</script>

<template>
  <div
    v-if="workouts.length || bodyweight"
    class="bg-orange-500/10 border border-orange-500/30 rounded-2xl p-4 space-y-3 text-left"
  >
    <!-- Header -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <span class="text-xs font-bold uppercase tracking-wider text-orange-300">
          🏋️ {{ workouts.length ? 'openGym Training' : 'openGym Körpergewicht' }}
        </span>
        <span
          v-if="totalPrs > 0"
          class="px-2 py-0.5 rounded-full bg-amber-400/20 border border-amber-400/40 text-[10px] font-bold text-amber-200"
        >
          🏆 {{ totalPrs }} {{ totalPrs === 1 ? 'PR' : 'PRs' }}
        </span>
      </div>

      <span
        v-if="bodyweight"
        class="px-2.5 py-1 rounded-xl bg-gray-950/80 border border-orange-500/25 text-[11px] font-mono text-gray-200 tabular-nums"
      >
        ⚖️ {{ fmtNum(bodyweight.weight, 1) }} {{ bodyweight.unit }}
        <span
          v-if="bodyweight.delta_vs_goal !== null && bodyweight.delta_vs_goal !== undefined"
          class="text-gray-400 ml-1"
        >
          ({{ bodyweight.delta_vs_goal > 0 ? '+' : '' }}{{ fmtNum(bodyweight.delta_vs_goal, 1) }} zum Ziel)
        </span>
      </span>
    </div>

    <!-- Each Workout -->
    <div
      v-for="w in workouts"
      :key="w.id"
      class="bg-gray-950/75 border border-white/10 rounded-xl p-3.5 space-y-2.5"
    >
      <div class="flex flex-wrap items-start justify-between gap-2">
        <div class="min-w-0">
          <h3 class="text-sm font-extrabold text-white truncate">{{ w.name }}</h3>
          <p class="text-[11px] text-gray-400 font-mono tabular-nums mt-0.5">
            <span v-if="w.start_time">{{ w.start_time }} Uhr</span>
            <span v-if="w.start_time && w.duration_min"> • </span>
            <span v-if="w.duration_min">{{ w.duration_min }} min</span>
            <span v-if="w.avg_rpe"> • Ø RPE {{ fmtNum(w.avg_rpe, 1) }}</span>
            <span v-else-if="w.avg_rir !== null && w.avg_rir !== undefined"> • Ø RIR {{ fmtNum(w.avg_rir, 1) }}</span>
          </p>
        </div>

        <div class="flex items-center gap-1.5 text-[11px] font-mono shrink-0 tabular-nums">
          <span class="px-2 py-1 rounded-lg bg-orange-500/15 text-orange-200 font-bold">
            {{ w.total_sets }} Sätze
          </span>
          <span v-if="w.total_volume > 0" class="px-2 py-1 rounded-lg bg-gray-900 border border-gray-800 text-gray-200 font-bold">
            {{ fmtNum(w.total_volume, 0) }} {{ w.unit }}
          </span>
        </div>
      </div>

      <!-- Muscle Pills -->
      <div v-if="w.muscles && Object.keys(w.muscles).length" class="flex flex-wrap gap-1.5">
        <span
          v-for="(cnt, muscle) in w.muscles"
          :key="muscle"
          class="px-2 py-0.5 rounded-lg bg-gray-900 border border-gray-800 text-[10px] font-semibold text-gray-300"
        >
          {{ muscle }} · {{ cnt }}
        </span>
      </div>

      <!-- Note -->
      <p v-if="w.note" class="text-xs text-gray-300 italic bg-gray-900/70 rounded-lg px-2.5 py-1.5 border border-gray-800/80">
        „{{ w.note }}“
      </p>

      <!-- PR Banner -->
      <div v-if="w.prs?.length" class="space-y-1.5 pt-1">
        <div
          v-for="pr in w.prs"
          :key="pr.exercise_id + pr.summary"
          class="p-2.5 rounded-xl bg-amber-400/10 border border-amber-400/35 flex items-center justify-between gap-2"
        >
          <div class="min-w-0 text-xs">
            <span class="font-bold text-amber-200 block truncate">🏆 {{ pr.exercise_name }}</span>
            <span class="text-[11px] text-amber-100/85 font-mono">{{ pr.summary }}</span>
          </div>
          <button
            type="button"
            @click="pinPrWin(w, pr)"
            :disabled="isPinned(w, pr) || pinningKey === prKey(w, pr)"
            class="px-2.5 py-1.5 rounded-lg text-[11px] font-bold shrink-0 min-h-[34px] transition"
            :class="isPinned(w, pr)
              ? 'bg-emerald-500/20 border border-emerald-500/35 text-emerald-200'
              : 'bg-amber-400 text-gray-950 hover:bg-amber-300 active:scale-95'"
          >
            {{ isPinned(w, pr) ? 'Angepinnt ✓' : (pinningKey === prKey(w, pr) ? '…' : '📌 Anpinnen') }}
          </button>
        </div>
      </div>

      <!-- Expandable Exercise Breakdown -->
      <div v-if="w.exercises?.length" class="pt-1 border-t border-white/5">
        <button
          type="button"
          @click="toggleExpand(w.id)"
          class="text-[11px] font-semibold text-orange-300 hover:text-orange-200 flex items-center gap-1 py-1"
        >
          <span>{{ expandedIds[w.id] ? '▾' : '▸' }}</span>
          <span>
            {{ expandedIds[w.id] ? 'Übungen ausblenden' : `Übungen & Sätze anzeigen (${w.exercises.length})` }}
          </span>
        </button>

        <div v-if="expandedIds[w.id]" class="mt-2 space-y-2">
          <div
            v-for="ex in w.exercises"
            :key="ex.id + ex.name"
            class="p-2.5 rounded-xl bg-gray-900/80 border border-gray-800/80 text-xs space-y-1"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="font-bold text-gray-100 truncate">
                <span v-if="ex.is_pr" class="mr-1" title="Bestleistung">🏆</span>{{ ex.name }}
              </span>
              <span v-if="ex.max_e1rm" class="text-[10px] font-mono text-gray-400 shrink-0 tabular-nums">
                e1RM {{ fmtNum(ex.max_e1rm, 1) }} {{ w.unit }}
              </span>
            </div>
            <div class="flex flex-wrap gap-1.5 text-[11px] font-mono text-gray-300">
              <span
                v-for="(s, sidx) in ex.sets"
                :key="sidx"
                class="px-2 py-0.5 rounded-md bg-gray-950 border border-gray-800"
              >
                {{ s.label }}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
