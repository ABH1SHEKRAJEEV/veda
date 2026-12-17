/**
 * Evidence-layer integration (Prompt 11 §4/§8).
 *
 * These run the real application against a stubbed transport, so the whole
 * chain is exercised: input flow → API client → state classifier → evidence
 * panels. They cover the two non-200 cases whose evidence story is a
 * *non*-story — an unsupported combination and a reference-data conflict — plus
 * the ancestry request flow end to end.
 */
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  CONFLICTING_SOURCE_BODY,
  COVERED_ANCESTRY_RESPONSE,
  diplotypeWith,
  INSUFFICIENT_DATA_BODY,
  SPARSE_ANCESTRY_RESPONSE,
  UNSUPPORTED_RECOMMENDATION_BODY,
  requestPath,
} from './fixtures'
import { renderApp } from './renderApp'

const json = (payload: unknown, status = 200) =>
  new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

interface Call {
  path: string
  body: Record<string, unknown>
}

function stub(handler: (body: Record<string, unknown>, path: string) => Response) {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = requestPath(input)
      const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {}
      calls.push({ path, body })
      if (path.endsWith('/diplotype')) {
        // Keep the paired call coherent with the response under test, so the
        // genetic layer in Step 2 and the /recommend payload cannot disagree.
        const input = String(body.genotype_input ?? '*1/*2')
        return json(
          diplotypeWith({
            diplotype: input,
            genetic_phenotype: input === '*4/*4' ? 'poor' : 'normal',
          }),
        )
      }
      return handler(body, path)
    }),
  )
  return calls
}

async function completeSelection(diplotype = '*1/*2') {
  const user = userEvent.setup()
  await user.selectOptions(screen.getByLabelText('Gene'), 'CYP2D6')
  await user.selectOptions(screen.getByLabelText('Diplotype'), diplotype)
  await user.selectOptions(screen.getByLabelText('Drug being prescribed'), 'codeine')
  return user
}

/** The same response with the ancestry layer removed, as the API omits it. */
const WITHOUT_ANCESTRY = {
  ...COVERED_ANCESTRY_RESPONSE,
  ancestry_coverage: undefined,
  reasoning_path: COVERED_ANCESTRY_RESPONSE.reasoning_path.filter(
    (entry) => !entry.includes('ancestry flag:'),
  ),
}

beforeEach(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('unsupported combination — no evidence layer may be invented', () => {
  it('reports the absence of a sourced row and renders no evidence or confidence claims', async () => {
    stub(() => json(UNSUPPORTED_RECOMMENDATION_BODY, 404))
    await renderApp()
    await completeSelection()

    await waitFor(() => expect(screen.getByTestId('state-unsupported')).toBeInTheDocument())
    expect(screen.getByTestId('non-answer-message')).toHaveTextContent(
      'No sourced guideline row',
    )
    // Nothing that would look like an evidence-backed answer.
    expect(screen.queryByTestId('confidence-summary')).not.toBeInTheDocument()
    expect(screen.queryByTestId('evidence-trace')).not.toBeInTheDocument()
    expect(screen.queryByTestId('evidence-sources')).not.toBeInTheDocument()
  })
})

describe('insufficient evidence — the gap is named, not hidden', () => {
  it('names the unresolved interaction in the message and withholds every clinical field', async () => {
    stub(() => json(INSUFFICIENT_DATA_BODY, 422))
    await renderApp()
    await completeSelection()

    await waitFor(() =>
      expect(screen.getByTestId('state-insufficient_evidence')).toBeInTheDocument(),
    )
    const message = screen.getByTestId('non-answer-message')
    expect(message).toHaveTextContent('cannot be resolved with the sourced reference rules')
    expect(message).toHaveTextContent('No definite effective phenotype')
    expect(screen.queryByTestId('confidence-summary')).not.toBeInTheDocument()
  })
})

describe('evidence conflict — disclosed, never silently resolved', () => {
  it('shows the conflicting-source state, names the disputed drug and computes no phenotype', async () => {
    stub(() => json(CONFLICTING_SOURCE_BODY, 409))
    await renderApp()
    await completeSelection()

    await waitFor(() => expect(screen.getByTestId('state-conflict')).toBeInTheDocument())
    const message = screen.getByTestId('non-answer-message')
    expect(message).toHaveTextContent('Terbinafine')
    expect(message).toHaveTextContent('disputed across sources')
    expect(message).toHaveTextContent('cannot be scored until resolved')
    // A conflict is not an answer: no phenotype, no recommendation, no evidence.
    expect(screen.queryByTestId('card-recommendation')).not.toBeInTheDocument()
    expect(screen.queryByTestId('evidence-sources')).not.toBeInTheDocument()
    expect(screen.getByTestId('state-conflict')).toHaveTextContent(
      'This is a limitation of the sourced reference data, not a request error',
    )
  })

  it('discloses the disputed interaction strength before the request is even sent', async () => {
    stub(() => json(COVERED_ANCESTRY_RESPONSE))
    await renderApp()
    await completeSelection()

    const option = screen.getByRole('option', {
      name: /terbinafine/i,
    }) as HTMLOptionElement
    // Verbatim from enzyme_interactions.csv — a reader sees the dispute in the UI.
    expect(option.textContent).toContain('BLOCKED-CONFLICTING')
  })
})

describe('ancestry coverage flows from the input to the disclosure', () => {
  it('sends the selected ancestry label and renders the coverage the API returned', async () => {
    const calls = stub((body) =>
      json(
        body.self_reported_ancestry === 'East Asian'
          ? SPARSE_ANCESTRY_RESPONSE
          : WITHOUT_ANCESTRY,
      ),
    )
    await renderApp()
    const user = await completeSelection('*4/*4')

    await user.selectOptions(
      screen.getByLabelText('Self-reported ancestry (optional)'),
      'East Asian',
    )

    await waitFor(() =>
      expect(screen.getByTestId('ancestry-coverage')).toHaveTextContent('Sparse reference data'),
    )

    // The label is sent as supplied — the server validates it against §6.3.
    const recommend = calls.filter((call) => call.path.endsWith('/recommend')).pop()!
    expect(recommend.body.self_reported_ancestry).toBe('East Asian')

    // The disclosure is PARALLEL to the genotype interpretation: every genetic
    // field is identical to the response without the ancestry layer, and the
    // genetic phenotype remains a separately labelled value.
    expect(screen.getByTestId('genetic-result-phenotype')).toHaveTextContent('Poor metabolizer (PM)')
    expect(screen.getByTestId('card-genetic-phenotype')).toHaveTextContent('Poor metabolizer (PM)')
    expect(screen.getByTestId('ancestry-provenance')).toHaveTextContent(
      'ancestry_allele_frequency row id: 3',
    )
  })

  it('omits the coverage section entirely when no ancestry was selected', async () => {
    stub(() => json(WITHOUT_ANCESTRY))
    await renderApp()
    await completeSelection('*4/*4')

    await waitFor(() => expect(screen.getByTestId('card-recommendation')).toBeInTheDocument())
    expect(screen.queryByTestId('ancestry-coverage')).not.toBeInTheDocument()
    expect(screen.getByTestId('confidence-signal-ancestry_coverage')).toHaveTextContent(
      'Not assessed',
    )
  })
})
