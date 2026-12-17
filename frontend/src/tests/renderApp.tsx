/**
 * Shared harness for the App-level tests.
 *
 * The application opens behind the prototype gate (`PrototypeNotice`), which
 * keeps the workflow unreachable until it is acknowledged. Every test that drives
 * the real tree therefore has to close the gate first, and doing it in one place
 * keeps each test reading as the interaction it is actually about.
 *
 * The gate's own behaviour (that it blocks the page, and how it closes) is tested
 * directly against `render(<App />)` in `prototypeGate.test.tsx`, with no helper
 * in between.
 */
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import App from '../App'

/** Renders the app, closes the prototype gate, and hands back the settled tree. */
export async function renderApp() {
  const utils = render(<App />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Close notice' }))
  return { ...utils, user }
}
