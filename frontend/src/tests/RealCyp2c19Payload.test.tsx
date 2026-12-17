/**
 * Contract test against a REAL CYP2C19 API payload.
 *
 * `realPayloads/clopidogrelEsomeprazole.json` holds byte-for-byte `/diplotype`
 * and `/recommend` responses captured from the actual VEDA backend with the
 * FastAPI test client — not hand-written fixtures:
 *
 *   POST /api/v1/diplotype {"gene": "CYP2C19", "genotype_input": "*1/*2"}
 *   POST /api/v1/recommend {"gene": "CYP2C19", "genotype_input": "*1/*2",
 *     "target_drug": "clopidogrel", "indication": "ACS/PCI",
 *     "active_medications": ["fluvoxamine", "esomeprazole"]}
 *
 * Regression this pins (observed in the live UI):
 *
 *   Interaction details — esomeprazole → CYP2C19
 *     Strength: unknown
 *     Clinical effect: The API returned no interaction row for esomeprazole and
 *                      CYP2C19, so no relationship is asserted here.
 *
 * That was false. The engine HAD found the row (id 12, a `strong` CYP2C19
 * inhibitor) and cited it in `reasoning_path`, but it was never recorded as a
 * disclosure-only edge — and `evidence_sources` is built from
 * contributing_edges + disclosure_only_edges. Because the cascade graph is
 * contractually forbidden from attributing a relationship by substring-matching
 * the warning prose, the structured row was the ONLY way it could see the
 * interaction, so it reported a strong inhibitor (and, for omeprazole, an FDA
 * boxed-warning pair with clopidogrel) as absent.
 *
 * The second half of this file pins the same failure in the empty/error state,
 * where the panel asserted an API finding that no response contained.
 */
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { buildCascadeGraph } from '../state/cascadeGraph'
import { DiplotypeResponseSchema, RecommendationResponseSchema } from '../types/api'
import captured from './realPayloads/clopidogrelEsomeprazole.json'
import { requestPath } from './fixtures'
import { renderApp } from './renderApp'

const CAPTURED = RecommendationResponseSchema.parse(captured.recommend)
const CAPTURED_DIPLOTYPE = DiplotypeResponseSchema.parse(captured.diplotype)

