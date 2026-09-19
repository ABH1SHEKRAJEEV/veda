import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { RecommendationCard } from '../components/RecommendationCard'
import type { AmbiguousState, NoRecommendationState, RecommendationAvailableState } from '../state/workflowState'
import type { GeneticLayer } from '../state/workflowState'
import type { RecommendationResponse } from '../types/api'
import { G2_RECOMMENDATION, recommendationWith } from './fixtures'

const REQUEST = {
  gene: 'CYP2D6',
  genotype_input: '*1/*2',
  target_drug: 'codeine',
  active_medications: ['bupropion'],
}

const RESOLVED_GENETIC: GeneticLayer = {
  status: 'resolved',
  diplotype: '*1/*2',
  geneticPhenotype: 'normal',
  confidence: 'high',
  reasoningPath: [],
}

function available(
  data: RecommendationResponse,
  genetic: GeneticLayer | null = RESOLVED_GENETIC,
): RecommendationAvailableState {
  return { status: 'recommendation_available', request: REQUEST, receivedAt: 1, genetic, data }
}

describe('RecommendationCard — dosing recommendation', () => {
  it('shows genetic and effective phenotype as distinct, separately-labelled fields', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)

    expect(screen.getByText('Genetic phenotype (genotype only)')).toBeInTheDocument()
    expect(screen.getByText('Effective phenotype (medication-adjusted)')).toBeInTheDocument()
    expect(screen.getByTestId('card-genetic-phenotype')).toHaveTextContent('Normal metabolizer (NM)')
    expect(screen.getByTestId('card-effective-phenotype')).toHaveTextContent('Poor metabolizer (PM)')
  })

  it('renders the high-confidence badge from the /diplotype confidence value', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)
    expect(screen.getByTestId('confidence-badge')).toHaveTextContent('High confidence')
  })

  it('renders the ambiguous badge and the candidate set for a converging candidate_set', () => {
    render(
      <RecommendationCard
        state={available(
          recommendationWith({
            is_ambiguous: true,
            recommendation_action: 'present_candidates_for_clinical_review',
            ambiguity: {
              ambiguity_type: 'candidate_set',
              candidate_diplotypes: ['*1/*2'],
              candidate_phenotypes: ['normal'],
              recommendation_action: 'present_candidates_for_clinical_review',
            },
          }),
        )}
      />,
    )

    expect(screen.getByTestId('confidence-badge')).toHaveTextContent('Ambiguous diplotype')
    expect(screen.getByTestId('ambiguity-block')).toHaveTextContent('*1/*2')
    // Dosing guidance is still presented: API_SPEC gates on `no_recommendation` only.
    expect(screen.getByTestId('recommendation-text')).toHaveTextContent(G2_RECOMMENDATION.recommendation)
  })

  it('renders the reasoning path and structured evidence sources including source_class', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)

    expect(screen.getByTestId('reasoning-path')).toHaveTextContent('cpic_guideline row id: 4')
    const sources = screen.getByTestId('evidence-sources')
    // Both the `kind` and the `source_class` of the CPIC row are shown.
    expect(within(sources).getAllByText('cpic_guideline')).toHaveLength(2)
    expect(
      within(sources).getByText(
        'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)',
      ),
    ).toBeInTheDocument()
    // enzyme_interaction_reference has no source_class column — reported as
    // unknown rather than guessed.
    expect(within(sources).getByText('not reported by this table')).toBeInTheDocument()
  })

  it('renders interaction warnings and ancestry coverage as separate categories', () => {
    render(
      <RecommendationCard
        state={available(
          recommendationWith({
            interaction_warnings: ['Amiodarone is a weak CYP2D6 inhibitor — disclosed only.'],
            ancestry_coverage: {
              self_reported_ancestry: 'East Asian',
              status: 'sparse',
              detail: [
                'Reference allele frequency data for this diplotype is sparse for the selected ancestry group. Interpret with caution.',
              ],
            },
          }),
        )}
      />,
    )

    expect(screen.getByTestId('interaction-warnings')).toHaveTextContent('Amiodarone is a weak')
    const coverage = screen.getByTestId('ancestry-coverage')
    expect(coverage).toHaveTextContent('Sparse reference data')
    // The sanctioned wording comes from the API and is rendered verbatim.
    expect(coverage).toHaveTextContent(
      'Reference allele frequency data for this diplotype is sparse for the selected ancestry group. Interpret with caution.',
    )
    // Not merged into the warnings list.
    expect(screen.getByTestId('interaction-warnings')).not.toHaveTextContent(
      'sparse for the selected ancestry group',
    )
  })

  it('omits the ancestry disclosure entirely when the API omitted it', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)
    expect(screen.queryByTestId('ancestry-coverage')).not.toBeInTheDocument()
  })
})

