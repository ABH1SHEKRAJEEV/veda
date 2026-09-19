/**
 * Typed endpoint functions — the only place the frontend knows about URL paths.
 *
 * Every function returns `ApiResult<T>`: a 2xx success carries the parsed,
 * contract-validated body, and every failure carries a typed `ApiFailure`.
 * Nothing here fabricates a clinical value, and nothing here swallows a
 * non-2xx response into an empty success (Prompt 8 §6).
 */
import { env } from '../config/env'
import {
  type DiplotypeResponse,
  DiplotypeResponseSchema,
  type PhenoconvertResponse,
  PhenoconvertResponseSchema,
  type RecommendationResponse,
  RecommendationResponseSchema,
  type DiplotypeRequest,
  type PhenoconvertRequest,
  type RecommendRequest,
} from '../types/api'
import { VedaApiClient, type ApiClientOptions } from './client'
import type { ApiResult } from './errors'

export interface VedaApi {
  /** POST /diplotype — genotype → diplotype + base (genetic) phenotype + confidence. */
  resolveDiplotype(request: DiplotypeRequest): Promise<ApiResult<DiplotypeResponse>>
  /** POST /phenoconvert — genetic phenotype + medications → effective phenotype. */
  phenoconvert(request: PhenoconvertRequest): Promise<ApiResult<PhenoconvertResponse>>
  /** POST /recommend — full pipeline: genotype + medications → dosing recommendation. */
  recommend(request: RecommendRequest): Promise<ApiResult<RecommendationResponse>>
}

export function createVedaApi(options?: Partial<ApiClientOptions>): VedaApi {
  const client = new VedaApiClient({
    baseUrl: options?.baseUrl ?? env.apiBaseUrl,
    ...(options?.timeoutMs !== undefined ? { timeoutMs: options.timeoutMs } : {}),
    ...(options?.fetchImpl ? { fetchImpl: options.fetchImpl } : {}),
  })

  return {
    resolveDiplotype: (request) => client.post('/diplotype', request, DiplotypeResponseSchema),
    phenoconvert: (request) => client.post('/phenoconvert', request, PhenoconvertResponseSchema),
    recommend: (request) => client.post('/recommend', request, RecommendationResponseSchema),
  }
}

/** The application-wide API instance. */
export const vedaApi: VedaApi = createVedaApi()