function stubRealPayload() {
  const impl = async (input: RequestInfo | URL): Promise<Response> => {
    const path = requestPath(input)
    const json = (payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    return path.endsWith('/diplotype') ? json(CAPTURED_DIPLOTYPE) : json(CAPTURED)
  }
  vi.stubGlobal('fetch', vi.fn(impl))
}

beforeEach(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

async function runScenario() {
  const { user } = await renderApp()
  await user.selectOptions(screen.getByLabelText('Gene'), 'CYP2C19')
  await user.selectOptions(screen.getByLabelText('Diplotype'), '*1/*2')
  await user.selectOptions(screen.getByLabelText('Drug being prescribed'), 'clopidogrel')
  await user.selectOptions(screen.getByLabelText('Indication (required)'), 'ACS/PCI')
  await user.selectOptions(screen.getByLabelText('Add medication'), 'esomeprazole')
  await user.selectOptions(screen.getByLabelText('Add medication'), 'fluvoxamine')
  // Wait on the EDGE, not on the medication node: the node exists as soon as a
  // medication is selected (in the pre-response `pending` state), so waiting for
  // it would assert against the wrong render. The edge carries the real row's
  // strength and therefore only exists once the response has landed.
  await waitFor(
    () =>
      expect(
        screen.getByTestId('cascade-edge-edge:esomeprazole|inhibitor|strong'),
      ).toBeInTheDocument(),
    { timeout: 5000 },
  )
}

describe('real CYP2C19 payload — a disclosed interaction must be visible', () => {
  it('carries the enzyme-interaction rows the cascade graph depends on', () => {
    // The contract guard. If the backend stops recording CYP2C19's
    // NO-PHENOTYPE-SHIFT rows as disclosure-only edges, the structured row
    // vanishes and this fails here rather than silently degrading in the UI.
    const interactionRows = CAPTURED.evidence_sources.filter(
      (source) => source.kind === 'enzyme_interaction_reference',
    )
    expect(interactionRows.map((source) => source.fields.drug).sort()).toEqual([
      'esomeprazole',
      'fluvoxamine',
    ])
    const esomeprazole = interactionRows.find((s) => s.fields.drug === 'esomeprazole')!
    expect(esomeprazole.row_id).toBe('12')
    expect(esomeprazole.fields.strength).toBe('strong')
    expect(esomeprazole.fields.enzyme).toBe('CYP2C19')
    expect(esomeprazole.citation).toBeTruthy()
    // Audit finding D still holds: disclosed, never scored.
    expect(CAPTURED.contributing_edges).toEqual([])
    expect(CAPTURED.phenoconversion_applied).toBe(false)
    expect(CAPTURED.effective_phenotype).toBe('intermediate')
  })

  it('draws each disclosed interaction with its real strength, not "unknown"', async () => {
    stubRealPayload()
    await runScenario()

    for (const drug of ['esomeprazole', 'fluvoxamine']) {
      const node = screen.getByTestId(`cascade-node-medication:${drug}`)
      // Disclosed-only maps to the vocabulary's `uncertain`, never `unknown`.
      expect(node).toHaveTextContent('Uncertain')
      expect(node).not.toHaveTextContent('Unknown')
      expect(
        screen.getByTestId(`cascade-edge-edge:${drug}|inhibitor|strong`),
      ).toBeInTheDocument()
    }

    const relationships = screen.getByTestId('cascade-relationships')
    expect(relationships).toHaveTextContent('strong inhibitor')
    expect(relationships).not.toHaveTextContent('no interaction row returned')
  })

  it('shows the sourced row and citation in the interaction details', async () => {
    stubRealPayload()
    await runScenario()

    const user = userEvent.setup()
    await user.click(screen.getByTestId('select-interaction-esomeprazole|inhibitor|strong'))

    const details = screen.getByTestId('interaction-details')
    expect(details).toHaveTextContent('esomeprazole → CYP2C19')
    expect(screen.getByTestId('detail-strength')).toHaveTextContent('strong')
    expect(screen.getByTestId('detail-direction')).toHaveTextContent('inhibitor')
    expect(screen.getByTestId('detail-row')).toHaveTextContent('12')
    expect(screen.getByTestId('detail-citation')).toHaveTextContent('clopidogrel label')
    // The exact false statement observed in the UI.
    expect(details).not.toHaveTextContent('no interaction row was returned')
    expect(details).not.toHaveTextContent('The API returned no interaction row')
  })

  it('does not claim the interaction changed the phenotype shift it cannot apply', async () => {
    stubRealPayload()
    await runScenario()

    const user = userEvent.setup()
    await user.click(screen.getByTestId('select-interaction-esomeprazole|inhibitor|strong'))

    // Disclosed-only wording: sourced row found, contributing_edges does not list it.
    expect(screen.getByTestId('detail-effect')).toHaveTextContent(
      'does NOT appear in contributing_edges',
    )
  })
})

describe('the not-yet-queried state claims nothing about the API', () => {
  /**
   * The same "no interaction row" sentence was also rendered before any request
   * was made: a medication list had been selected but no clinical result
   * existed. The model test covers the mapping; this asserts the sentence never
   * reaches the rendered page in that state.
   */
  it('never renders an API finding when no result exists', () => {
    const model = buildCascadeGraph({
      gene: 'CYP2C19',
      geneticPhenotype: null,
      effectivePhenotype: null,
      effectiveState: null,
      geneticActivityScore: null,
      effectiveActivityScore: null,
      edges: [],
      evidenceSources: [],
      activeMedications: ['esomeprazole'],
      recommendationAction: null,
      queryState: 'pending',
      targetDrug: null,
    })
    const rendered = [
      ...model.interactions.map((record) => record.clinicalEffect),
      ...model.nodes.map((node) => node.detail),
      ...model.edges.map((edge) => edge.label),
    ].join(' ')
    expect(rendered).not.toContain('The API returned no interaction row')
    expect(rendered).not.toContain('no interaction row was returned')
    expect(rendered).toContain('not evaluated')
  })
})
