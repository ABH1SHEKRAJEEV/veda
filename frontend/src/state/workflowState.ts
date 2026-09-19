/**
 * Clinical workflow state model (Prompt 8 §5).
 *
 * The page state is the *clinical state of the answer*, not "did the request
 * succeed". `success` is deliberately NOT a catch-all here:
 *
 *   idle                  no request has been made yet
 *   empty                 required inputs are not selected yet — nothing was asked
 *   loading               a request is in flight (the previous settled state is kept)
 *   recommendation_available  a 200 whose action actually recommends a dose
 *   no_recommendation     a 200 whose action declines to recommend (do NOT present a dose)
 *   ambiguous             a 422 structured ambiguity — candidate set, no recommendation
 *   unsupported           a 404 — no sourced reference row exists
 *   insufficient_evidence a 422 `insufficient_data` — interaction unresolved, no definite phenotype
 *   indication_required   a 422 `indication_required` — a branch must be chosen
 *   conflict              a 409 — the reference data itself is disputed
 *   validation_error      a 400/422 `invalid_input` — the request was structurally wrong
 *   network_error         transport/timeout/server failure — the answer is UNKNOWN
 *
 * The classifier below is pure and order-defined, so it is unit-testable
 * without React and cannot be subtly re-ordered by a component.
 */
import { isRetryable } from '../api/errors'
import type { AmbiguityPayload, ApiFailureKind, ApiResult } from '../api/errors'
import type { DiplotypeResponse, RecommendRequest, RecommendationResponse } from '../types/api'
import { isActionableRecommendation } from '../types/domain'
import { isIndicationRequired } from '../reference/options'

export const EMPTY_AMBIGUITY: AmbiguityPayload = {
  ambiguityType: null,
  candidateDiplotypes: [],
  candidatePhenotypes: [],
  recommendationAction: null,
  ambiguousAlternatives: [],
  message: '',
}

// ---------------------------------------------------------------------------
// Genetic (base) layer — from POST /diplotype
// ---------------------------------------------------------------------------

/**
 * The genetic layer is kept separate from the recommendation layer because
 * `confidence` exists on `/diplotype` only (DATA_MODEL_ADDENDUM.md §6.2), and
 * because AGENTS.md Rule #4 forbids merging the genetic phenotype with the
 * medication-adjusted one.
 */
export type GeneticLayer =
  | {
      readonly status: 'resolved'
      readonly diplotype: string
      readonly geneticPhenotype: string
      readonly confidence: string
      readonly reasoningPath: readonly string[]
    }
  | { readonly status: 'ambiguous'; readonly ambiguity: AmbiguityPayload }
  | { readonly status: 'unsupported'; readonly message: string }
  /** The diplotype call itself could not be classified (transport/server failure). */
  | { readonly status: 'unavailable'; readonly message: string }

export function deriveGeneticLayer(
  result: ApiResult<DiplotypeResponse> | null,
): GeneticLayer | null {
  if (result === null) return null
  if (result.ok) {
    return {
      status: 'resolved',
      diplotype: result.data.diplotype,
      geneticPhenotype: result.data.genetic_phenotype,
      confidence: result.data.confidence,
      reasoningPath: result.data.reasoning_path,
    }
  }
  if (result.kind === 'ambiguous') {
    return { status: 'ambiguous', ambiguity: result.ambiguity ?? EMPTY_AMBIGUITY }
  }
  if (result.kind === 'unsupported') {
    return { status: 'unsupported', message: result.message }
  }
  return { status: 'unavailable', message: result.message }
}

// ---------------------------------------------------------------------------
// Settled states
// ---------------------------------------------------------------------------

interface SettledCommon {
  /** The exact request that produced this state — used for retry and display. */
  readonly request: RecommendRequest
  readonly receivedAt: number
  /** Genetic layer from the paired /diplotype call, when one was made. */
  readonly genetic: GeneticLayer | null
}

export interface RecommendationAvailableState extends SettledCommon {
  readonly status: 'recommendation_available'
  readonly data: RecommendationResponse
}

export interface NoRecommendationState extends SettledCommon {
  readonly status: 'no_recommendation'
  readonly data: RecommendationResponse
}

export interface AmbiguousState extends SettledCommon {
  readonly status: 'ambiguous'
  readonly gene: string
  readonly targetDrug: string
  readonly ambiguity: AmbiguityPayload
}

export interface UnsupportedState extends SettledCommon {
  readonly status: 'unsupported'
  readonly message: string
}

export interface InsufficientEvidenceState extends SettledCommon {
  readonly status: 'insufficient_evidence'
  readonly message: string
}

export interface IndicationRequiredState extends SettledCommon {
  readonly status: 'indication_required'
  readonly message: string
}

export interface ConflictState extends SettledCommon {
  readonly status: 'conflict'
  readonly message: string
}

export interface ValidationErrorState extends SettledCommon {
  readonly status: 'validation_error'
  readonly message: string
  readonly errorCode?: string
}

export interface NetworkErrorState extends SettledCommon {
  readonly status: 'network_error'
  readonly message: string
  /** Preserved so the UI can state *why* (timeout vs offline vs server error). */
  readonly failureKind: ApiFailureKind
  readonly retryable: boolean
}

export type SettledWorkflowState =
  | RecommendationAvailableState
  | NoRecommendationState
  | AmbiguousState
  | UnsupportedState
  | InsufficientEvidenceState
  | IndicationRequiredState
  | ConflictState
  | ValidationErrorState
  | NetworkErrorState

