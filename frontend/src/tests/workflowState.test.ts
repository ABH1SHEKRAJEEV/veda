import { describe, expect, it } from 'vitest'

import type { ApiFailure, ApiFailureKind, ApiResult } from '../api/errors'
import type { DiplotypeResponse, RecommendationResponse } from '../types/api'
import {
  classifyOutcome,
  deriveGeneticLayer,
  describeState,
  isSettled,
  missingInputs,
} from '../state/workflowState'
import { DIPLOTYPE_NORMAL, G2_RECOMMENDATION, recommendationWith } from './fixtures'

const REQUEST = {
  gene: 'CYP2D6',
  genotype_input: '*1/*2',
  target_drug: 'codeine',
  active_medications: ['bupropion'],
}

function failure(kind: ApiFailureKind, overrides: Partial<ApiFailure> = {}): ApiFailure {
  return { ok: false, kind, status: 422, message: 'server message', ...overrides }
}

function ok<T>(data: T): ApiResult<T> {
  return { ok: true, data, status: 200 }
}

function classify(recommendation: ApiResult<RecommendationResponse>, diplotype: ApiResult<DiplotypeResponse> | null = ok(DIPLOTYPE_NORMAL)) {
  return classifyOutcome({ request: REQUEST, recommendation, genetic: diplotype, receivedAt: 1 })
}

describe('classifyOutcome — a 2xx is split by recommendation_action, never treated as one "success"', () => {
  it('reports recommendation_available for recommendation_provided', () => {
    const state = classify(ok(G2_RECOMMENDATION))
    expect(state.status).toBe('recommendation_available')
  })

  it('reports no_recommendation when the sourced row declines to recommend', () => {
    const state = classify(
      ok(recommendationWith({ recommendation_action: 'no_recommendation', evidence_level: 'No recommendation' })),
    )
    expect(state.status).toBe('no_recommendation')
    expect(state.status).not.toBe('recommendation_available')
  })

  it('reports recommendation_available (with the candidate set) when candidates converge', () => {
    const state = classify(
      ok(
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
      ),
    )
    expect(state.status).toBe('recommendation_available')
  })
})

describe('classifyOutcome — clinical failure states keep their distinct meaning', () => {
  const cases: Array<{ kind: ApiFailureKind; expected: string }> = [
    { kind: 'unsupported', expected: 'unsupported' },
    { kind: 'insufficient_data', expected: 'insufficient_evidence' },
    { kind: 'indication_required', expected: 'indication_required' },
    { kind: 'conflict', expected: 'conflict' },
    { kind: 'validation', expected: 'validation_error' },
  ]

  for (const testCase of cases) {
    it(`maps ${testCase.kind} to ${testCase.expected}`, () => {
      const state = classify(failure(testCase.kind))
      expect(state.status).toBe(testCase.expected)
    })
  }

  it('maps a structured ambiguity to the ambiguous state with its candidate set', () => {
    const state = classify(
      failure('ambiguous', {
        ambiguity: {
          ambiguityType: 'indeterminate',
          candidateDiplotypes: ['*1/*22'],
          candidatePhenotypes: ['indeterminate'],
          recommendationAction: 'no_recommendation',
          ambiguousAlternatives: ['*1/*22'],
          message: 'phase unresolved',
        },
      }),
    )
    expect(state.status).toBe('ambiguous')
    if (state.status !== 'ambiguous') throw new Error('unreachable')
    expect(state.ambiguity.candidateDiplotypes).toEqual(['*1/*22'])
    expect(state.ambiguity.recommendationAction).toBe('no_recommendation')
  })

  it('treats transport/server failures as an UNKNOWN answer, not a clinical state', () => {
    for (const kind of ['network', 'timeout', 'malformed_response', 'internal', 'http'] as const) {
      const state = classify(failure(kind))
      expect(state.status).toBe('network_error')
      if (state.status !== 'network_error') throw new Error('unreachable')
      expect(state.failureKind).toBe(kind)
    }
  })

  it('marks only transient failures as retryable', () => {
    const retryable = classify(failure('timeout', { status: null }))
    const notRetryable = classify(failure('validation'))
    expect(retryable.status).toBe('network_error')
    expect(notRetryable.status).toBe('validation_error')
    if (retryable.status !== 'network_error') throw new Error('unreachable')
    expect(retryable.retryable).toBe(true)
  })

  it('never upgrades a clinical failure into a recommendation when the diplotype call succeeded', () => {
    const state = classify(failure('unsupported'), ok(DIPLOTYPE_NORMAL))
    expect(state.status).toBe('unsupported')
    if (state.status !== 'unsupported') throw new Error('unreachable')
    // The genetic layer is still available and is kept separate.
    expect(state.genetic?.status).toBe('resolved')
  })
})

