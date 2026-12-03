<script setup>
import Navbar from './components/Navbar.vue'
</script>

<template>
  <div class="min-h-[100dvh] bg-[#090d16] text-slate-100 flex flex-col font-sans relative">
    <!-- Subtle ambient top aura (matched to PulseGym) -->
    <div
      class="pointer-events-none fixed inset-x-0 top-0 h-80 bg-[radial-gradient(ellipse_at_top,_rgba(16,185,129,0.09),_rgba(6,182,212,0.04)_45%,_transparent_75%)] z-0"
    ></div>

    <Navbar />
    <main class="relative z-10 flex-1 max-w-6xl w-full mx-auto px-3.5 sm:px-6 pt-4 sm:pt-6 pb-28 md:pb-12">
      <router-view />
    </main>
  </div>
</template>
