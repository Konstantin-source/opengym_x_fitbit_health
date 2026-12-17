<script setup>
import Navbar from './components/Navbar.vue'
import { useTheme } from './composables/useTheme'

useTheme()
</script>

<template>
  <div
    class="min-h-[100dvh] flex flex-col font-sans relative transition-colors duration-200"
    :style="{ backgroundColor: 'var(--pj-bg)', color: 'var(--pj-text)' }"
  >
    <!-- Subtle ambient top aura (theme-aware) -->
    <div
      class="pointer-events-none fixed inset-x-0 top-0 h-80 z-0"
      :style="{ backgroundImage: 'var(--pj-aura)' }"
    ></div>

    <Navbar />
    <main class="relative z-10 flex-1 max-w-6xl w-full mx-auto px-3.5 sm:px-6 pt-4 sm:pt-6 pb-28 md:pb-12">
      <router-view />
    </main>
  </div>
</template>
