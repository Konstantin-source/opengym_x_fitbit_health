<script setup>
import { ref, computed, onMounted } from 'vue'
import SocialNetworkGraph from '../components/SocialNetworkGraph.vue'

const people = ref([])
const networkLinks = ref([])
const viewMode = ref('network') // 'network' | 'list'
const selectedPerson = ref(null)
const timeline = ref(null)
const showAddSheet = ref(false)
const mergeTargetId = ref('')
const connectTargetId = ref('')
const connectContext = ref('')

const circleColors = {
  'Partner·in': '#f472b6',
  'Enge Freunde': '#38bdf8',
  'Familie': '#fb7185',
  'Freunde': '#10b981',
  'Kolleg·innen': '#94a3b8',
}

const newPerson = ref({ name: '', circle: 'Freunde', reconnect_every_days: 21, notes: '' })
const editForm = ref({ name: '', circle: 'Freunde', color: '#10b981', reconnect_every_days: null, notes: '', aliasesText: '' })

const circles = ['Partner·in', 'Enge Freunde', 'Familie', 'Freunde', 'Kolleg·innen']

async function loadPeople() {
  const res = await fetch('/api/people/network')
  if (res.ok) {
    const data = await res.json()
    people.value = data.nodes || []
    networkLinks.value = data.links || []
  }
}

const overduePeople = computed(() => people.value.filter((p) => p.overdue_reconnect))

const selectedPersonConnections = computed(() => {
  if (!selectedPerson.value) return []
  const pid = selectedPerson.value.id
  const peopleById = Object.fromEntries(people.value.map((p) => [p.id, p]))
  return networkLinks.value
    .filter((l) => l.source === pid || l.target === pid)
    .map((l) => {
      const otherId = l.source === pid ? l.target : l.source
      const other = peopleById[otherId]
      return {
        otherId,
        name: other?.name || 'Unbekannt',
        color: other?.color || '#a78bfa',
        contexts: l.contexts || [],
        shared_occasions: l.shared_occasions || 0,
        shared_wins: l.shared_wins || 0,
      }
    })
})

async function addManualConnection() {
  if (!selectedPerson.value || !connectTargetId.value) return
  const res = await fetch('/api/people/connections', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      person_a_id: selectedPerson.value.id,
      person_b_id: Number(connectTargetId.value),
      context: connectContext.value.trim(),
    }),
  })
  if (res.ok) {
    connectTargetId.value = ''
    connectContext.value = ''
    await loadPeople()
  }
}

async function removeConnection(otherId) {
  if (!selectedPerson.value) return
  const res = await fetch(`/api/people/connections?person_a_id=${selectedPerson.value.id}&person_b_id=${otherId}`, {
    method: 'DELETE',
  })
  if (res.ok) {
    await loadPeople()
  }
}

function peopleByCircle(circle) {
  return people.value.filter((p) => p.circle === circle)
}

async function openPerson(p) {
  selectedPerson.value = p
  mergeTargetId.value = ''
  editForm.value = {
    name: p.name,
    circle: p.circle,
    color: p.color || circleColors[p.circle] || '#10b981',
    reconnect_every_days: p.reconnect_every_days,
    notes: p.notes || '',
    aliasesText: (p.aliases || []).join(', '),
  }
  const res = await fetch(`/api/people/${p.id}/timeline`)
  if (res.ok) timeline.value = await res.json()
}

