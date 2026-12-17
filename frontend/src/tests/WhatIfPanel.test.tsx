/**
 * What-if baseline comparison tests (Prompt 10 §5/§6/§11).
 *
 * The comparison MUST come from the authoritative engine: these tests assert the
 * second request is a real `/recommend` call with an emptied medication list,
 * and that every difference (or absence of one) is reported rather than assumed.
 */
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { WhatIfPanel } from '../components/WhatIfPanel'
import type { RecommendRequest, RecommendationResponse } from '../types/api'
import { G2_RECOMMENDATION, recommendationWith, requestPath } from './fixtures'

const REQUEST: RecommendRequest = {
  gene: 'CYP2D6',
  genotype_input: '*1/*2',
  target_drug: 'codeine',
  active_medications: ['bupropion'],
}

/** What the engine returns for the same genotype with nothing in the medication list. */
const BASELINE: RecommendationResponse = recommendationWith({
  effective_phenotype: 'normal',
  effective_activity_score: 2,
  phenoconversion_applied: false,
  contributing_edges: [],
  recommendation: 'Use codeine label-recommended age- or weight-specific dosing.',
})

interface Call {
  path: string
  body: Record<string, unknown>
}

function stubFetch(
  handler: (body: Record<string, unknown>) => { status: number; body: unknown } = () => ({
    status: 200,
    body: BASELINE,
  }),
) {
  const calls: Call[] = []
  const impl = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const path = requestPath(input)
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {}
    calls.push({ path, body })
    const result = handler(body)
    return new Response(JSON.stringify(result.body), {
      status: result.status,
      headers: { 'Content-Type': 'application/json' },
    })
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

describe('WhatIfPanel — on demand, never on the critical path', () => {
  it('issues no request until the user asks to compare', async () => {
    const calls = stubFetch()
    render(<WhatIfPanel request={REQUEST} current={G2_RECOMMENDATION} />)

    const toggle = screen.getByRole('checkbox', { name: /Show baseline comparison/i })
    expect(toggle).not.toBeDisabled()
    await new Promise((resolve) => setTimeout(resolve, 450))
    expect(calls).toHaveLength(0)
  })

  it('cannot be enabled before a current result exists', () => {
    stubFetch()
    render(<WhatIfPanel request={REQUEST} current={null} />)
    expect(screen.getByRole('checkbox')).toBeDisabled()
    expect(screen.getByTestId('what-if-unavailable')).toBeInTheDocument()
  })

  it('asks the real API for the same query with an empty medication list', async () => {
    const calls = stubFetch()
    const user = userEvent.setup()
    render(<WhatIfPanel request={REQUEST} current={G2_RECOMMENDATION} />)

    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))

    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.path.endsWith('/recommend')).toBe(true)
    expect(calls[0]!.path).not.toContain('/diplotype')
    expect(calls[0]!.body).toEqual({ ...REQUEST, active_medications: [] })
  })
})

