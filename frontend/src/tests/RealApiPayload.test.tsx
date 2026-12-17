/**
 * Contract test against a REAL API payload.
 *
 * `realPayloads/codeineBupropion.json` is a byte-for-byte response captured from
 * the actual VEDA backend with the FastAPI test client — not a hand-written
 * fixture:
 *
 *   POST /api/v1/recommend
 *   {"gene": "CYP2D6", "genotype_input": "*1/*1", "target_drug": "codeine",
 *    "active_medications": ["bupropion"]}
 *
 * Why this test exists: every other frontend test supplies fixtures written by
 * this repository, so a drift between the API contract and the UI would not be
 * caught. Here the real payload is parsed with the real Zod schema and rendered
 * through the real `<App />` chain, exercising the two relationship chains the
 * cascade must keep apart:
 *
 *   bupropion --enzyme interaction--> CYP2D6 --> effective phenotype --> recommendation
 *   codeine   --CPIC guideline basis-> CYP2D6
 *
 * The second chain is the one that used to disappear: the graph model built the
 * target-drug node, but the layout had no placement rule for it, so it (and its
 * edge) were silently dropped from the drawing and from the accessible tables.
 */
import { screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { RecommendationResponseSchema } from '../types/api'
import capturedCodeineBupropion from './realPayloads/codeineBupropion.json'
import { DIPLOTYPE_NORMAL, requestPath } from './fixtures'
import { renderApp } from './renderApp'

/** Parsed by the same schema the client uses: proves the real payload still fits. */
const CAPTURED = RecommendationResponseSchema.parse(capturedCodeineBupropion)

function stubRealPayload() {
  const impl = async (input: RequestInfo | URL): Promise<Response> => {
    const path = requestPath(input)
    const json = (payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    return path.endsWith('/diplotype') ? json(DIPLOTYPE_NORMAL) : json(CAPTURED)
  }
  vi.stubGlobal('fetch', vi.fn(impl))
}

beforeEach(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

async function runDemoScenario() {
  const { user } = await renderApp()
  await user.selectOptions(screen.getByLabelText('Gene'), 'CYP2D6')
  await user.selectOptions(screen.getByLabelText('Diplotype'), '*1/*2')
  await user.selectOptions(screen.getByLabelText('Drug being prescribed'), 'codeine')
  await user.selectOptions(screen.getByLabelText('Add medication'), 'bupropion')
  await waitFor(
    () => expect(screen.getByTestId('cascade-node-target-drug')).toBeInTheDocument(),
    { timeout: 5000 },
  )
}

describe('real captured payload — the demo scenario renders both relationship chains', () => {
  it('carries the structured fields the cascade graph depends on', () => {
    // Guards the contract itself: if the backend stops sending `target_drug` or
    // the CPIC guideline row, the graph would lose its basis and this fails here
    // rather than silently degrading in the UI.
    expect(CAPTURED.target_drug).toBe('codeine')
    expect(CAPTURED.effective_phenotype).toBe('poor')
    expect(CAPTURED.contributing_edges).toEqual([
      { drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' },
    ])
    const guideline = CAPTURED.evidence_sources.find((source) => source.kind === 'cpic_guideline')
    expect(guideline?.row_id).toBe('4')
    expect(guideline?.fields).toMatchObject({ gene: 'CYP2D6', drug: 'codeine', phenotype: 'poor' })
  })

  it('draws the perpetrator chain and the target-drug chain as different relationships', async () => {
    stubRealPayload()
    await runDemoScenario()

    // Chain 1 — phenoconversion, from contributing_edges.
    const bupropion = screen.getByTestId('cascade-node-medication:bupropion')
    expect(bupropion).toHaveTextContent('Changed')
    expect(screen.getByTestId('cascade-edge-edge:bupropion|inhibitor|strong')).toBeInTheDocument()

    // Chain 2 — the evaluated drug's guideline basis, from evidence_sources.
    expect(screen.getByTestId('cascade-node-target-drug')).toHaveTextContent('Target drug: codeine')
    expect(screen.getByTestId('cascade-edge-edge:recommendation_basis:4')).toBeInTheDocument()

    const relationships = screen.getByTestId('cascade-relationships')
    expect(relationships).toHaveTextContent('CPIC guideline')
    expect(relationships).toHaveTextContent('evidence row 4')
  })

  it('never turns the evaluated drug into a perpetrator', async () => {
    stubRealPayload()
    await runDemoScenario()

    expect(screen.queryByTestId('cascade-node-medication:codeine')).not.toBeInTheDocument()
    expect(screen.getByTestId('cascade-interactions')).not.toHaveTextContent('codeine')
  })

  it('states the provenance of every node from the real payload, with no invented value', async () => {
    stubRealPayload()
    await runDemoScenario()

    const nodes = screen.getByTestId('cascade-nodes')
    expect(nodes).toHaveTextContent('CPIC guideline row for CYP2D6 / codeine')
    expect(nodes).toHaveTextContent('phenotype band poor')
    expect(nodes).toHaveTextContent('evidence row 4')
    expect(nodes).not.toHaveTextContent('undefined')
  })

  it('still shows the recommendation the real payload carried', async () => {
    stubRealPayload()
    await runDemoScenario()

    const card = await screen.findByTestId('recommendation-text')
    expect(card).toHaveTextContent(CAPTURED.recommendation.slice(0, 40))
  })
})
