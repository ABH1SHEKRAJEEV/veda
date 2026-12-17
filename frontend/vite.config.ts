import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

// Vite + Vitest configuration for the VEDA frontend.
//
// The API base URL is NOT hardcoded here — it is read from the Vite env
// variable VITE_API_BASE_URL at build/runtime (see src/config/env.ts and
// frontend/.env.example). No secret belongs in this file (SECURITY.md).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Dev-mode integration: the backend owns `/api` on :8000, and this proxy
    // makes the browser reach it *through* the dev server, so the UI and the
    // API are one origin at http://localhost:5173. That is deliberate — CORS on
    // the backend stays disabled unless ALLOWED_ORIGIN names this origin
    // (SECURITY.md), so a same-origin proxy is what keeps `npm run dev` working
    // without loosening the API's CORS policy. The proxy target is the same
    // backend the unified single-origin run serves (see run.py).
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: false,
        configure(proxy) {
          // With no backend listening, every request logs a raw
          // `AggregateError [ECONNREFUSED]` stack — accurate but unreadable.
          // Say what it means once, then let the detail through as usual.
          let warned = false
          proxy.on('error', () => {
            if (warned) return
            warned = true
            console.error(
              '\n  ! /api proxy cannot reach the VEDA backend at http://localhost:8000.\n' +
                '    Start it with:  python run.py --dev   (from the repository root)\n' +
                '    or:             cd backend && python -m uvicorn app.main:app --port 8000\n',
            )
          })
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/tests/**/*.test.{ts,tsx}'],
    restoreMocks: true,
    clearMocks: true,
  },
})
