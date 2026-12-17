/**
 * App-level integration tests.
 *
 * These render the real application against a stubbed transport, so the whole
 * chain is exercised: React tree → workflow hook → API client → Zod contract →
 * state classifier → panels. No component is mocked.
 */
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import type { RecommendationResponse } from '../types/api'
import {
  AMBIGUOUS_DIPLOTYPE_BODY,
  AMBIGUOUS_RECOMMENDATION_BODY,
  CONFLICTING_SOURCE_BODY,
  DIPLOTYPE_NORMAL,
  G2_RECOMMENDATION,
  INSUFFICIENT_DATA_BODY,
  UNSUPPORTED_RECOMMENDATION_BODY,
  recommendationWith,
  requestPath,
} from './fixtures'
import { renderApp } from './renderApp'

/** The normal-band codeine row: what the API returns when nothing shifted the score. */
const UNADJUSTED: RecommendationResponse = recommendationWith({
  effective_phenotype: 'normal',
  effective_activity_score: 2,
  phenoconversion_applied: false,
  contributing_edges: [],
  recommendation: 'Use codeine label-recommended age- or weight-specific dosing.',
})

interface StubOptions {
  /** Response for /recommend given the request body. */
  recommend?: (body: Record<string, unknown>) => { status: number; body: unknown }
}

function stubFetch(options: StubOptions = {}) {
  const calls: Array<{ path: string; body: Record<string, unknown> }> = []

  const impl = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const path = requestPath(input)
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {}
    calls.push({ path, body })

    const json = (status: number, payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status,
        headers: { 'Content-Type': 'application/json' },
      })

    if (path.endsWith('/diplotype')) return json(200, DIPLOTYPE_NORMAL)

    if (options.recommend) {
      const result = options.recommend(body)
      return json(result.status, result.body)
    }

    const meds = Array.isArray(body.active_medications) ? (body.active_medications as string[]) : []
    return json(200, meds.includes('bupropion') ? G2_RECOMMENDATION : UNADJUSTED)
  }

  vi.stubGlobal('fetch', vi.fn(impl))
  return calls
}