async function savePersonEdit() {
  if (!selectedPerson.value || !editForm.value.name.trim()) return
  const res = await fetch(`/api/people/${selectedPerson.value.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: editForm.value.name.trim(),
      circle: editForm.value.circle,
      color: editForm.value.color || selectedPerson.value.color,
      reconnect_every_days: editForm.value.reconnect_every_days ? Number(editForm.value.reconnect_every_days) : null,
      notes: editForm.value.notes,
      aliases: editForm.value.aliasesText.split(',').map((s) => s.trim()).filter(Boolean),
    }),
  })
  if (res.ok) {
    selectedPerson.value = null
    await loadPeople()
  }
}

async function createPerson() {
  if (!newPerson.value.name.trim()) return
  const res = await fetch('/api/people', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: newPerson.value.name.trim(),
      circle: newPerson.value.circle,
      color: circleColors[newPerson.value.circle] || '#10b981',
      reconnect_every_days: newPerson.value.reconnect_every_days ? Number(newPerson.value.reconnect_every_days) : null,
      notes: newPerson.value.notes,
    }),
  })
  if (res.ok) {
    showAddSheet.value = false
    newPerson.value = { name: '', circle: 'Freunde', reconnect_every_days: 21, notes: '' }
    await loadPeople()
  }
}

async function mergeSelectedPerson() {
  if (!selectedPerson.value || !mergeTargetId.value) return
  if (!confirm(`"${selectedPerson.value.name}" wirklich mit der gewählten Person zusammenführen?`)) return
  const res = await fetch('/api/people/merge', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      source_id: selectedPerson.value.id,
      target_id: Number(mergeTargetId.value),
    }),
  })
  if (res.ok) {
    selectedPerson.value = null
    await loadPeople()
  }
}

async function deleteSelectedPerson() {
  if (!selectedPerson.value) return
  if (!confirm(`"${selectedPerson.value.name}" wirklich löschen?`)) return
  const res = await fetch(`/api/people/${selectedPerson.value.id}`, { method: 'DELETE' })
  if (res.ok) {
    selectedPerson.value = null
    await loadPeople()
  }
}

onMounted(loadPeople)
</script>

<template>
  <div class="space-y-5">
    <!-- Header -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <h1 class="text-2xl font-black text-white tracking-tight">Menschen</h1>
        <p class="text-xs text-gray-400">Dein soziales Netzwerk, gemeinsame Momente & Reconnect-Radar</p>
      </div>

      <div class="flex items-center justify-between sm:justify-end gap-2 w-full sm:w-auto">
        <div class="inline-flex rounded-xl bg-gray-900 p-1 border border-gray-800 text-xs">
          <button
            type="button"
            @click="viewMode = 'network'"
            class="px-3 py-2 rounded-lg font-semibold transition"
            :class="viewMode === 'network' ? 'bg-pink-500/20 text-pink-300' : 'text-gray-400 hover:text-white'"
          >
            🕸️ Netzwerk
          </button>
          <button
            type="button"
            @click="viewMode = 'list'"
            class="px-3 py-2 rounded-lg font-semibold transition"
            :class="viewMode === 'list' ? 'bg-pink-500/20 text-pink-300' : 'text-gray-400 hover:text-white'"
          >
            📋 Liste
          </button>
        </div>

        <button @click="showAddSheet = true" class="px-4 py-2.5 rounded-2xl bg-pink-500 text-white text-xs font-bold min-h-[44px] shrink-0">
          + Person
        </button>
      </div>
    </div>

    <!-- Reconnect Radar -->
    <div v-if="overduePeople.length" class="bg-amber-500/10 border border-amber-500/30 rounded-3xl p-4 space-y-2.5">
      <h2 class="text-xs font-bold uppercase tracking-wider text-amber-300">🤝 Reconnect-Radar ({{ overduePeople.length }})</h2>
      <div class="flex items-center gap-2 overflow-x-auto no-scrollbar sm:flex-wrap pb-0.5">
        <button
          v-for="p in overduePeople"
          :key="p.id"
          @click="openPerson(p)"
          class="px-3 py-2 rounded-2xl bg-gray-950/80 border border-amber-500/25 flex items-center gap-2.5 text-left hover:border-amber-400/60 transition shrink-0"
        >
          <span class="w-7 h-7 rounded-full flex items-center justify-center font-bold text-gray-950 text-[11px] shrink-0" :style="{ backgroundColor: p.color }">
            {{ p.name.slice(0, 2).toUpperCase() }}
          </span>
          <div class="text-xs leading-tight">
            <span class="font-bold text-white block">{{ p.name }}</span>
            <span class="text-[10px] text-amber-200/90">
              {{ p.days_since !== null ? `Vor ${p.days_since} Tagen` : 'Noch kein Kontakt' }}
            </span>
          </div>
        </button>
      </div>
    </div>

    <!-- NETWORK GRAPH VIEW -->
    <SocialNetworkGraph
      v-if="viewMode === 'network'"
      :nodes="people"
      :links="networkLinks"
      @select-person="openPerson"
    />

    <!-- LIST VIEW (Fallback / Alternative) -->
    <div v-else class="space-y-6">
      <div v-if="!people.length" class="bg-gray-900/50 border border-dashed border-gray-800 rounded-3xl p-8 text-center space-y-2">
        <div class="text-3xl">👥</div>
        <p class="text-sm font-bold text-white">Noch keine Personen angelegt</p>
        <p class="text-xs text-gray-400">Füge Personen hinzu oder erwähne sie beim Einsprechen deiner Tage.</p>
      </div>

      <div v-for="circle in circles" :key="circle" class="space-y-2.5">
        <template v-if="peopleByCircle(circle).length">
          <h2 class="text-xs font-bold uppercase tracking-wider text-gray-400 px-1">{{ circle }}</h2>
          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            <button
              v-for="p in peopleByCircle(circle)"
              :key="p.id"
              @click="openPerson(p)"
              class="bg-gray-900 border border-gray-800 hover:border-gray-700 rounded-2xl p-4 flex items-center gap-3.5 text-left transition"
            >
              <span class="w-11 h-11 rounded-full flex items-center justify-center font-black text-gray-950 text-sm shrink-0" :style="{ backgroundColor: p.color }">
                {{ p.name.slice(0, 2).toUpperCase() }}
              </span>
              <div class="min-w-0 flex-1">
                <div class="flex items-center justify-between gap-2">
                  <span class="font-bold text-sm text-white truncate">{{ p.name }}</span>
                  <span class="text-[11px] font-mono text-gray-400 shrink-0">{{ p.month_count }}×/Monat</span>
                </div>
                <p class="text-xs text-gray-400 truncate mt-0.5">
                  {{ p.days_since !== null ? `Vor ${p.days_since} Tagen` : 'Noch kein Eintrag' }}
                  <span v-if="p.last_summary"> • {{ p.last_summary }}</span>
                </p>
              </div>
            </button>
          </div>
        </template>
      </div>
    </div>

    <!-- Person Detail Sheet -->
    <div v-if="selectedPerson" class="fixed inset-0 bg-black/75 backdrop-blur-sm z-50 flex items-end md:items-stretch md:justify-end sheet-fade" @click.self="selectedPerson = null">
      <div class="bg-gray-900 border-t md:border-t-0 md:border-l border-white/10 w-full md:max-w-lg rounded-t-3xl md:rounded-none p-5 sm:p-6 pb-sheet-safe max-h-[88vh] md:max-h-full overflow-y-auto overscroll-contain space-y-5 sheet-up">
        <div class="sheet-handle md:hidden"></div>
        <div class="flex items-center justify-between border-b border-gray-800 pb-3">
          <div class="flex items-center gap-3">
            <span class="w-10 h-10 rounded-full flex items-center justify-center font-black text-gray-950" :style="{ backgroundColor: editForm.color }">
              {{ selectedPerson.name.slice(0, 2).toUpperCase() }}
            </span>
            <div>
              <h2 class="text-lg font-extrabold text-white">{{ selectedPerson.name }}</h2>
              <span class="text-xs text-gray-400">{{ selectedPerson.circle }}</span>
            </div>
          </div>
          <button @click="selectedPerson = null" class="w-10 h-10 rounded-xl bg-gray-800 text-gray-300">✕</button>
        </div>

        <!-- Edit Details -->
        <div class="space-y-3 bg-gray-950 p-4 rounded-2xl border border-gray-800 text-xs">
          <div class="grid grid-cols-4 gap-2">
            <div class="col-span-3">
              <label class="text-gray-400 block mb-1">Name</label>
              <input v-model="editForm.name" class="w-full bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-2 text-white" />
            </div>
            <div>
              <label class="text-gray-400 block mb-1">Farbe</label>
              <input type="color" v-model="editForm.color" class="w-full h-9 bg-gray-900 border border-gray-800 rounded-xl px-1 py-1" />
            </div>
          </div>

          <div class="grid grid-cols-2 gap-2">
            <div>
              <label class="text-gray-400 block mb-1">Kreis</label>
              <select v-model="editForm.circle" class="w-full bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-2 text-white">
                <option v-for="c in circles" :key="c">{{ c }}</option>
              </select>
            </div>
            <div>
              <label class="text-gray-400 block mb-1">Erinnern alle (Tage)</label>
              <input type="number" v-model="editForm.reconnect_every_days" placeholder="z. B. 21" class="w-full bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-2 text-white" />
            </div>
          </div>

          <div>
            <label class="text-gray-400 block mb-1">Spitznamen / Aliase (kommagetrennt)</label>
            <input v-model="editForm.aliasesText" placeholder="z. B. schatz, alex" class="w-full bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-2 text-white" />
          </div>

          <div>
            <label class="text-gray-400 block mb-1">Notizen (Dinge zum Merken)</label>
            <textarea v-model="editForm.notes" rows="2" class="w-full bg-gray-900 border border-gray-800 rounded-xl p-2.5 text-white"></textarea>
          </div>
          <div class="flex items-center justify-between pt-1">
            <button @click="deleteSelectedPerson" class="text-rose-400 hover:underline">Person löschen</button>
            <button @click="savePersonEdit" class="px-4 py-2 rounded-xl bg-pink-500 text-white font-bold">Speichern</button>
          </div>
        </div>

        <!-- Explicit Network Connections -->
        <div class="space-y-2.5 bg-gray-950/70 p-4 rounded-2xl border border-gray-800 text-xs">
          <h3 class="text-xs font-bold uppercase tracking-wider text-violet-300">🔗 Verbindungen im Netzwerk ({{ selectedPersonConnections.length }})</h3>
          <div v-if="!selectedPersonConnections.length" class="text-gray-500">
            Noch keine explizite Verbindung zu anderen Personen hinterlegt.
          </div>
          <div v-else class="space-y-1.5">
            <div
              v-for="conn in selectedPersonConnections"
              :key="conn.otherId"
              class="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-gray-900 border border-gray-800"
            >
              <div class="flex items-center gap-2 min-w-0">
                <span class="w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-black text-gray-950 shrink-0" :style="{ backgroundColor: conn.color }">
                  {{ conn.name.slice(0, 2).toUpperCase() }}
                </span>
                <div class="min-w-0">
                  <span class="font-bold text-white block truncate">{{ conn.name }}</span>
                  <span v-if="conn.contexts.length" class="text-[10px] text-violet-300 block truncate">{{ conn.contexts.join(' • ') }}</span>
                  <span v-else-if="conn.shared_wins" class="text-[10px] text-amber-300 block">🏆 {{ conn.shared_wins }} gemeinsame(r) Win(s)</span>
                </div>
              </div>
              <button
                v-if="conn.shared_occasions > 0"
                type="button"
                @click="removeConnection(conn.otherId)"
                class="w-8 h-8 rounded-lg bg-gray-950 text-gray-400 hover:text-rose-400 shrink-0"
                title="Verbindung entfernen"
              >✕</button>
            </div>
          </div>

          <div v-if="people.length > 1" class="pt-1 space-y-2">
            <div class="flex flex-col sm:flex-row gap-2">
              <select v-model="connectTargetId" class="flex-1 bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-2 text-gray-200 min-h-[38px]">
                <option value="">+ Person verbinden mit…</option>
                <option v-for="other in people.filter((x) => x.id !== selectedPerson.id)" :key="other.id" :value="other.id">
                  {{ other.name }}
                </option>
              </select>
              <input
                v-model="connectContext"
                placeholder="Kontext (optional)"
                class="flex-1 bg-gray-900 border border-gray-800 rounded-xl px-2.5 py-2 text-white min-h-[38px]"
              />
              <button
                type="button"
                @click="addManualConnection"
                :disabled="!connectTargetId"
                class="px-3.5 py-2 rounded-xl bg-violet-500/20 border border-violet-500/40 text-violet-200 font-bold disabled:opacity-40 min-h-[38px]"
              >
                Verbinden
              </button>
            </div>
          </div>
        </div>

        <!-- Timeline -->
        <div v-if="timeline" class="space-y-2.5">
          <h3 class="text-xs font-bold uppercase tracking-wider text-gray-400">Gemeinsame Momente ({{ timeline.interactions.length }})</h3>
          <div v-if="!timeline.interactions.length" class="text-xs text-gray-500">Noch keine Begegnungen geloggt.</div>
          <div v-for="i in timeline.interactions" :key="i.id" class="p-3 rounded-2xl bg-gray-950 border border-gray-800 text-xs space-y-1">
            <div class="flex justify-between text-gray-400 font-mono">
              <span>{{ i.entry_date }}</span>
              <span>{{ i.kind }}</span>
            </div>
            <p class="text-gray-200">{{ i.summary }}</p>
          </div>
        </div>

        <!-- Merge Duplicate -->
        <div v-if="people.length > 1" class="pt-3 border-t border-gray-800 flex items-center gap-2 text-xs">
          <select v-model="mergeTargetId" class="flex-1 bg-gray-950 border border-gray-800 rounded-xl px-2.5 py-2 text-gray-300">
            <option value="">Duplikat zusammenführen mit…</option>
            <option v-for="other in people.filter((x) => x.id !== selectedPerson.id)" :key="other.id" :value="other.id">
              {{ other.name }}
            </option>
          </select>
          <button @click="mergeSelectedPerson" :disabled="!mergeTargetId" class="px-3 py-2 rounded-xl bg-gray-800 text-gray-200 disabled:opacity-40">
            Merge
          </button>
        </div>
      </div>
    </div>

    <!-- Add Person Sheet -->
    <div v-if="showAddSheet" class="fixed inset-0 bg-black/75 backdrop-blur-sm z-50 flex items-end sm:items-center justify-center p-0 sm:p-4 sheet-fade" @click.self="showAddSheet = false">
      <div class="bg-gray-900 border border-white/10 w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-5 sm:p-6 pb-sheet-safe space-y-4 sheet-up overscroll-contain">
        <div class="sheet-handle sm:hidden"></div>
        <h2 class="text-lg font-extrabold text-white">Neue Person</h2>
        <input v-model="newPerson.name" placeholder="Name" class="w-full bg-gray-950 border border-gray-800 rounded-xl px-3 py-2.5 text-sm text-white" />
        <div class="grid grid-cols-2 gap-3">
          <select v-model="newPerson.circle" class="bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-sm text-white">
            <option v-for="c in circles" :key="c">{{ c }}</option>
          </select>
          <input type="number" v-model="newPerson.reconnect_every_days" placeholder="Erinnern alle X Tage" class="bg-gray-950 border border-gray-800 rounded-xl px-3 py-2 text-sm text-white" />
        </div>
        <textarea v-model="newPerson.notes" rows="2" placeholder="Notiz…" class="w-full bg-gray-950 border border-gray-800 rounded-xl p-3 text-sm text-white"></textarea>
        <div class="flex justify-end gap-2">
          <button @click="showAddSheet = false" class="px-4 py-2 rounded-xl bg-gray-800 text-xs">Abbrechen</button>
          <button @click="createPerson" class="px-5 py-2 rounded-xl bg-pink-500 text-white text-xs font-bold">Anlegen</button>
        </div>
      </div>
    </div>
  </div>
</template>