describe('RecommendationCard — no dosing recommendation', () => {
  it('labels the sourced declination and warns against dosing from it', () => {
    const state: NoRecommendationState = {
      status: 'no_recommendation',
      request: REQUEST,
      receivedAt: 1,
      genetic: RESOLVED_GENETIC,
      data: recommendationWith({
        recommendation_action: 'no_recommendation',
        evidence_level: 'No recommendation',
        recommendation:
          'No recommendation. Diplotype (e.g. *1/*22) does not map to a defined CPIC phenotype category. Do not assign a phenotype or dosing action.',
      }),
    }

    render(<RecommendationCard state={state} />)

    expect(screen.getByTestId('recommendation-action-badge')).toHaveTextContent('No dosing recommendation')
    expect(screen.getByTestId('no-recommendation-notice')).toHaveTextContent('Do not administer')
    expect(screen.getByText(/not a dose/i)).toBeInTheDocument()
  })
})

describe('RecommendationCard — ambiguous hard block', () => {
  it('shows the candidate set and no dosing text at all', () => {
    const state: AmbiguousState = {
      status: 'ambiguous',
      request: REQUEST,
      receivedAt: 1,
      genetic: null,
      gene: 'CYP2D6',
      targetDrug: 'codeine',
      ambiguity: {
        ambiguityType: 'indeterminate',
        candidateDiplotypes: ['*1/*22'],
        candidatePhenotypes: ['indeterminate'],
        recommendationAction: 'no_recommendation',
        ambiguousAlternatives: ['*1/*22'],
        message: 'Diplotype does not map to a defined phenotype category.',
      },
    }

    render(<RecommendationCard state={state} />)

    expect(screen.getByTestId('status-badge-ambiguous')).toBeInTheDocument()
    expect(screen.getByTestId('ambiguity-message')).toHaveTextContent(
      'Diplotype does not map to a defined phenotype category.',
    )
    expect(screen.getByTestId('ambiguity-block')).toHaveTextContent('*1/*22')
    expect(screen.queryByTestId('recommendation-text')).not.toBeInTheDocument()
  })
})

describe('RecommendationCard — context, tone and uncertainty (Prompt 9 §7)', () => {
  it('states the recommendation context including the indication branch', () => {
    render(
      <RecommendationCard
        state={{
          ...available(G2_RECOMMENDATION),
          request: { ...REQUEST, indication: 'analgesia' },
        }}
      />,
    )

    expect(screen.getByTestId('indication-context')).toHaveTextContent('analgesia')
    expect(screen.getByTestId('recommendation-context')).toHaveTextContent('CYP2D6')
    expect(screen.getByTestId('recommendation-context')).toHaveTextContent('codeine')
  })

  it('says when no indication branch applied instead of leaving the field blank', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)
    expect(screen.getByTestId('indication-context')).toHaveTextContent(
      'Not specified — no indication-specific branch was required',
    )
  })

  it('lists the uncertainty disclosures the API returned', () => {
    render(
      <RecommendationCard
        state={available(
          recommendationWith({
            interaction_warnings: ['amiodarone is a weak CYP2D6 inhibitor — disclosed only.'],
            ancestry_coverage: {
              self_reported_ancestry: 'East Asian',
              status: 'sparse',
              detail: ['Reference allele frequency data for this diplotype is sparse.'],
            },
          }),
        )}
      />,
    )

    const list = screen.getByTestId('uncertainty-list')
    expect(list).toHaveTextContent('1 interaction disclosure(s)')
    expect(list).toHaveTextContent('Sparse reference data')
  })

  it('says explicitly when the API disclosed no uncertainty, scoped to the API', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)

    expect(screen.getByTestId('uncertainty-none')).toHaveTextContent(
      'The API returned no ambiguity, interaction, phenotype-resolution or ancestry-coverage disclosures',
    )
    // Never presented as clinical certainty.
    expect(screen.getByTestId('uncertainty-none')).toHaveTextContent('not clinically validated')
  })

  it('marks a dosing recommendation and a declination with different card identities', () => {
    const { unmount } = render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)
    expect(screen.getByTestId('card-recommendation')).toBeInTheDocument()
    unmount()

    render(
      <RecommendationCard
        state={{
          status: 'no_recommendation',
          request: REQUEST,
          receivedAt: 1,
          genetic: RESOLVED_GENETIC,
          data: recommendationWith({
            recommendation_action: 'no_recommendation',
            evidence_level: 'No recommendation',
          }),
        }}
      />,
    )
    expect(screen.getByTestId('card-no-recommendation')).toBeInTheDocument()
    expect(screen.queryByTestId('card-recommendation')).not.toBeInTheDocument()
  })

  it('states that the recommendation is composed from the effective phenotype', () => {
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)
    const note = screen.getByTestId('composed-from-effective')
    expect(note.textContent).toMatch(/composed from the effective phenotype, never the genetic one/i)
  })
})

describe('FhirToggle', () => {
  it('does not fabricate a FHIR resource and says so', async () => {
    const user = userEvent.setup()
    render(<RecommendationCard state={available(G2_RECOMMENDATION)} />)

    await user.click(screen.getByTestId('fhir-toggle'))

    const unavailable = screen.getByTestId('fhir-unavailable')
    expect(unavailable).toHaveTextContent('No FHIR resource was returned by the API')
    expect(unavailable).toHaveTextContent('NOT a FHIR resource')
    expect(unavailable).toHaveTextContent('"diplotype": "*1/*2"')
  })
})