beforeEach(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

async function completeSelection() {
  const user = userEvent.setup()
  await user.selectOptions(screen.getByLabelText('Gene'), 'CYP2D6')
  await user.selectOptions(screen.getByLabelText('Diplotype'), '*1/*2')
  await user.selectOptions(screen.getByLabelText('Drug being prescribed'), 'codeine')
  return user
}

describe('App — information hierarchy', () => {
  it('numbers the clinical chain in order, from input to recommendation', async () => {
    stubFetch()
    await renderApp()

    const headings = screen
      .getAllByRole('heading', { level: 2 })
      .map((node) => node.textContent?.replace(/\s+/g, ' ').trim() ?? '')

    expect(headings[0]).toMatch(/^Step 1.*Patient & genotype input$/)
    expect(headings[1]).toMatch(/^Step 2.*Genetic result/)
    expect(headings[2]).toMatch(/^Step 3.*Prescription context/)
    expect(headings[3]).toMatch(/^Step 4.*Active medications/)
    expect(headings[4]).toMatch(/^Step 5.*Phenoconversion/)
    expect(headings[5]).toMatch(/^Step 6.*Recommendation/)
  })

  it('opens on the prototype gate, before any result, with the workflow behind it', () => {
    stubFetch()
    render(<App />)

    // The notice takes the whole screen until it is closed, and what it says is
    // unchanged, word for word.
    const gate = screen.getByRole('dialog', { name: 'Prototype status' })
    expect(gate).toHaveAttribute('aria-modal', 'true')
    expect(gate).toHaveTextContent('Research prototype \u2014 not clinically validated.')
    expect(gate).toHaveTextContent('must not be used to make prescribing decisions')
    expect(screen.getByRole('button', { name: 'Close notice' })).toHaveFocus()

    // Nothing in the workflow is reachable while the gate is open: the page is
    // removed from the accessibility tree rather than only dimmed, so neither a
    // keyboard nor a screen-reader user can get past the notice.
    expect(screen.getByTestId('app-shell')).toHaveAttribute('aria-hidden', 'true')
    expect(
      screen.queryByRole('button', { name: 'Expand clinical workspace' }),
    ).not.toBeInTheDocument()
  })

  it('exposes a live region announcing the current clinical state', async () => {
    stubFetch()
    await renderApp()
    const announcer = screen.getByTestId('status-announcer')
    expect(announcer).toHaveAttribute('aria-live', 'polite')
    expect(announcer).toHaveTextContent('No request yet')
  })
})

describe('App — states reachable from the real input flow', () => {
  it('idle: pristine form sends no request and shows no fake result', async () => {
    const calls = stubFetch()
    await renderApp()

    expect(screen.getByTestId('state-idle')).toBeInTheDocument()
    expect(calls).toHaveLength(0)
    expect(screen.getByTestId('genetic-pending')).toHaveTextContent('No genotype has been selected')
  })

  it('empty: a partial selection names what is still required', async () => {
    const calls = stubFetch()
    await renderApp()

    const user = userEvent.setup()
    await user.selectOptions(screen.getByLabelText('Gene'), 'CYP2D6')

    await waitFor(() => expect(screen.getByTestId('state-empty')).toBeInTheDocument())
    expect(within(screen.getByTestId('missing-inputs')).getByText(/diplotype/i)).toBeInTheDocument()
    expect(calls).toHaveLength(0)
  })

  it('recommendation: the full chain populates genetic → effective → recommendation', async () => {
    stubFetch()
    await renderApp()

    await completeSelection()

    // Step 2 — genetic result, labelled as genotype-only.
    await waitFor(() =>
      expect(screen.getByTestId('genetic-result-phenotype')).toHaveTextContent('Normal metabolizer'),
    )
    expect(screen.getByTestId('diplotype')).toHaveTextContent('*1/*2')
    expect(screen.getByTestId('genetic-confidence-badge')).toHaveTextContent('High confidence')

    // Step 5 — phenoconversion: nothing selected yet, so equality is definitional.
    expect(screen.getByTestId('phenoconversion-headline')).toHaveTextContent(
      'no medication adjustment is possible',
    )

    // Step 6 — recommendation.
    await waitFor(() => expect(screen.getByTestId('card-recommendation')).toBeInTheDocument())
    expect(screen.getByTestId('recommendation-text')).toHaveTextContent(
      'Use codeine label-recommended',
    )
    expect(screen.getByTestId('status-announcer')).toHaveTextContent(
      'Dosing recommendation available',
    )
  })

  it('adding a medication recomputes and shifts the effective phenotype only', async () => {
    stubFetch()
    await renderApp()
    const user = await completeSelection()

    await waitFor(() => expect(screen.getByTestId('card-recommendation')).toBeInTheDocument())
    expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent(
      'Normal metabolizer',
    )

    await user.selectOptions(screen.getByLabelText('Add medication'), 'bupropion')

    await waitFor(() =>
      expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent(
        'Poor metabolizer',
      ),
    )
    // The genetic value is unchanged: only the effective one moved.
    expect(screen.getByTestId('compare-genetic-phenotype')).toHaveTextContent('Normal metabolizer')
    expect(screen.getByTestId('card-genetic-phenotype')).toHaveTextContent('Normal metabolizer')
    expect(screen.getByTestId('phenoconversion-change-badge')).toHaveTextContent(
      'Changed by medications',
    )
    expect(screen.getByTestId('recommendation-text')).toHaveTextContent('Avoid codeine use')
  })

  it('removing a medication recomputes back, keeping the genetic phenotype stable', async () => {
    stubFetch()
    await renderApp()
    const user = await completeSelection()

    await user.selectOptions(screen.getByLabelText('Add medication'), 'bupropion')
    await waitFor(() =>
      expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('Poor metabolizer'),
    )

    await user.click(screen.getByTestId('clear-medications'))

    await waitFor(() =>
      expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent(
        'Normal metabolizer',
      ),
    )
    expect(screen.getByTestId('compare-genetic-phenotype')).toHaveTextContent('Normal metabolizer')
  })
})

describe('App — no dosing recommendation (200 with a sourced declination)', () => {
  it('presents the decline as a non-dosing card with an explicit warning', async () => {
    stubFetch({
      recommend: () => ({
        status: 200,
        body: recommendationWith({
          recommendation_action: 'no_recommendation',
          evidence_level: 'No recommendation',
          recommendation:
            'No recommendation. Diplotype does not map to a defined CPIC phenotype category. Do not assign a phenotype or dosing action.',
        }),
      }),
    })

    await renderApp()
    await completeSelection()

    await waitFor(() => expect(screen.getByTestId('card-no-recommendation')).toBeInTheDocument())
    expect(screen.queryByTestId('card-recommendation')).not.toBeInTheDocument()
    expect(screen.getByTestId('recommendation-action-badge')).toHaveTextContent(
      'No dosing recommendation',
    )
    expect(screen.getByTestId('no-recommendation-notice')).toHaveTextContent(
      'does not recommend a dose',
    )
    expect(screen.getByTestId('uncertainty-list')).toHaveTextContent('declines to recommend')
  })
})

describe('App — non-answer states never look like a recommendation', () => {
  const scenarios: Array<{ name: string; status: number; body: unknown; testId: string }> = [
    { name: 'ambiguous', status: 422, body: AMBIGUOUS_RECOMMENDATION_BODY, testId: 'card-ambiguous' },
    {
      name: 'unsupported',
      status: 404,
      body: UNSUPPORTED_RECOMMENDATION_BODY,
      testId: 'state-unsupported',
    },
    {
      name: 'insufficient evidence',
      status: 422,
      body: INSUFFICIENT_DATA_BODY,
      testId: 'state-insufficient_evidence',
    },
    {
      name: 'conflicting source data',
      status: 409,
      body: CONFLICTING_SOURCE_BODY,
      testId: 'state-conflict',
    },
  ]

  for (const scenario of scenarios) {
    it(`${scenario.name}: shows its own state and no dosing text`, async () => {
      stubFetch({ recommend: () => ({ status: scenario.status, body: scenario.body }) })
      if (scenario.name === 'ambiguous') {
        // The paired /diplotype call is ambiguous too.
        vi.stubGlobal(
          'fetch',
          vi.fn(async (input: RequestInfo | URL) => {
            const path = requestPath(input)
            const payload = path.endsWith('/diplotype')
              ? AMBIGUOUS_DIPLOTYPE_BODY
              : AMBIGUOUS_RECOMMENDATION_BODY
            return new Response(JSON.stringify(payload), {
              status: 422,
              headers: { 'Content-Type': 'application/json' },
            })
          }),
        )
      }

      await renderApp()
      await completeSelection()

      await waitFor(() => expect(screen.getByTestId(scenario.testId)).toBeInTheDocument())
      expect(screen.queryByTestId('card-recommendation')).not.toBeInTheDocument()
      expect(screen.queryByTestId('recommendation-text')).not.toBeInTheDocument()
    })
  }

  it('network failure: reports an unknown result and offers retry', async () => {
    let recommendAttempts = 0
    const json = (payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const path = requestPath(input)
        if (path.endsWith('/diplotype')) return json(DIPLOTYPE_NORMAL)
        // Only the first /recommend call fails; the retry must succeed.
        if (recommendAttempts++ === 0) throw new TypeError('Failed to fetch')
        return json(G2_RECOMMENDATION)
      }),
    )

    await renderApp()
    await completeSelection()

    await waitFor(() => expect(screen.getByTestId('state-network_error')).toBeInTheDocument())
    expect(screen.getByTestId('non-answer-message')).toHaveTextContent('result is unknown')

    const user = userEvent.setup()
    await user.click(screen.getByTestId('retry-button'))
    await waitFor(() => expect(screen.getByTestId('card-recommendation')).toBeInTheDocument())
  })

  it('loading: withdraws every stale clinical value while recomputing', async () => {
    let releaseSecond: (() => void) | undefined
    let recommendCalls = 0
    const json = (payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })

    const gate = new Promise<void>((resolve) => {
      releaseSecond = resolve
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const path = requestPath(input)
        if (path.endsWith('/diplotype')) return json(DIPLOTYPE_NORMAL)
        recommendCalls += 1
        if (recommendCalls > 1) await gate
        return json(recommendCalls > 1 ? G2_RECOMMENDATION : UNADJUSTED)
      }),
    )

    await renderApp()
    const user = await completeSelection()
    await waitFor(() => expect(screen.getByTestId('card-recommendation')).toBeInTheDocument())

    await user.selectOptions(screen.getByLabelText('Add medication'), 'bupropion')

    await waitFor(() => expect(screen.getByTestId('recompute-status')).toHaveTextContent('Recalculating'))
    expect(screen.getByTestId('status-announcer')).toHaveTextContent('Computing')
    expect(screen.getByTestId('loading-state')).toBeInTheDocument()
    expect(screen.getByTestId('loading-previous')).toHaveTextContent('withdrawn')

    // No stale clinical value may remain on screen: the recommendation card is
    // replaced, and steps 2 and 5 show their pending/not-resolved states.
    expect(screen.queryByTestId('card-recommendation')).not.toBeInTheDocument()
    expect(screen.queryByTestId('recommendation-text')).not.toBeInTheDocument()
    expect(screen.getByTestId('genetic-pending')).toBeInTheDocument()
    expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('not resolved')

    releaseSecond?.()
    await waitFor(() =>
      expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('Poor metabolizer'),
    )
  })

  it('validation error: reports the API rejection without inventing a result', async () => {
    stubFetch({
      recommend: () => ({
        status: 400,
        body: {
          error: 'invalid_input',
          message:
            "medication 'aspirin' is not in the enzyme-interaction reference whitelist for gene 'CYP2D6'.",
        },
      }),
    })
    await renderApp()
    await completeSelection()

    await waitFor(() => expect(screen.getByTestId('state-validation_error')).toBeInTheDocument())
    expect(screen.getByTestId('non-answer-message')).toHaveTextContent('not in the enzyme-interaction')
  })

  it('indication required: reports the missing branch instead of defaulting', async () => {
    // The UI mirrors the server's indication rule for pairs it knows about
    // (CYP2C19 + clopidogrel). This test drives the state the API returns when
    // the option snapshot is BEHIND the reference data — the request goes out
    // without an indication and the API refuses to default to a branch.
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = requestPath(input)
        const headers = { 'Content-Type': 'application/json' }
        if (path.endsWith('/diplotype')) {
          return new Response(JSON.stringify(DIPLOTYPE_NORMAL), { status: 200, headers })
        }
        const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {}
        if (!body.indication) {
          return new Response(
            JSON.stringify({
              error: 'indication_required',
              message:
                'indication is required for this gene/drug pair because the CPIC guideline has indication-specific branches.',
            }),
            { status: 422, headers },
          )
        }
        return new Response(JSON.stringify(G2_RECOMMENDATION), { status: 200, headers })
      }),
    )

    await renderApp()
    await completeSelection()

    await waitFor(() => expect(screen.getByTestId('state-indication_required')).toBeInTheDocument())
    expect(screen.queryByTestId('recommendation-text')).not.toBeInTheDocument()
    expect(screen.getByTestId('non-answer-message')).toHaveTextContent(
      'indication-specific branches',
    )

    // Supplying the branch resolves the request — the field is offered as
    // optional for this pair because the UI snapshot has a single branch.
    const user = userEvent.setup()
    await user.selectOptions(screen.getByLabelText('Indication (optional)'), 'analgesia')
    await waitFor(() => expect(screen.getByTestId('card-recommendation')).toBeInTheDocument())
  })
})

