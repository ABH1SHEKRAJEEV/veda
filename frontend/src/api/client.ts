/**
 * Centralized VEDA API client.
 *
 * Responsibilities (Prompt 8 §3) — and nothing else:
 *   - base URL configuration (from the environment, never hardcoded secrets)
 *   - request serialization
 *   - response parsing + contract validation (Zod)
 *   - HTTP / validation / ambiguity / network / timeout error classification
 *   - safe, displayable error messages
 *
 * Components never call `fetch` directly; they consume the typed endpoint
 * functions in `vedaClient.ts`, which consume this class.
 */
import type { z } from 'zod'

import type { RecommendationAction } from '../types/api'
import { API_TIMEOUT_MS } from '../config/env'
import {
  type ApiFailure,
  type ApiFailureKind,
  type ApiResult,
  type AmbiguityPayload,
  SAFE_MESSAGES,
  sanitizeServerMessage,
} from './errors'

export type FetchLike = (input: string, init: RequestInit) => Promise<Response>

export interface ApiClientOptions {
  /**
   * Base URL: a same-origin path (`/api/v1`, the default — see config/env.ts)
   * or an absolute URL when the API is on a different origin.
   */
  baseUrl: string
  timeoutMs?: number
  /** Injectable for tests; defaults to the global `fetch`. */
  fetchImpl?: FetchLike
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isRecommendationAction(value: unknown): value is RecommendationAction {
  return (
    value === 'recommendation_provided' ||
    value === 'no_recommendation' ||
    value === 'present_candidates_for_clinical_review'
  )
}

function joinUrl(baseUrl: string, path: string): string {
  return `${baseUrl.replace(/\/+$/, '')}/${path.replace(/^\/+/, '')}`
}

function classificationFor(status: number, body: Record<string, unknown>): ApiFailureKind {
  // The structured ambiguity body is checked first: it is the one 422 whose
  // shape is NOT the generic {error, message} contract.
  if (status === 422 && body.is_ambiguous === true) return 'ambiguous'

  const code = typeof body.error === 'string' ? body.error : undefined

  if (code === 'invalid_input' && (status === 400 || status === 422)) return 'validation'
  if (code === 'indication_required' && status === 422) return 'indication_required'
  if (code === 'insufficient_data' && status === 422) return 'insufficient_data'

  // Only *our* documented 404/409 shapes are classified as unsupported/conflict.
  // A bare proxy 404 (`{"detail":"Not Found"}`) is not evidence that the
  // combination is unsupported, and classifying it as such would tell a
  // clinician that VEDA has no reference row when in fact the request never
  // reached VEDA — so it stays a generic failure instead.
  if (status === 404 && code === 'unsupported_combination') return 'unsupported'
  if (status === 409 && code === 'conflicting_source_data') return 'conflict'

  if (status >= 500) return 'internal'
  return 'http'
}

function ambiguityFrom(body: Record<string, unknown>, message: string): AmbiguityPayload {
  const strings = (value: unknown): string[] =>
    Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []

  return {
    ambiguityType:
      body.ambiguity_type === 'indeterminate' || body.ambiguity_type === 'candidate_set'
        ? body.ambiguity_type
        : null,
    candidateDiplotypes: strings(body.candidate_diplotypes),
    candidatePhenotypes: strings(body.candidate_phenotypes),
    recommendationAction: isRecommendationAction(body.recommendation_action)
      ? body.recommendation_action
      : null,
    ambiguousAlternatives: strings(body.ambiguous_alternatives),
    message,
  }
}

export class VedaApiClient {
  private readonly baseUrl: string
  private readonly timeoutMs: number
  private readonly fetchImpl: FetchLike

  constructor(options: ApiClientOptions) {
    this.baseUrl = options.baseUrl
    this.timeoutMs = options.timeoutMs ?? API_TIMEOUT_MS
    this.fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init))
  }

  /**
   * POST `body` to `path` and validate the 2xx body against `schema`.
   *
   * Never throws for an API/transport failure — every outcome is a typed
   * `ApiResult` so the caller's state machine has an explicit branch for it.
   */
  async post<T>(path: string, body: unknown, schema: z.ZodType<T>): Promise<ApiResult<T>> {
    const url = joinUrl(this.baseUrl, path)
    const controller = new AbortController()
    let timedOut = false
    const timer = setTimeout(() => {
      timedOut = true
      controller.abort()
    }, this.timeoutMs)

    let response: Response
    try {
      response = await this.fetchImpl(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: JSON.stringify(body),
        signal: controller.signal,
        // Same-origin credentials are not used; the API is stateless and the
        // frontend must never attach ambient credentials to clinical requests.
        credentials: 'omit',
        mode: 'cors',
      })
    } catch (error) {
      if (timedOut || (error instanceof Error && error.name === 'AbortError')) {
        return this.failure('timeout', null)
      }
      return this.failure('network', null)
    } finally {
      clearTimeout(timer)
    }

    const raw = await this.readJson(response)

    if (!response.ok) {
      const record = isRecord(raw) ? raw : {}
      const serverMessage = sanitizeServerMessage(record.message)
      const kind = classificationFor(response.status, record)
      // A 5xx with no readable body is NOT the generic "request could not be
      // completed" case: the request reached something and that something
      // failed. In development this is the shape a dead dev-proxy produces
      // (Vite answers 500 with an empty body when the backend is unreachable),
      // so the message must not imply the request itself was bad — and it must
      // not imply any clinical result either.
      const message =
        serverMessage ??
        (kind === 'internal' ? SAFE_MESSAGES.internal : SAFE_MESSAGES.http)
      const code = typeof record.error === 'string' ? record.error : undefined
      const failure: ApiFailure = {
        ok: false,
        kind,
        status: response.status,
        message,
        ...(code ? { errorCode: code } : {}),
        ...(kind === 'ambiguous' ? { ambiguity: ambiguityFrom(record, message) } : {}),
      }
      return failure
    }

    const parsed = schema.safeParse(raw)
    if (!parsed.success) {
      return this.failure('malformed_response', response.status)
    }

    return { ok: true, data: parsed.data, status: response.status }
  }

  private async readJson(response: Response): Promise<unknown> {
    let text: string
    try {
      text = await response.text()
    } catch {
      return undefined
    }
    if (!text.trim()) return undefined
    try {
      return JSON.parse(text) as unknown
    } catch {
      return undefined
    }
  }

  private failure(kind: ApiFailureKind, status: number | null): ApiFailure {
    return { ok: false, kind, status, message: SAFE_MESSAGES[kind] }
  }
}

/**
 * App-wide client instance.
 *
 * Built from the environment at module load; see `src/config/env.ts` for the
 * fail-fast guard that keeps a Supabase service-role key out of the bundle.
 */
export function createApiClient(options: ApiClientOptions): VedaApiClient {
  return new VedaApiClient(options)
}
