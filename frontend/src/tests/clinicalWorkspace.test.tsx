/**
 * Clinical workspace (expanded mode) tests.
 *
 * These render the real application, so the expand/close interaction is checked
 * against the actual tree rather than a stand-in. The workspace is a layout mode
 * of one subtree, so the assertions are about structure and state, never about
 * pixel dimensions: entering or leaving may never recompute, reset or duplicate
 * anything.
 */
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { RecommendationResponse } from '../types/api'
import { DIPLOTYPE_NORMAL, G2_RECOMMENDATION, recommendationWith, requestPath } from './fixtures'
import { renderApp } from './renderApp'

/** The normal-band codeine row: what the API returns when nothing shifted the score. */
const UNADJUSTED: RecommendationResponse = recommendationWith({
  effective_phenotype: 'normal',
  effective_activity_score: 2,
  phenoconversion_applied: false,
  contributing_edges: [],
  recommendation: 'Use codeine label-recommended age- or weight-specific dosing.',
})

/** Same stubbed transport the App integration tests use. */
function stubFetch() {
  const calls: Array<{ path: string; body: Record<string, unknown> }> = []

  const impl = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const path = requestPath(input)
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {}
    calls.push({ path, body })

    const json = (payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })

    if (path.endsWith('/diplotype')) return json(DIPLOTYPE_NORMAL)

    const meds = Array.isArray(body.active_medications) ? (body.active_medications as string[]) : []
    return json(meds.includes('bupropion') ? G2_RECOMMENDATION : UNADJUSTED)
  }

  vi.stubGlobal('fetch', vi.fn(impl))
  return calls
}

async function completeSelection() {
  const user = userEvent.setup()
  await user.selectOptions(screen.getByLabelText('Gene'), 'CYP2D6')
  await user.selectOptions(screen.getByLabelText('Diplotype'), '*1/*2')
  await user.selectOptions(screen.getByLabelText('Drug being prescribed'), 'codeine')
  return user
}

const workspace = () => screen.getByTestId('clinical-workspace')