describe('deriveGeneticLayer', () => {
  it('returns null when no diplotype call was made', () => {
    expect(deriveGeneticLayer(null)).toBeNull()
  })

  it('carries confidence, which exists on /diplotype only', () => {
    expect(deriveGeneticLayer(ok(DIPLOTYPE_NORMAL))).toMatchObject({
      status: 'resolved',
      confidence: 'high',
      geneticPhenotype: 'normal',
    })
  })

  it('represents ambiguity without asserting a phenotype', () => {
    const layer = deriveGeneticLayer(
      failure('ambiguous', {
        ambiguity: {
          ambiguityType: 'candidate_set',
          candidateDiplotypes: ['*1/*2', '*1/*4'],
          candidatePhenotypes: ['normal', 'intermediate'],
          recommendationAction: 'present_candidates_for_clinical_review',
          ambiguousAlternatives: ['*1/*2', '*1/*4'],
          message: 'phase unresolved',
        },
      }),
    )
    expect(layer?.status).toBe('ambiguous')
  })
})

describe('missingInputs — presence only, never vocabulary re-validation', () => {
  it('is empty for a complete CYP2D6 request', () => {
    expect(missingInputs(REQUEST)).toEqual([])
  })

  it('requires an indication for an indication-branched pair', () => {
    expect(
      missingInputs({
        gene: 'CYP2C19',
        genotype_input: '*1/*2',
        target_drug: 'clopidogrel',
        active_medications: [],
      }),
    ).toEqual(['indication'])
  })

  it('does not require an indication for a single-branch pair', () => {
    expect(missingInputs(REQUEST)).not.toContain('indication')
  })

  it('reports every absent required field', () => {
    expect(
      missingInputs({ gene: '', genotype_input: '', target_drug: '', active_medications: [] }),
    ).toEqual(['gene', 'genotype_input', 'target_drug'])
  })

  it('does not reject a value outside the local snapshot (the server is authoritative)', () => {
    // "*9/*9" is not in the committed star_alleles snapshot for this gene, but
    // the client must send it and let the API answer (404/400), because the
    // snapshot can be stale and a local block would be a fabricated verdict.
    expect(
      missingInputs({
        gene: 'CYP2D6',
        genotype_input: '*9/*9',
        target_drug: 'codeine',
        active_medications: ['not-in-the-list'],
      }),
    ).toEqual([])
  })
})

describe('state helpers', () => {
  it('treats idle/empty/loading as unsettled', () => {
    expect(isSettled({ status: 'idle' })).toBe(false)
    expect(isSettled({ status: 'empty', missing: ['gene'] })).toBe(false)
    expect(isSettled({ status: 'loading', request: REQUEST, previous: null })).toBe(false)
    expect(isSettled(classify(ok(G2_RECOMMENDATION)))).toBe(true)
  })

  it('describes every state without a catch-all "success"', () => {
    const descriptions = [
      'idle',
      'empty',
      'loading',
      'recommendation_available',
      'no_recommendation',
      'ambiguous',
      'unsupported',
      'insufficient_evidence',
      'indication_required',
      'conflict',
      'validation_error',
      'network_error',
    ].map((status) => describeState(status as never))
    expect(new Set(descriptions).size).toBe(descriptions.length)
    expect(descriptions).not.toContain('Success')
  })
})