describe('WhatIfPanel — the comparison reports what actually changed', () => {
  async function compare() {
    const calls = stubFetch()
    const user = userEvent.setup()
    render(<WhatIfPanel request={REQUEST} current={G2_RECOMMENDATION} />)
    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))
    await screen.findByTestId('baseline-comparison')
    return calls
  }

  it('shows baseline and current side by side with the effective phenotype marked changed', async () => {
    await compare()

    expect(screen.getByTestId('baseline-effective-phenotype')).toHaveTextContent('normal')
    expect(screen.getByTestId('current-effective-phenotype')).toHaveTextContent('poor')
    expect(screen.getByTestId('phenotype-changed')).toHaveTextContent('Yes')
    expect(screen.getByTestId('current-recommendation-action')).toHaveTextContent(
      'Dosing guidance',
    )
  })

  it('names the medications the API itself attributed the difference to', async () => {
    await compare()
    expect(screen.getByTestId('causing-medications')).toHaveTextContent('bupropion')
    expect(screen.queryByTestId('no-attributed-cause')).not.toBeInTheDocument()
  })

  it('never attributes a difference to a medication the API did not list', async () => {
    stubFetch(() => ({
      status: 200,
      body: recommendationWith({ contributing_edges: [], effective_phenotype: 'normal' }),
    }))
    const user = userEvent.setup()
    // The current run also reports NO contributing edges, so the phenotype
    // difference exists but cannot be attributed to a named medication.
    render(<WhatIfPanel request={REQUEST} current={recommendationWith({ contributing_edges: [] })} />)
    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))

    await screen.findByTestId('baseline-comparison')
    expect(screen.getByTestId('no-attributed-cause')).toBeInTheDocument()
    expect(screen.getByTestId('no-attributed-cause')).toHaveTextContent('contributing_edges')
  })

  it('says plainly when the medications made no difference at all', async () => {
    stubFetch(() => ({
      status: 200,
      body: recommendationWith({
        effective_phenotype: 'normal',
        effective_activity_score: 2,
        contributing_edges: [],
        recommendation:
          'Use codeine label-recommended age- or weight-specific dosing.',
      }),
    }))
    const user = userEvent.setup()
    render(<WhatIfPanel request={REQUEST} current={BASELINE} />)
    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))

    await screen.findByTestId('baseline-comparison')
    expect(screen.getByTestId('no-medication-effect')).toHaveTextContent(
      'No difference. The current medication list produces the same effective phenotype',
    )
  })

  it('surfaces an unexplained genetic disagreement instead of hiding it', async () => {
    stubFetch(() => ({
      status: 200,
      body: recommendationWith({ genetic_phenotype: 'intermediate', effective_phenotype: 'poor' }),
    }))
    const user = userEvent.setup()
    render(<WhatIfPanel request={REQUEST} current={G2_RECOMMENDATION} />)
    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))

    await screen.findByTestId('baseline-comparison')
    expect(screen.getByTestId('baseline-genetic-disagreement')).toHaveTextContent(
      'should be impossible',
    )
  })

  it('flags a baseline run that itself recommends no dose', async () => {
    stubFetch(() => ({
      status: 200,
      body: recommendationWith({
        recommendation_action: 'no_recommendation',
        recommendation: 'No sourcing row supplies dosing guidance for this combination.',
      }),
    }))
    const user = userEvent.setup()
    render(<WhatIfPanel request={REQUEST} current={G2_RECOMMENDATION} />)
    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))

    await screen.findByTestId('baseline-comparison')
    expect(screen.getByTestId('baseline-comparison')).toHaveTextContent(
      'does not recommend a dose',
    )
  })
})

describe('WhatIfPanel — a baseline failure is reported, not silently omitted', () => {
  it('reports a transport failure with its reason and offers a retry', async () => {
    const calls = stubFetch(() => ({ status: 500, body: { error: 'server_error', message: 'boom' } }))
    const user = userEvent.setup()
    render(<WhatIfPanel request={REQUEST} current={G2_RECOMMENDATION} />)

    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))
    const failure = await screen.findByTestId('baseline-failure')
    expect(failure).toHaveTextContent('no comparison is shown')
    expect(screen.queryByTestId('baseline-comparison')).not.toBeInTheDocument()

    // Retry re-issues the same authoritative call.
    const before = calls.length
    await user.click(screen.getByTestId('baseline-retry'))
    await waitFor(() => expect(calls.length).toBeGreaterThan(before))
  })

  it('reports an unsupported baseline as unsupported, with no retry button', async () => {
    stubFetch(() => ({
      status: 404,
      body: {
        error: 'unsupported_combination',
        message: "No sourced guideline row for gene 'CYP2D6', drug 'codeine', phenotype 'normal'.",
      },
    }))
    const user = userEvent.setup()
    render(<WhatIfPanel request={REQUEST} current={G2_RECOMMENDATION} />)
    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))

    const failure = await screen.findByTestId('baseline-failure')
    expect(failure).toHaveTextContent('No sourced guideline row')
    expect(screen.queryByTestId('baseline-retry')).not.toBeInTheDocument()
  })

  it('reports an ambiguous baseline without inventing a resolved one', async () => {
    stubFetch(() => ({
      status: 422,
      body: {
        gene: 'CYP2D6',
        target_drug: 'codeine',
        is_ambiguous: true,
        ambiguity_type: 'indeterminate',
        candidate_diplotypes: ['*1/*22'],
        candidate_phenotypes: ['indeterminate'],
        recommendation_action: 'no_recommendation',
        message: 'Diplotype does not map to a defined phenotype category.',
      },
    }))
    const user = userEvent.setup()
    render(<WhatIfPanel request={REQUEST} current={G2_RECOMMENDATION} />)
    await user.click(screen.getByRole('checkbox', { name: /Show baseline comparison/i }))

    const failure = await screen.findByTestId('baseline-failure')
    expect(failure).toHaveTextContent('ambiguous diplotype')
    expect(screen.getByTestId('baseline-failure-message')).toHaveTextContent(
      'Diplotype does not map to a defined phenotype category',
    )
  })
})