describe('App — what-if comparison is the real engine, asked a second time', () => {
  it('re-runs the authoritative query with no medications and reports what changed', async () => {
    const calls = stubFetch()
    await renderApp()
    const user = await completeSelection()

    await user.selectOptions(screen.getByLabelText('Add medication'), 'bupropion')
    await waitFor(() =>
      expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('Poor metabolizer'),
    )

    // `calls[].path` is the full request pathname (`/api/v1/recommend`).
    const before = calls.filter((call) => call.path.endsWith('/recommend')).length
    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))

    await screen.findByTestId('baseline-comparison')
    // Exactly one extra /recommend call, and it carries no medications.
    const recommendCalls = calls.filter((call) => call.path.endsWith('/recommend'))
    expect(recommendCalls).toHaveLength(before + 1)
    expect(recommendCalls[recommendCalls.length - 1]!.body.active_medications).toEqual([])

    // The comparison is drawn from the two API answers, not recomputed here.
    expect(screen.getByTestId('baseline-effective-phenotype')).toHaveTextContent('normal')
    expect(screen.getByTestId('current-effective-phenotype')).toHaveTextContent('poor')
    expect(screen.getByTestId('phenotype-changed')).toHaveTextContent('Yes')
    expect(screen.getByTestId('causing-medications')).toHaveTextContent('bupropion')
    expect(screen.getByTestId('baseline-recommendation')).not.toHaveTextContent(
      'Avoid codeine use',
    )
  })
})
