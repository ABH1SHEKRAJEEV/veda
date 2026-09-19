import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// Vitest runs with `globals: false`, so React Testing Library's automatic
// cleanup hook cannot register itself. Without this, each test's rendered tree
// leaks into the next one and `getBy*` queries match elements from earlier
// tests.
afterEach(() => {
  cleanup()
})
