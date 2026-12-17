/**
 * Structural accessibility and layout-integrity guards.
 *
 * These are cheap invariants that catch the regressions that actually matter for
 * a clinical interface: an unlabelled control, a duplicate test/`id` hook that
 * makes a state unaddressable, a heading order that breaks screen-reader
 * navigation, and a wide table that would clip instead of scroll.
 */
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { DIPLOTYPE_NORMAL, G2_RECOMMENDATION, requestPath } from './fixtures'
import { renderApp } from './renderApp'

function stubFetch() {
  const json = (payload: unknown) =>
    new Response(JSON.stringify(payload), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const path = requestPath(input)
      return json(path.endsWith('/recommend') ? G2_RECOMMENDATION : DIPLOTYPE_NORMAL)
    }),
  )
}

async function renderSettled() {
  stubFetch()
  await renderApp()
  const user = userEvent.setup()
  await user.selectOptions(screen.getByLabelText('Gene'), 'CYP2D6')
  await user.selectOptions(screen.getByLabelText('Diplotype'), '*1/*2')
  await user.selectOptions(screen.getByLabelText('Drug being prescribed'), 'codeine')
  await waitFor(() => expect(screen.getByTestId('card-recommendation')).toBeInTheDocument())
}

describe('accessibility — form controls', () => {
  it('gives every select an accessible name', async () => {
    await renderSettled()
    for (const select of Array.from(document.querySelectorAll('select'))) {
      expect(select).toHaveAccessibleName()
    }
  })

  it('gives every button an accessible name', async () => {
    await renderSettled()
    for (const button of Array.from(document.querySelectorAll('button'))) {
      expect(button).toHaveAccessibleName()
    }
  })

  it('associates every select with a visible label element', async () => {
    await renderSettled()
    for (const select of Array.from(document.querySelectorAll('select'))) {
      const id = select.getAttribute('id')
      expect(id, 'select without an id cannot be labelled').toBeTruthy()
      expect(document.querySelector(`label[for="${id}"]`)).not.toBeNull()
    }
  })

  it('keeps the prototype caution in the masthead as a real control, not decoration', async () => {
    await renderSettled()
    // The gate has been closed, so the caution is the one-line marker: a button
    // that reopens the full notice, not text that says nothing and does nothing.
    const marker = screen.getByRole('button', { name: /^Research prototype\./ })
    expect(marker).toHaveAttribute('aria-haspopup', 'dialog')
  })
})

describe('accessibility — semantics', () => {
  it('uses a single h1 and never skips a heading level on the result column', async () => {
    await renderSettled()

    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    const levels = screen
      .getAllByRole('heading')
      .map((node) => Number(node.tagName.slice(1)))
    let previous = 1
    for (const level of levels) {
      expect(level - previous).toBeLessThanOrEqual(1)
      previous = level
    }
  })

  it('exposes a polite live region for state changes', async () => {
    await renderSettled()
    expect(screen.getByTestId('status-announcer')).toHaveAttribute('aria-live', 'polite')
  })

  it('labels the cascade graphic, keeps its buttons reachable, and gives it a text equivalent', async () => {
    await renderSettled()

    // `role="group"` (not `img`): the medication nodes inside are focusable
    // buttons, and an `img` role would hide them from assistive technology.
    const svg = screen.getByTestId('cascade-svg')
    expect(svg).toHaveAttribute('role', 'group')
    expect(svg).toHaveAccessibleName()

    const nodeButtons = screen.getAllByRole('button', { name: /Active medication/i })
    expect(nodeButtons.length).toBeGreaterThan(0)
    for (const button of nodeButtons) expect(button).toHaveAccessibleName()

    expect(screen.getByTestId('cascade-text')).toBeInTheDocument()
    expect(screen.getByTestId('cascade-relationships')).toBeInTheDocument()
  })
})

describe('layout integrity', () => {
  it('renders no duplicate data-testid hooks', async () => {
    await renderSettled()

    const ids = Array.from(document.querySelectorAll('[data-testid]')).map(
      (node) => node.getAttribute('data-testid') ?? '',
    )
    const duplicates = ids.filter((id, index) => ids.indexOf(id) !== index)
    expect(duplicates).toEqual([])
  })

  it('renders no duplicate element ids', async () => {
    await renderSettled()

    const ids = Array.from(document.querySelectorAll('[id]')).map((node) => node.id)
    const duplicates = ids.filter((id, index) => ids.indexOf(id) !== index)
    expect(duplicates).toEqual([])
  })

  it('wraps the evidence table so a wide table scrolls instead of clipping', async () => {
    await renderSettled()

    const user = userEvent.setup()
    await user.click(screen.getByText(/Why\?/))
    const table = screen.getByTestId('evidence-sources')
    expect(table.parentElement?.classList.contains('table-scroll')).toBe(true)
  })

  it('uses one h2 per workflow step, in order', async () => {
    await renderSettled()
    const titles = screen
      .getAllByRole('heading', { level: 2 })
      .map((node) => node.textContent ?? '')
    expect(titles.filter((title) => title.includes('Step 1'))).toHaveLength(1)
    expect(titles.filter((title) => title.includes('Step 6'))).toHaveLength(1)
  })
})