beforeEach(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Clinical workspace: expand control', () => {
  it('offers a named expand control in the normal layout', async () => {
    stubFetch()
    await renderApp()

    const toggle = screen.getByRole('button', { name: 'Expand clinical workspace' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    // It belongs to the right-hand workspace, not the selection column.
    expect(within(workspace()).getByTestId('workspace-toggle')).toBe(toggle)
  })

  it('places the control at the top of the workspace pane', async () => {
    stubFetch()
    await renderApp()

    // The bar is the pane's first child, so the control sits above Step 5,
    // at the pane's top-right, rather than floating mid-document.
    const first = workspace().firstElementChild
    expect(first).not.toBeNull()
    expect(within(first as HTMLElement).getByTestId('workspace-toggle')).toBeInTheDocument()
  })

  it('enters the expanded state when the control is activated', async () => {
    stubFetch()
    await renderApp()
    const user = userEvent.setup()

    await user.click(screen.getByTestId('workspace-toggle'))

    expect(workspace()).toHaveAttribute('data-expanded', 'true')
    // The action is replaced by its opposite, with a name that says so.
    const close = screen.getByRole('button', { name: 'Close expanded clinical workspace' })
    expect(close).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Clinical workspace')).toBeInTheDocument()
    // The same control is reused, so focus is never dropped on the transition.
    expect(screen.queryByRole('button', { name: 'Expand clinical workspace' })).not.toBeInTheDocument()
  })

  it('returns to the normal layout when the workspace is closed', async () => {
    stubFetch()
    await renderApp()
    const user = userEvent.setup()

    await user.click(screen.getByTestId('workspace-toggle'))
    await user.click(screen.getByRole('button', { name: 'Close expanded clinical workspace' }))

    expect(workspace()).toHaveAttribute('data-expanded', 'false')
    expect(screen.getByRole('button', { name: 'Expand clinical workspace' })).toBeInTheDocument()
    expect(screen.queryByText('Clinical workspace')).not.toBeInTheDocument()
  })

  it('closes on Escape', async () => {
    stubFetch()
    await renderApp()
    const user = userEvent.setup()

    await user.click(screen.getByTestId('workspace-toggle'))
    expect(workspace()).toHaveAttribute('data-expanded', 'true')

    await user.keyboard('{Escape}')
    expect(workspace()).toHaveAttribute('data-expanded', 'false')
  })
})

describe('Clinical workspace: content is one instance, not two', () => {
  it('renders the workspace under a single root in both modes', async () => {
    stubFetch()
    await renderApp()

    // Exactly one workspace root and one Step 5 comparison: the expanded view
    // repositions the pane rather than mounting a second copy beside it.
    expect(screen.getAllByTestId('clinical-workspace')).toHaveLength(1)
    expect(screen.getAllByTestId('phenotype-comparison')).toHaveLength(1)
    expect(screen.getAllByTestId('workspace-toggle')).toHaveLength(1)
  })

  it('keeps the no-second-copy guarantee after expanding', async () => {
    stubFetch()
    await renderApp()
    const user = userEvent.setup()

    await user.click(screen.getByTestId('workspace-toggle'))

    expect(screen.getAllByTestId('clinical-workspace')).toHaveLength(1)
    expect(screen.getAllByTestId('phenotype-comparison')).toHaveLength(1)
    expect(screen.getAllByTestId('workspace-toggle')).toHaveLength(1)
  })
})

describe('Clinical workspace: state survives the transition', () => {
  it('preserves the settled result and does not recompute on open or close', async () => {
    const calls = stubFetch()
    await renderApp()
    const user = await completeSelection()

    await waitFor(() => expect(screen.getByTestId('card-recommendation')).toBeInTheDocument())
    expect(screen.getByTestId('recommendation-text')).toHaveTextContent('Use codeine label-recommended')

    const before = calls.length

    await user.click(screen.getByTestId('workspace-toggle'))
    // Same answer, same pane: expanding is presentation, not a new query.
    expect(screen.getByTestId('recommendation-text')).toHaveTextContent('Use codeine label-recommended')
    expect(screen.getByTestId('compare-genetic-phenotype')).toHaveTextContent('Normal metabolizer')
    expect(screen.getByTestId('diplotype')).toHaveTextContent('*1/*2')

    await user.click(screen.getByRole('button', { name: 'Close expanded clinical workspace' }))
    expect(screen.getByTestId('recommendation-text')).toHaveTextContent('Use codeine label-recommended')
    expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('Normal metabolizer')

    // No request was issued by either transition.
    expect(calls).toHaveLength(before)
  })

  it('preserves the medication selection a reader made before expanding', async () => {
    stubFetch()
    await renderApp()
    const user = await completeSelection()

    await user.selectOptions(screen.getByLabelText('Add medication'), 'bupropion')
    await waitFor(() =>
      expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('Poor metabolizer'),
    )

    await user.click(screen.getByTestId('workspace-toggle'))
    expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('Poor metabolizer')
    expect(screen.getByTestId('phenoconversion-change-badge')).toHaveTextContent('Changed by medications')

    await user.click(screen.getByRole('button', { name: 'Close expanded clinical workspace' }))
    expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('Poor metabolizer')
    expect(screen.getByTestId('recommendation-text')).toHaveTextContent('Avoid codeine use')
  })
})

describe('Clinical workspace: the prototype caution stays reachable', () => {
  it('keeps the caution one line in the masthead, one click from its full wording', async () => {
    stubFetch()
    const { user } = await renderApp()

    // The wording is asserted verbatim so a future layout change cannot quietly
    // reword the caution. The em dash is escaped rather than typed, so this file
    // introduces no new occurrence of the character itself.
    const lead = 'Research prototype \u2014 not clinically validated.'
    const body =
      'VEDA demonstrates rule-based pharmacogenomic reasoning for a hackathon build. It is not a validated medical device, it is not for clinical use, and its output must not be used to make prescribing decisions.'
    const synthetic =
      'Every genotype and medication shown here is a synthetic test input selected from the reference tables. No real patient data is used at any point (PRIVACY.md).'

    // Short form in the masthead, always on screen once the gate is closed.
    const marker = screen.getByRole('button', { name: /^Research prototype\./ })
    expect(marker).toHaveTextContent('Not clinically validated. Not for clinical use.')

    // The full form is one click away, and it is the same notice, word for word.
    await user.click(marker)
    const notice = screen.getByRole('dialog', { name: 'Prototype status' })
    expect(notice).toHaveTextContent(lead)
    expect(notice).toHaveTextContent(body)
    expect(notice).toHaveTextContent(synthetic)
    expect(notice).toHaveTextContent('PRIVACY.md')

    // And the caution is still there after the workspace opens: it is not
    // collapsed, not hidden, and not scrolled out of the masthead.
    await user.click(screen.getByRole('button', { name: 'Close notice' }))
    await user.click(screen.getByTestId('workspace-toggle'))
    expect(screen.getByRole('button', { name: /^Research prototype\./ })).toBeInTheDocument()
  })
})
