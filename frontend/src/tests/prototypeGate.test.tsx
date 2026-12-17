/**
 * Prototype gate tests.
 *
 * These render the real application and never close the gate through the shared
 * harness: the gate is the thing under test. It has to hold the page shut until
 * it is acknowledged, it has to be closeable without a mouse, and acknowledging
 * it has to be what makes the workflow usable.
 */
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../App'

beforeEach(() => {
  // The gate is a display concern: a request would mean the page ran before it
  // was acknowledged, so the transport is stubbed and asserted to stay silent.
  vi.stubGlobal('fetch', vi.fn())
})

afterEach(() => {
  vi.unstubAllGlobals()
})

const shell = () => screen.getByTestId('app-shell')
const closeButton = () => screen.getByRole('button', { name: 'Close notice' })
const continueButton = () => screen.getByTestId('prototype-gate-continue')
const marker = () => screen.getByRole('button', { name: /^Research prototype\./ })

describe('Prototype gate — open on load', () => {
  it('shows the full notice, word for word, before anything else', () => {
    render(<App />)

    // The em dash is escaped rather than typed, so this file introduces no new
    // occurrence of the character itself.
    const lead = 'Research prototype \u2014 not clinically validated.'
    const body =
      'VEDA demonstrates rule-based pharmacogenomic reasoning for a hackathon build. It is not a validated medical device, it is not for clinical use, and its output must not be used to make prescribing decisions.'
    const synthetic =
      'Every genotype and medication shown here is a synthetic test input selected from the reference tables. No real patient data is used at any point (PRIVACY.md).'

    const gate = screen.getByRole('dialog', { name: 'Prototype status' })
    expect(gate).toHaveAttribute('aria-modal', 'true')
    expect(gate).toHaveTextContent(lead)
    expect(gate).toHaveTextContent(body)
    expect(gate).toHaveTextContent(synthetic)
  })

  it('takes focus, so the gate is where a keyboard user already is', () => {
    render(<App />)
    expect(closeButton()).toHaveFocus()
  })

  it('keeps Tab inside itself instead of walking into the page behind it', async () => {
    render(<App />)
    const user = userEvent.setup()

    // Focus starts on the X; Tab reaches the labelled continue control, then
    // wraps back to the X instead of walking into the page underneath.
    await user.tab()
    expect(continueButton()).toHaveFocus()

    await user.tab()
    expect(closeButton()).toHaveFocus()

    await user.tab({ shift: true })
    expect(continueButton()).toHaveFocus()
  })

  it('holds the page out of reach: inert to the pointer, hidden from assistive tech', () => {
    render(<App />)

    expect(shell()).toHaveAttribute('inert')
    expect(shell()).toHaveAttribute('aria-hidden', 'true')
    // Which is what a role query sees: the workflow's controls are not there.
    expect(
      screen.queryByRole('button', { name: 'Expand clinical workspace' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: 'Prototype status' })).toBeInTheDocument()
  })

  it('sends no request while it is open', () => {
    render(<App />)
    expect(fetch).not.toHaveBeenCalled()
  })
})

describe('Prototype gate — closing it hands the page over', () => {
  it('closes on the X and leaves the workflow usable', async () => {
    render(<App />)
    const user = userEvent.setup()

    await user.click(closeButton())

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(shell()).not.toHaveAttribute('inert')
    expect(shell()).not.toHaveAttribute('aria-hidden')
    expect(screen.getByRole('button', { name: 'Expand clinical workspace' })).toBeInTheDocument()
    expect(screen.getByLabelText('Gene')).toBeInTheDocument()
    // Focus is handed to the workflow rather than dropped on `body`, so the next
    // Tab continues from the page the reader just unlocked.
    expect(screen.getByRole('main')).toHaveFocus()
  })

  it('closes from the labelled continue control', async () => {
    render(<App />)
    const user = userEvent.setup()

    await user.click(continueButton())

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(shell()).not.toHaveAttribute('inert')
    expect(screen.getByLabelText('Gene')).toBeInTheDocument()
  })

  it('closes on Escape too, because a dialog must close from the keyboard', async () => {
    render(<App />)
    const user = userEvent.setup()

    await user.keyboard('{Escape}')

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(shell()).not.toHaveAttribute('aria-hidden')
  })

  it('leaves the one-line caution in the masthead after closing', async () => {
    render(<App />)
    const user = userEvent.setup()

    await user.click(closeButton())

    expect(marker()).toHaveAttribute('aria-haspopup', 'dialog')
    expect(marker()).toHaveTextContent('Not clinically validated')
  })

  it('reopens from the caution and gates the page again', async () => {
    render(<App />)
    const user = userEvent.setup()

    await user.click(closeButton())
    await user.click(marker())

    expect(screen.getByRole('dialog', { name: 'Prototype status' })).toBeInTheDocument()
    expect(shell()).toHaveAttribute('aria-hidden', 'true')
    expect(closeButton()).toHaveFocus()
  })
})
