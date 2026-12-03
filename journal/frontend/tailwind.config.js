/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{vue,js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        darkbg: '#0a0e17',
        cardbg: '#111827',
        borderbg: '#1f2937'
      }
    },
  },
  plugins: [],
}
