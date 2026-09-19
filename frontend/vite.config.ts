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
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/tests/**/*.test.{ts,tsx}'],
    restoreMocks: true,
    clearMocks: true,
  },
})
