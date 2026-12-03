import { createRouter, createWebHistory } from 'vue-router'
import CaptureView from '../views/CaptureView.vue'
import CalendarView from '../views/CalendarView.vue'
import PinboardView from '../views/PinboardView.vue'
import GoalsView from '../views/GoalsView.vue'
import PeopleView from '../views/PeopleView.vue'
import ReviewView from '../views/ReviewView.vue'
import KanbanView from '../views/KanbanView.vue'

const routes = [
  { path: '/', name: 'Capture', component: CaptureView },
  { path: '/calendar', name: 'Calendar', component: CalendarView },
  { path: '/kanban', name: 'Kanban', component: KanbanView },
  { path: '/wins', name: 'Pinboard', component: PinboardView },
  { path: '/goals', name: 'Goals', component: GoalsView },
  { path: '/people', name: 'People', component: PeopleView },
  { path: '/review', name: 'Review', component: ReviewView },
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
})

export default router
