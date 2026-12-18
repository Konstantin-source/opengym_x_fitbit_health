import { createRouter, createWebHistory } from 'vue-router'
import CaptureView from '../views/CaptureView.vue'
import CalendarView from '../views/CalendarView.vue'
import PinboardView from '../views/PinboardView.vue'
import GoalsView from '../views/GoalsView.vue'
import PeopleView from '../views/PeopleView.vue'
import ReviewView from '../views/ReviewView.vue'
import KanbanView from '../views/KanbanView.vue'
import ChatView from '../views/ChatView.vue'
import VaultView from '../views/VaultView.vue'
import VisionBoardView from '../views/VisionBoardView.vue'
import NotesView from '../views/NotesView.vue'

const routes = [
  { path: '/', name: 'Capture', component: CaptureView },
  { path: '/calendar', name: 'Calendar', component: CalendarView },
  { path: '/kanban', name: 'Kanban', component: KanbanView },
  { path: '/notes', name: 'Notes', component: NotesView },
  { path: '/wins', name: 'Pinboard', component: PinboardView },
  { path: '/goals', name: 'Goals', component: GoalsView },
  { path: '/vision', name: 'VisionBoard', component: VisionBoardView },
  { path: '/people', name: 'People', component: PeopleView },
  { path: '/review', name: 'Review', component: ReviewView },
  { path: '/chat', name: 'Chat', component: ChatView },
  { path: '/vault', name: 'Vault', component: VaultView },
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
})

export default router
