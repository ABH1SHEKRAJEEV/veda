/**
 * API failure taxonomy.
 *
 * A failed request is a *typed clinical outcome*, not an exception: the API's
 * status-code taxonomy (API_SPEC.md) distinguishes "structurally wrong request"
 * from "unsupported combination" from "ambiguous" from "insufficient evidence",
 * and the UI must render each of those differently. Losing that distinction by
 * collapsing everything into one thrown Error would force the UI to guess which
 * state it is in.
 *
 * `message` is ALWAYS a safe, user-facing string:
 *  - taken verbatim from the server's generic `{error, message}` body when one
 *    is present (the server already guarantees it contains no stack trace,
 *    filesystem path, database text or environment value — API_SPEC.md), or
 *  - a fixed client-side constant when the response is unparseable/absent.
 * It is never a raw exception representation.
 */
import type { AmbiguityType, RecommendationAction } from '../types/api'

export type ApiFailureKind =
  /** `fetch` rejected: offline, DNS failure, CORS refusal, connection refused. */
  | 'network'
  /** The request exceeded the configured timeout and was aborted. */
  | 'timeout'
  /** A 2xx response whose body did not match the documented contract. */
  | 'malformed_response'
  /** 400/422 `invalid_input` — structurally wrong request or value outside the vocabulary. */
  | 'validation'
  /** 422 structured ambiguity body — candidate set / indeterminate, never a recommendation. */
  | 'ambiguous'
  /** 404 `unsupported_combination` — no sourced reference row exists. */
  | 'unsupported'
  /** 409 `conflicting_source_data` — the reference data itself is disputed. */
  | 'conflict'
  /** 422 `indication_required` — the pair has indication-specific CPIC branches. */
  | 'indication_required'
  /** 422 `insufficient_data` — interaction identified but not resolvable with sourced rules. */
  | 'insufficient_data'
  /** 5xx — unexpected server failure. */
  | 'internal'
  /** Any other non-2xx response that does not match the documented contract. */
  | 'http'

export const SAFE_MESSAGES: Record<ApiFailureKind, string> = {
  network:
    'Could not reach the VEDA API. Check that the backend is running and that this origin is allowed by its CORS configuration.',
  timeout:
    'The VEDA API did not respond in time. The result is unknown — please retry.',
  malformed_response:
    'The VEDA API returned a response that does not match the documented contract. No clinical result could be read from it.',
  validation: 'The request was rejected as invalid. Check the selected values and try again.',
  ambiguous:
    'The diplotype could not be resolved with confidence. Clinical confirmation is required.',
  unsupported:
    'No sourced reference data exists for this combination, so no result can be returned.',
  conflict:
    'The reference data carries a conflict for this combination and has not been adjudicated.',
  indication_required:
    'This gene/drug pair has indication-specific guideline branches; an indication is required.',
  insufficient_data:
    'An active medication interacts with the queried gene, but the effect cannot be resolved with the sourced rules.',
  internal: 'The VEDA API reported an internal error. No clinical result was produced.',
  http: 'The request could not be completed.',
}

/** Structured ambiguity carried by a 422 response (DATA_MODEL_ADDENDUM.md §1). */
export interface AmbiguityPayload {
  ambiguityType: AmbiguityType | null
  candidateDiplotypes: string[]
  candidatePhenotypes: string[]
  recommendationAction: RecommendationAction | null
  /** `/diplotype`'s legacy candidate list (`ambiguous_alternatives`). */
  ambiguousAlternatives: string[]
  /** Server prose describing the ambiguity (safe, generic). */
  message: string
}

export interface ApiSuccess<T> {
  readonly ok: true
  readonly data: T
  readonly status: number
}

export interface ApiFailure {
  readonly ok: false
  readonly kind: ApiFailureKind
  /** HTTP status, or `null` when no response was received (network/timeout). */
  readonly status: number | null
  /** Safe, displayable message. */
  readonly message: string
  /** Raw server error code when the body carried one (e.g. `invalid_input`). */
  readonly errorCode?: string
  /** Present only when `kind === 'ambiguous'`. */
  readonly ambiguity?: AmbiguityPayload
}

export type ApiResult<T> = ApiSuccess<T> | ApiFailure

/** A retry is meaningful only for transient transport/server failures. */
export function isRetryable(failure: ApiFailure): boolean {
  return (
    failure.kind === 'network' ||
    failure.kind === 'timeout' ||
    failure.kind === 'internal' ||
    failure.kind === 'malformed_response'
  )
}

/**
 * Compact, safe rendering of a server `message` field.
 *
 * The server contract already forbids leaking detail, but this is defence in
 * depth: only the `message` string is ever surfaced, control characters are
 * stripped, and it is capped so a hostile/oversized body cannot be used to
 * inject a wall of text into the UI (engineering rule 7: treat all clinical
 * data as sensitive).
 */
export function sanitizeServerMessage(raw: unknown): string | null {
  if (typeof raw !== 'string') return null
  // eslint-disable-next-line no-control-regex
  const cleaned = raw.replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ').trim()
  if (!cleaned) return null
  return cleaned.length > 400 ? `${cleaned.slice(0, 397)}...` : cleaned
}
