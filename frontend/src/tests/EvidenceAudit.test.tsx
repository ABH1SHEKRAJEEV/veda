/**
 * Evidence & confidence presentation (Prompt 11 §2/§3/§5/§6/§7/§8).
 *
 * The point of these tests is that the interface never manufactures confidence
 * and never hides uncertainty. Each case asserts BOTH what is shown and what is
 * explicitly refused: no numeric confidence, no invented citation, no silent
 * gap where evidence is missing, and no population frequency beside a genotype.
 */
import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { RecommendationCard } from '../components/RecommendationCard'
import type { GeneticLayer, RecommendationAvailableState } from '../state/workflowState'
import type { RecommendationResponse } from '../types/api'
import {
  CANDIDATE_SET_RESPONSE,
  COVERED_ANCESTRY_RESPONSE,
  EMPTY_EVIDENCE_RESPONSE,
  G2_RECOMMENDATION,
  NO_DATA_ANCESTRY_RESPONSE,
  SPARSE_ANCESTRY_RESPONSE,
} from './fixtures'

const REQUEST = {
  gene: 'CYP2D6',
  genotype_input: '*1/*2',
  target_drug: 'codeine',
  active_medications: ['bupropion'],
}

const HIGH_CONFIDENCE_LAYER: GeneticLayer = {
  status: 'resolved',
  diplotype: '*1/*2',
  geneticPhenotype: 'normal',
  confidence: 'high',
  reasoningPath: [],
}

function available(
  data: RecommendationResponse,
  genetic: GeneticLayer | null = HIGH_CONFIDENCE_LAYER,
): RecommendationAvailableState {
  return { status: 'recommendation_available', request: REQUEST, receivedAt: 1, genetic, data }
}

// ---------------------------------------------------------------------------
// §8 — high-confidence result
// ---------------------------------------------------------------------------

describe('high-confidence result', () => {
  it('states each structured signal and refuses to produce a score', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)

    const summary = screen.getByTestId('confidence-summary')
    expect(screen.getByTestId('confidence-signal-diplotype_confidence')).toHaveTextContent(
      'High confidence',
    )
    expect(screen.getByTestId('confidence-signal-evidence_classification')).toHaveTextContent(
      'Strong',
    )
    // The one thing this panel must never fabricate.
    expect(screen.getByTestId('confidence-no-score')).toHaveTextContent('not a confidence score')
    expect(summary.textContent).not.toMatch(/\b\d{1,3}\s*%/)
  })

  it('says the medication changed the phenotype, naming it from contributing_edges', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)
    const signal = screen.getByTestId('confidence-signal-medication_change')
    expect(signal).toHaveTextContent('Yes — 1 interaction(s) changed the activity score')
    expect(signal).toHaveTextContent('bupropion')
  })

  it('links every evidence row to a sourced row id, class and citation', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)

    expect(screen.getByTestId('evidence-row-id-0')).toHaveTextContent('4')
    expect(screen.getByTestId('evidence-role-0')).toHaveTextContent('Selected guideline row')
    expect(screen.getByTestId('evidence-citation-0')).toHaveTextContent('CPIC 2021 Update')
    expect(screen.getByTestId('evidence-role-1')).toHaveTextContent('Applied — changed the activity score')
    expect(screen.getByTestId('evidence-citation-1')).toHaveTextContent('Flockhart Table')
  })

  it('reports an interaction row that was consulted without changing the score', () => {
    render(
      <RecommendationCard
        state={available(
          // amiodarone is in the evidence sources but NOT in contributing_edges.
          G2_RECOMMENDATION.ancestry_coverage
            ? G2_RECOMMENDATION
            : { ...G2_RECOMMENDATION, contributing_edges: [] },
        )}
      />,
    )
    expect(screen.getByTestId('evidence-role-1')).toHaveTextContent('Consulted — disclosed only')
  })
})

// ---------------------------------------------------------------------------
// §8 — ambiguous result
// ---------------------------------------------------------------------------

