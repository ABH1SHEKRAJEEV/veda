import { describe, expect, it } from 'vitest'

import { deriveUncertaintySignals } from '../state/disclosures'
import type { GeneticConfidenceInput } from '../state/disclosures'
import { G2_RECOMMENDATION, recommendationWith } from './fixtures'

/** A resolved, high-confidence diplotype call — the clean case. */
const HIGH_CONFIDENCE: GeneticConfidenceInput = { confidence: 'high', isAmbiguous: false }

describe('deriveUncertaintySignals', () => {
  it('returns nothing when the API disclosed no limitations and the call was confident', () => {
    expect(deriveUncertaintySignals(G2_RECOMMENDATION, HIGH_CONFIDENCE)).toEqual([])
  })

  it('reports an unavailable confidence rather than implying a confident call', () => {
    const signals = deriveUncertaintySignals(G2_RECOMMENDATION, {
      confidence: null,
      isAmbiguous: false,
    })
    expect(signals.join(' ')).toContain('no confidence is claimed')
  })

  it('reports an unreported confidence when the paired layer never arrived', () => {
    const signals = deriveUncertaintySignals(G2_RECOMMENDATION)
    expect(signals.join(' ')).toContain('no usable diplotype layer was returned')
  })

  it('never reinterprets an unrecognised confidence value', () => {
    const signals = deriveUncertaintySignals(G2_RECOMMENDATION, {
      confidence: 'medium',
      isAmbiguous: false,
    })
    expect(signals.join(' ')).toContain('outside the confidence vocabulary')
    // It must not be reported as ambiguity, which the API never claimed.
    expect(signals.join(' ')).not.toContain('ambiguous diplotype')
  })

  it('does not add a high-confidence signal to the limitations list', () => {
    const signals = deriveUncertaintySignals(G2_RECOMMENDATION, HIGH_CONFIDENCE)
    expect(signals.join(' ')).not.toContain('confidence')
  })

  it('surfaces a candidate-set ambiguity', () => {
    const signals = deriveUncertaintySignals(
      recommendationWith({
        is_ambiguous: true,
        ambiguity: {
          ambiguity_type: 'candidate_set',
          candidate_diplotypes: ['*1/*2'],
          candidate_phenotypes: ['normal'],
          recommendation_action: 'present_candidates_for_clinical_review',
        },
      }),
      { confidence: 'ambiguous', isAmbiguous: true },
    )
    expect(signals.join(' ')).toContain('candidate set')
  })

  it('surfaces an ambiguity the paired call reported but /recommend did not', () => {
    const signals = deriveUncertaintySignals(G2_RECOMMENDATION, {
      confidence: 'ambiguous',
      isAmbiguous: true,
    })
    expect(signals.join(' ')).toContain('not a single confident call')
  })

  it('surfaces interaction disclosures', () => {
    const signals = deriveUncertaintySignals(
      recommendationWith({ interaction_warnings: ['weak inhibitor disclosed only'] }),
      HIGH_CONFIDENCE,
    )
    expect(signals.join(' ')).toContain('1 interaction disclosure(s)')
  })

  it('surfaces sparse ancestry coverage but not fully covered ancestry', () => {
    const sparse = deriveUncertaintySignals(
      recommendationWith({
        ancestry_coverage: {
          self_reported_ancestry: 'East Asian',
          status: 'sparse',
          detail: ['Reference allele frequency data for this diplotype is sparse.'],
        },
      }),
      HIGH_CONFIDENCE,
    )
    expect(sparse.join(' ')).toContain('Sparse reference data')

    const covered = deriveUncertaintySignals(
      recommendationWith({
        ancestry_coverage: {
          self_reported_ancestry: 'European',
          status: 'covered',
          detail: ['Reference allele frequency data for this ancestry group are available.'],
        },
      }),
      HIGH_CONFIDENCE,
    )
    expect(covered).toEqual([])
  })

  it('surfaces a sourced declination and a missing evidence classification', () => {
    expect(
      deriveUncertaintySignals(
        recommendationWith({
          recommendation_action: 'no_recommendation',
          evidence_level: 'No recommendation',
        }),
        HIGH_CONFIDENCE,
      ).join(' '),
    ).toContain('declines to recommend')

    expect(
      deriveUncertaintySignals(
        recommendationWith({ evidence_level: '' }),
        HIGH_CONFIDENCE,
      ).join(' '),
    ).toContain('No evidence classification')
  })

  it('surfaces missing provenance as a limitation, not as a neutral absence', () => {
    const signals = deriveUncertaintySignals(
      recommendationWith({ evidence_sources: [], reasoning_path: [] }),
      HIGH_CONFIDENCE,
    )
    expect(signals.join(' ')).toContain('cannot be traced to a sourced reference row')
    expect(signals.join(' ')).toContain('cannot be audited from this response')
  })

  it('surfaces a non-resolved effective state', () => {
    const signals = deriveUncertaintySignals(
      recommendationWith({ effective_state: 'indeterminate_genotype' }),
      HIGH_CONFIDENCE,
    )
    expect(signals.join(' ')).toContain('indeterminate_genotype')
  })
})
