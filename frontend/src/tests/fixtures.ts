/**
 * Test fixtures and helpers.
 *
 * These are TEST DOUBLES that imitate documented API responses — they are never
 * imported by application code, and no component falls back to them (Prompt 8
 * §6 forbids demo data in the live path). The canonical clinical values used
 * here are the ones in backend/tests/GOLDEN_CASES.md so a contract change is
 * visible as a fixture mismatch.
 */
import type { DiplotypeResponse, FhirBundle, RecommendationResponse } from '../types/api'
import type { FetchLike } from '../api/client'
import rawFhirBundles from './fixtures/fhir-bundles.json'

export const G2_RECOMMENDATION: RecommendationResponse = {
  gene: 'CYP2D6',
  target_drug: 'codeine',
  diplotype: '*1/*2',
  genetic_phenotype: 'normal',
  genetic_activity_score: 2,
  effective_phenotype: 'poor',
  effective_activity_score: 0,
  phenoconversion_applied: true,
  effective_state: 'resolved',
  contributing_edges: [{ drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' }],
  interaction_warnings: [],
  recommendation:
    'Avoid codeine use because of possibility of diminished analgesia. If opioid use is warranted, consider a non-tramadol option.',
  evidence_level: 'Strong',
  recommendation_action: 'recommendation_provided',
  is_ambiguous: false,
  ambiguity: null,
  evidence_sources: [
    {
      kind: 'cpic_guideline',
      row_id: '4',
      source_class: 'cpic_guideline',
      citation: 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)',
      fields: {
        gene: 'CYP2D6',
        drug: 'codeine',
        phenotype: 'poor',
        indication: 'analgesia',
        evidence_level: 'Strong',
      },
    },
    {
      kind: 'enzyme_interaction_reference',
      row_id: '1',
      source_class: null,
      citation:
        'Flockhart Table classification (PMC12246248); CPIC 2021 codeine guideline explicitly instructs strong CYP2D6 inhibitor co-administration -> activity score 0 -> effective PM',
      fields: {
        drug: 'bupropion',
        enzyme: 'CYP2D6',
        interaction_type: 'inhibitor',
        strength: 'strong',
      },
    },
  ],
  // Transcribed verbatim from a live POST /api/v1/recommend response. The
  // entry shapes matter: the trace classifier keys on these literal prefixes,
  // so an invented shape here would test the UI against a trace the backend
  // never emits.
  reasoning_path: [
    'star_allele_reference seed data: gene=CYP2D6, diplotype=*1/*2, source=CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)',
    'enzyme_interaction_reference row id: 1 (drug=bupropion, enzyme=CYP2D6, type=inhibitor, strength=strong) — rule applied: activity_score = 0 (strong CYP2D6 inhibitor rule, CPIC 2021)',
    'phenoconversion result: gene=CYP2D6, genetic_phenotype=normal (preserved unchanged), genetic_activity_score=2, effective_state=resolved, effective_activity_score=0, effective_phenotype=poor, phenoconversion_applied=true',
    "cpic_guideline: indication not supplied; pair carries the single sourced indication 'analgesia' — lookup resolved to it (addendum §3)",
    "cpic_guideline row id: 4 (source_class=cpic_guideline) — recommendation selected from effective_phenotype='poor'; source: CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)",
  ],
}

export function recommendationWith(overrides: Partial<RecommendationResponse>): RecommendationResponse {
  return { ...G2_RECOMMENDATION, ...overrides }
}

export const DIPLOTYPE_NORMAL: DiplotypeResponse = {
  gene: 'CYP2D6',
  diplotype: '*1/*2',
  genetic_phenotype: 'normal',
  confidence: 'high',
  is_ambiguous: false,
  ambiguous_alternatives: [],
  reasoning_path: ['star_allele_reference seed data: gene=CYP2D6, diplotype=*1/*2'],
}

export function diplotypeWith(overrides: Partial<DiplotypeResponse>): DiplotypeResponse {
  return { ...DIPLOTYPE_NORMAL, ...overrides }
}

/** A 422 structured ambiguity body (addendum §1). */
/**
 * The candidate-set case (CYP2C19 *2/*17 + clopidogrel, ACS/PCI): a 200 whose
 * action is `present_candidates_for_clinical_review`, with a `recommendation
 * composer:` entry in the trace. Transcribed from a live response.
 */
export const CANDIDATE_SET_RESPONSE: RecommendationResponse = {
  gene: 'CYP2C19',
  target_drug: 'clopidogrel',
  diplotype: '*2/*17',
  genetic_phenotype: 'intermediate',
  genetic_activity_score: null,
  effective_phenotype: 'intermediate',
  effective_activity_score: null,
  phenoconversion_applied: false,
  effective_state: 'resolved',
  contributing_edges: [],
  interaction_warnings: [],
  recommendation:
    'Avoid standard dose (75 mg) clopidogrel if possible. Use prasugrel or ticagrelor at standard dose if no contraindication.',
  evidence_level: 'Strong',
  recommendation_action: 'present_candidates_for_clinical_review',
  is_ambiguous: true,
  ambiguity: {
    ambiguity_type: 'candidate_set',
    candidate_diplotypes: ['*2/*17'],
    candidate_phenotypes: ['intermediate (provisional)'],
    recommendation_action: 'present_candidates_for_clinical_review',
  },
  evidence_sources: [
    {
      kind: 'cpic_guideline',
      row_id: '15',
      source_class: 'cpic_guideline',
      citation:
        'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, ACS and/or PCI column). Strength raised from Moderate to Strong for IMs in the 2022 update.',
      fields: {
        gene: 'CYP2C19',
        drug: 'clopidogrel',
        phenotype: 'intermediate',
        indication: 'ACS/PCI',
        evidence_level: 'Strong',
      },
    },
  ],
  reasoning_path: [
    "star_allele_reference seed data: gene=CYP2C19, diplotype=*2/*17, source=CPIC 2022 Update (PMC9287492 Table 1). FLAGGED: a 2025 CPT study (ascpt.onlinelibrary.wiley.com/doi/full/10.1002/cpt.3378) found this classification is only 'provisionally' correct - the *17 increased-function allele may not fully compensate for *2 loss-of-function as assumed, and the study authors recommend revisiting this. Disclose this provisional status, do not present as settled.",
    'no active medication has a sourced enzyme_interaction_reference row for CYP2C19; no medication adjustment applies and the effective phenotype is the genetic phenotype',
    'phenoconversion result: gene=CYP2C19, genetic_phenotype=intermediate (preserved unchanged), genetic_activity_score=undefined, effective_state=resolved, effective_activity_score=undefined, effective_phenotype=intermediate, phenoconversion_applied=false',
    "cpic_guideline row id: 15 (source_class=cpic_guideline) — recommendation selected from effective_phenotype='intermediate'; source: CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, ACS and/or PCI column). Strength raised from Moderate to Strong for IMs in the 2022 update.",
    "recommendation composer: diplotype ambiguity_type='candidate_set' — candidate phenotypes ['intermediate (provisional)'] converge on 'intermediate' and agree with the selected effective_phenotype='intermediate'; candidate set presented for clinical review, never collapsed to a single confident answer (DATA_MODEL_ADDENDUM.md §1)",
  ],
}

/**
 * Ancestry-coverage fixtures, each transcribed from a live response for the
 * genotype/ancestry pair named. CYP2D6 *4/*4 has a printed frequency row for
 * European (sparse=false) and for East Asian (sparse=true); *1/*2 has no row
 * for either, which is the `no_data` case the reference data mostly produces.
 */
export const COVERED_ANCESTRY_RESPONSE: RecommendationResponse = recommendationWith({
  diplotype: '*4/*4',
  genetic_phenotype: 'poor',
  genetic_activity_score: 0,
  effective_phenotype: 'poor',
  effective_activity_score: 0,
  phenoconversion_applied: false,
  contributing_edges: [],
  ancestry_coverage: {
    self_reported_ancestry: 'European',
    status: 'covered',
    detail: [
      'Reference allele frequency data for this ancestry group are available for all alleles in this diplotype.',
    ],
  },
  reasoning_path: [
    'star_allele_reference seed data: gene=CYP2D6, diplotype=*4/*4, source=CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)',
    'no active medication has a sourced enzyme_interaction_reference row for CYP2D6; no medication adjustment applies and the effective phenotype is the genetic phenotype',
    'phenoconversion result: gene=CYP2D6, genetic_phenotype=poor (preserved unchanged), genetic_activity_score=0, effective_state=resolved, effective_activity_score=0, effective_phenotype=poor, phenoconversion_applied=false',
    "cpic_guideline row id: 4 (source_class=cpic_guideline) — recommendation selected from effective_phenotype='poor'; source: CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)",
    'ancestry flag: ancestry_allele_frequency row id: 1 (gene=CYP2D6, allele=*4, ancestry_group=European, is_data_sparse=false) — covered (source_class=ancestry_frequency_literature)',
  ],
})

export const SPARSE_ANCESTRY_RESPONSE: RecommendationResponse = recommendationWith({
  diplotype: '*4/*4',
  genetic_phenotype: 'poor',
  genetic_activity_score: 0,
  effective_phenotype: 'poor',
  effective_activity_score: 0,
  phenoconversion_applied: false,
  contributing_edges: [],
  ancestry_coverage: {
    self_reported_ancestry: 'East Asian',
    status: 'sparse',
    detail: [
      'Reference allele frequency data for this diplotype is sparse for the selected ancestry group. Interpret with caution.',
    ],
  },
  reasoning_path: [
    'ancestry flag: ancestry_allele_frequency row id: 3 (gene=CYP2D6, allele=*4, ancestry_group=East Asian, is_data_sparse=true) — sparse (source_class=ancestry_frequency_literature)',
  ],
})

export const NO_DATA_ANCESTRY_RESPONSE: RecommendationResponse = recommendationWith({
  ancestry_coverage: {
    self_reported_ancestry: 'East Asian',
    status: 'no_data',
    detail: [
      'No matching ancestry-frequency reference data are available for this allele/ancestry combination, so ancestry-based evidence coverage cannot be assessed for this result.',
    ],
  },
  reasoning_path: [
    'ancestry flag: no ancestry_allele_frequency row for gene=CYP2D6, allele=*1, ancestry_group=East Asian (source_class=ancestry_frequency_literature) — evidence coverage cannot be assessed; no frequency invented',
    'ancestry flag: no ancestry_allele_frequency row for gene=CYP2D6, allele=*2, ancestry_group=East Asian (source_class=ancestry_frequency_literature) — evidence coverage cannot be assessed; no frequency invented',
  ],
})

/** A 200 whose provenance is absent — the missing-evidence case. */
export const EMPTY_EVIDENCE_RESPONSE: RecommendationResponse = recommendationWith({
  evidence_sources: [],
  reasoning_path: [],
})

export const AMBIGUOUS_RECOMMENDATION_BODY = {
  gene: 'CYP2D6',
  target_drug: 'codeine',
  is_ambiguous: true,
  ambiguity_type: 'indeterminate',
  candidate_diplotypes: ['*1/*22'],
  candidate_phenotypes: ['indeterminate'],
  recommendation_action: 'no_recommendation',
  genetic_phenotype: null,
  effective_phenotype: null,
  recommendation: null,
  evidence_level: null,
  message:
    'Diplotype does not map to a defined phenotype category. No recommendation can be provided; clinical review required.',
}

export const AMBIGUOUS_DIPLOTYPE_BODY = {
  gene: 'CYP2D6',
  is_ambiguous: true,
  ambiguous_alternatives: ['*1/*22'],
  message:
    'Diplotype phase could not be resolved with available input. Clinical confirmation required.',
  ambiguity_type: 'indeterminate',
  candidate_diplotypes: ['*1/*22'],
  candidate_phenotypes: ['indeterminate'],
  recommendation_action: 'no_recommendation',
}

export const UNSUPPORTED_RECOMMENDATION_BODY = {
  gene: 'CYP2D6',
  target_drug: 'warfarin',
  genotype_input: '*1/*2',
  error: 'unsupported_combination',
  message:
    "No sourced guideline row for gene 'CYP2D6', drug 'warfarin', phenotype 'normal'. No recommendation can be composed without one.",
}

export const INSUFFICIENT_DATA_BODY = {
  error: 'insufficient_data',
  message:
    "An active medication interacts with the queried gene, but its effect cannot be resolved with the sourced reference rules: bupropion's moderate inhibition cannot be quantified. No definite effective phenotype and no dosing recommendation can be provided. Clinical review required.",
}

export const INDICATION_REQUIRED_BODY = {
  error: 'indication_required',
  message:
    "indication is required for gene 'CYP2C19' with drug 'clopidogrel' because the CPIC guideline has indication-specific branches.",
}

export const INVALID_INPUT_BODY = {
  error: 'invalid_input',
  message: "medication 'aspirin' is not in the enzyme-interaction reference whitelist for gene 'CYP2D6'.",
}

export const CONFLICTING_SOURCE_BODY = {
  error: 'conflicting_source_data',
  message:
    "Terbinafine's CYP2D6 inhibition strength is disputed across sources and has not been adjudicated. This interaction cannot be scored until resolved.",
}

// ---------------------------------------------------------------------------
// FHIR bundles (Prompt 12)
// ---------------------------------------------------------------------------

/**
 * Real `fhir_resource` bundles, captured from a live `POST /api/v1/recommend`
 * and stored verbatim in `fixtures/fhir-bundles.json`. They are NOT
 * hand-transcribed: the file is the API's own output, so a formatter change is
 * visible here as a diff rather than hidden behind a typed literal.
 *
 * Regenerate with the same `TestClient` calls the cases name (see
 * `backend/tests/test_fhir_output.py` for the equivalent backend assertions).
 */
const FHIR_BUNDLES = rawFhirBundles as Record<string, unknown>

/** key -> the captured bundle. Keys match `backend/tests/test_fhir_output.py`. */
export const FHIR_BUNDLE_POOR_NO_MEDS = FHIR_BUNDLES.poorNoMeds as FhirBundle
export const FHIR_BUNDLE_PHENOCONVERTED = FHIR_BUNDLES.phenoconverted as FhirBundle
export const FHIR_BUNDLE_NO_RECOMMENDATION = FHIR_BUNDLES.noRecommendation as FhirBundle
export const FHIR_BUNDLE_CANDIDATE_SET = FHIR_BUNDLES.candidateSet as FhirBundle
export const FHIR_BUNDLE_RANGE_SCORE = FHIR_BUNDLES.rangeScore as FhirBundle
export const FHIR_BUNDLE_SPARSE_ANCESTRY = FHIR_BUNDLES.sparseAncestry as FhirBundle

/** A recommendation response carrying one of the captured bundles. */
export function withFhirBundle(
  overrides: Partial<RecommendationResponse> = {},
  bundle: FhirBundle = FHIR_BUNDLE_PHENOCONVERTED,
): RecommendationResponse {
  return recommendationWith({ ...overrides, fhir_resource: bundle })
}

/**
 * Route-based fake `fetch`.
 *
 * Routes are keyed by request path (`/recommend`, `/diplotype`). A route may be
 * a static `{status, body}` or a function for per-test control (deferred
 * responses, transient failures).
 */
export type RouteResult = { status: number; body: unknown; rawText?: string }
export type RouteHandler = (init: RequestInit) => RouteResult | Promise<RouteResult>

/**
 * The path a stubbed `fetch` was called with.
 *
 * The API base is same-origin by default (`/api/v1` — see `src/config/env.ts`),
 * so the URL handed to `fetch` is relative and `new URL()` needs a base to parse
 * it. The base is arbitrary: these tests compare paths, never origins.
 */
export function requestPath(input: unknown): string {
  return new URL(String(input), 'http://localhost').pathname
}

export function fakeFetch(
  routes: Record<string, RouteResult | RouteHandler>,
): FetchLike & { calls: Array<{ path: string; body: unknown }> } {
  const calls: Array<{ path: string; body: unknown }> = []

  const impl: FetchLike = async (input, init) => {
    const pathname = requestPath(input)
    // Routes are keyed by endpoint path (`/recommend`); the real request URL
    // carries the configured base path (`/api/v1/recommend`).
    const path =
      Object.keys(routes).find((key) => pathname === key || pathname.endsWith(key)) ?? pathname
    calls.push({ path, body: init.body ? JSON.parse(String(init.body)) : undefined })

    const route = routes[path]
    if (!route) {
      return new Response(JSON.stringify({ detail: 'Not Found' }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      })
    }

    const result = typeof route === 'function' ? await route(init) : route
    const text = result.rawText ?? JSON.stringify(result.body)
    return new Response(text, {
      status: result.status,
      headers: { 'Content-Type': 'application/json' },
    })
  }

  return Object.assign(impl, { calls })
}