describe('ambiguous result (candidate set)', () => {
  const ambiguousLayer: GeneticLayer = { status: 'ambiguous', ambiguity: {
    ambiguityType: 'candidate_set',
    candidateDiplotypes: ['*2/*17'],
    candidatePhenotypes: ['intermediate (provisional)'],
    recommendationAction: 'present_candidates_for_clinical_review',
    ambiguousAlternatives: ['*2/*17'],
    message: '',
  } }

  it('flags the candidate set and marks the confidence signal for review', () => {
    render(<RecommendationCard state={available(CANDIDATE_SET_RESPONSE, ambiguousLayer)} />)

    expect(screen.getByTestId('ambiguity-block')).toHaveTextContent('*2/*17')
    expect(screen.getByTestId('ambiguity-block')).toHaveTextContent('intermediate (provisional)')
    const confidence = screen.getByTestId('confidence-signal-diplotype_confidence')
    expect(confidence).toHaveTextContent('Ambiguous diplotype')
    expect(confidence).toHaveAttribute('data-severity', 'caution')
  })

  it('keeps the provisional status visible in the trace rather than settling it', () => {
    render(<RecommendationCard state={available(CANDIDATE_SET_RESPONSE, ambiguousLayer)} />)
    const trace = screen.getByTestId('reasoning-path')
    expect(trace).toHaveTextContent('provisionally')
    expect(screen.getByTestId('trace-stage-composition')).toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// §8 — sparse ancestry and no ancestry data (parallel to genotype, §3)
// ---------------------------------------------------------------------------

describe('ancestry coverage presentation', () => {
  it('sparse: shows the sanctioned wording and traces the cited reference row', () => {
    render(<RecommendationCard state={available(SPARSE_ANCESTRY_RESPONSE)} />)

    const coverage = screen.getByTestId('ancestry-coverage')
    expect(coverage).toHaveTextContent('Sparse reference data')
    expect(coverage).toHaveTextContent(
      'Reference allele frequency data for this diplotype is sparse for the selected ancestry group. Interpret with caution.',
    )

    const provenance = screen.getByTestId('ancestry-provenance')
    expect(provenance).toHaveTextContent('ancestry_allele_frequency row id: 3')
    expect(provenance).toHaveTextContent('allele=*4')
    expect(provenance).toHaveTextContent('ancestry_group=East Asian')
    expect(provenance).toHaveTextContent('source_class=ancestry_frequency_literature')

    expect(screen.getByTestId('confidence-signal-ancestry_coverage')).toHaveTextContent(
      'Sparse reference data',
    )
  })

  it('no_data: says coverage cannot be assessed and names the alleles with no row', () => {
    render(<RecommendationCard state={available(NO_DATA_ANCESTRY_RESPONSE)} />)

    const coverage = screen.getByTestId('ancestry-coverage')
    expect(coverage).toHaveTextContent('No matching reference data')
    expect(coverage).toHaveTextContent('cannot be assessed')

    const provenance = screen.getByTestId('ancestry-provenance')
    expect(provenance).toHaveTextContent('no ancestry_allele_frequency row')
    expect(provenance).toHaveTextContent('allele=*1')
    expect(provenance).toHaveTextContent('allele=*2')
    expect(provenance).toHaveTextContent('no frequency invented')

    expect(screen.getByTestId('confidence-signal-ancestry_coverage')).toHaveTextContent(
      'No matching reference data',
    )
  })

  it('covered: states the data-availability result without turning it into a clinical claim', () => {
    render(<RecommendationCard state={available(COVERED_ANCESTRY_RESPONSE)} />)
    const coverage = screen.getByTestId('ancestry-coverage')
    expect(coverage).toHaveTextContent('Reference data available')
    expect(coverage).toHaveTextContent('never changes the recommendation')
    expect(screen.getByTestId('confidence-signal-ancestry_coverage')).toHaveTextContent(
      'Reference data available',
    )
  })

  it('never places a population frequency beside the genotype (§3)', () => {
    render(<RecommendationCard state={available(COVERED_ANCESTRY_RESPONSE)} />)
    const coverage = screen.getByTestId('ancestry-coverage')
    // The seeded citation for this row embeds "18%" — it must not be reproduced.
    expect(coverage.textContent).not.toMatch(/\d+(\.\d+)?\s*%/)
    expect(coverage.textContent).not.toContain('Gaedigk')
    // And no genotype conclusion is drawn from the population data.
    expect(coverage.textContent).not.toMatch(/predicted genotype|likely genotype/i)
  })

  it('reports ancestry as not assessed when the API omitted the disclosure', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)
    expect(screen.queryByTestId('ancestry-coverage')).not.toBeInTheDocument()
    expect(screen.getByTestId('confidence-signal-ancestry_coverage')).toHaveTextContent(
      'Not assessed',
    )
  })
})

// ---------------------------------------------------------------------------
// §8 — missing evidence, and trace consistency
// ---------------------------------------------------------------------------

describe('missing evidence and trace consistency', () => {
  it('missing evidence: says so instead of rendering an empty table', () => {
    render(<RecommendationCard state={available(EMPTY_EVIDENCE_RESPONSE)} />)

    const missing = screen.getByTestId('evidence-missing')
    expect(missing).toHaveTextContent('no structured evidence rows')
    expect(screen.queryByTestId('evidence-sources')).not.toBeInTheDocument()
    expect(screen.getByTestId('reasoning-path-missing')).toHaveTextContent(
      'No reasoning path was returned',
    )
  })

  it('missing evidence: does not claim the result is free of limitations', () => {
    render(<RecommendationCard state={available(EMPTY_EVIDENCE_RESPONSE)} />)
    expect(screen.getByTestId('uncertainty-list')).toBeInTheDocument()
    expect(screen.queryByTestId('uncertainty-none')).not.toBeInTheDocument()
  })

  it('trace consistency: every returned entry is rendered, verbatim and exactly once', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)

    const container = screen.getByTestId('reasoning-path')
    const rendered = Array.from(container.querySelectorAll('li')).map(
      (node) => node.textContent ?? '',
    )
    expect(rendered.sort()).toEqual([...G2_RECOMMENDATION.reasoning_path].sort())
  })

  it('trace consistency: the ancestry entry is rendered in the ancestry section too', () => {
    render(<RecommendationCard state={available(SPARSE_ANCESTRY_RESPONSE)} />)
    const coverage = screen.getByTestId('ancestry-coverage')
    expect(within(coverage).getByText(SPARSE_ANCESTRY_RESPONSE.reasoning_path[0]!)).toBeInTheDocument()
  })

  it('trace consistency: reports stages that returned no entry rather than implying they ran', () => {
    render(<RecommendationCard state={available(SPARSE_ANCESTRY_RESPONSE)} />)
    expect(screen.getByTestId('trace-absent-stages')).toHaveTextContent(
      'An absent stage is reported as absent',
    )
  })

  it('does not attribute an unrecognised trace entry to any stage', () => {
    render(
      <RecommendationCard
        state={available({
          ...G2_RECOMMENDATION,
          reasoning_path: ['an entry this build has never seen'],
        })}
      />,
    )
    const unclassified = screen.getByTestId('trace-stage-unclassified')
    expect(unclassified).toHaveTextContent('an entry this build has never seen')
    expect(unclassified).toHaveTextContent('stage not recognised by this build')
  })
})