export type MissingInput = 'gene' | 'genotype_input' | 'target_drug' | 'indication'

export type WorkflowState =
  | { readonly status: 'idle' }
  | { readonly status: 'empty'; readonly missing: readonly MissingInput[] }
  | {
      readonly status: 'loading'
      readonly request: RecommendRequest
      /** Retained so the UI never blanks out a previously valid clinical answer while recomputing. */
      readonly previous: SettledWorkflowState | null
    }
  | SettledWorkflowState

/** True for every state that carries an answer (as opposed to asking/in-flight). */
export function isSettled(state: WorkflowState): state is SettledWorkflowState {
  return (
    state.status !== 'idle' && state.status !== 'empty' && state.status !== 'loading'
  )
}

/** True when the state carries a recommendation whose action permits dosing. */
export function hasActionableRecommendation(
  state: WorkflowState,
): state is RecommendationAvailableState {
  return state.status === 'recommendation_available'
}

// ---------------------------------------------------------------------------
// Input completeness (usability only — the server remains authoritative)
// ---------------------------------------------------------------------------

/**
 * Which required fields are still missing.
 *
 * This checks PRESENCE ONLY. It deliberately does not check vocabulary
 * membership against `src/reference/options.ts`: those lists are a snapshot of
 * the committed seed data, and rejecting a value the server would accept
 * because the snapshot is stale is exactly the drift AGENTS.md Rule #8 warns
 * about. An out-of-vocabulary value is rejected by the API and surfaces as
 * `validation_error`.
 */
export function missingInputs(request: RecommendRequest): readonly MissingInput[] {
  const missing: MissingInput[] = []
  if (!request.gene?.trim()) missing.push('gene')
  if (!request.genotype_input?.trim()) missing.push('genotype_input')
  if (!request.target_drug?.trim()) missing.push('target_drug')
  if (request.gene && request.target_drug && isIndicationRequired(request.gene, request.target_drug)) {
    if (!request.indication?.trim()) missing.push('indication')
  }
  return missing
}

// ---------------------------------------------------------------------------
// Classifier
// ---------------------------------------------------------------------------

export interface ClassifyInput {
  readonly request: RecommendRequest
  readonly recommendation: ApiResult<RecommendationResponse>
  readonly genetic: ApiResult<DiplotypeResponse> | null
  /** Injected for deterministic tests; defaults to `Date.now()`. */
  readonly receivedAt?: number
}

/**
 * Map a completed `/recommend` call (plus its paired `/diplotype` call) onto
 * exactly one settled clinical state.
 *
 * Precedence is fixed and documented:
 *   1. The clinical classification of the `/recommend` failure. It is the
 *      authority: a 404/409/422 means the answer genuinely is unsupported,
 *      disputed, ambiguous or indeterminate, and no transport result may
 *      upgrade that into a recommendation.
 *   2. Anything else (network, timeout, malformed body, 5xx, unmapped status)
 *      is `network_error`: the answer is UNKNOWN, and the UI must say so
 *      rather than show a blank "success".
 *   3. A 2xx is split by `recommendation_action` — `no_recommendation` is NOT
 *      the same state as a dosing recommendation (API_SPEC.md).
 */
export function classifyOutcome(input: ClassifyInput): SettledWorkflowState {
  const { request, recommendation } = input
  const receivedAt = input.receivedAt ?? Date.now()
  const genetic = deriveGeneticLayer(input.genetic)
  const common = { request, receivedAt, genetic }

  if (!recommendation.ok) {
    const failure = recommendation
    switch (failure.kind) {
      case 'ambiguous':
        return {
          ...common,
          status: 'ambiguous',
          gene: request.gene,
          targetDrug: request.target_drug,
          ambiguity: failure.ambiguity ?? EMPTY_AMBIGUITY,
        }
      case 'unsupported':
        return { ...common, status: 'unsupported', message: failure.message }
      case 'insufficient_data':
        return { ...common, status: 'insufficient_evidence', message: failure.message }
      case 'indication_required':
        return { ...common, status: 'indication_required', message: failure.message }
      case 'conflict':
        return { ...common, status: 'conflict', message: failure.message }
      case 'validation':
        return {
          ...common,
          status: 'validation_error',
          message: failure.message,
          ...(failure.errorCode ? { errorCode: failure.errorCode } : {}),
        }
      default:
        return {
          ...common,
          status: 'network_error',
          message: failure.message,
          failureKind: failure.kind,
          retryable: isRetryable(failure),
        }
    }
  }

  const data = recommendation.data
  if (!isActionableRecommendation(data.recommendation_action)) {
    return { ...common, status: 'no_recommendation', data }
  }
  return { ...common, status: 'recommendation_available', data }
}

/** Human-readable state name — used for tests, logs and accessible labels. */
export function describeState(status: WorkflowState['status']): string {
  switch (status) {
    case 'idle':
      return 'No request yet'
    case 'empty':
      return 'Incomplete input'
    case 'loading':
      return 'Computing'
    case 'recommendation_available':
      return 'Dosing recommendation available'
    case 'no_recommendation':
      return 'No dosing recommendation'
    case 'ambiguous':
      return 'Ambiguous diplotype'
    case 'unsupported':
      return 'Unsupported combination'
    case 'insufficient_evidence':
      return 'Insufficient evidence'
    case 'indication_required':
      return 'Indication required'
    case 'conflict':
      return 'Conflicting source data'
    case 'validation_error':
      return 'Invalid input'
    case 'network_error':
      return 'Request failed'
  }
}
