import { renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { FetchLike } from '../api/client'
import { createVedaApi } from '../api/vedaClient'
import { useRecommendationWorkflow } from '../state/useRecommendationWorkflow'
import type { WorkflowInputs } from '../state/useRecommendationWorkflow'
import {
  AMBIGUOUS_DIPLOTYPE_BODY,
  AMBIGUOUS_RECOMMENDATION_BODY,
  CONFLICTING_SOURCE_BODY,
  DIPLOTYPE_NORMAL,
  G2_RECOMMENDATION,
  INSUFFICIENT_DATA_BODY,
  INVALID_INPUT_BODY,
  UNSUPPORTED_RECOMMENDATION_BODY,
  fakeFetch,
  recommendationWith,
  requestPath,
} from './fixtures'

const BASE_URL = 'http://api.test/api/v1'

const COMPLETE_INPUTS: WorkflowInputs = {
  gene: 'CYP2D6',
  genotypeInput: '*1/*2',
  targetDrug: 'codeine',
  indication: '',
  activeMedications: ['bupropion'],
  selfReportedAncestry: '',
}

function apiWith(fetchImpl: FetchLike) {
  return createVedaApi({ baseUrl: BASE_URL, fetchImpl, timeoutMs: 2000 })
}

function route(body: unknown, status = 200) {
  return () => ({ status, body })
}

it('does not send a request until the required selections are present', async () => {
  const fetchImpl = fakeFetch({
    '/recommend': route(G2_RECOMMENDATION),
    '/diplotype': route(DIPLOTYPE_NORMAL),
  })
  const api = apiWith(fetchImpl)
  const { result } = renderHook(() =>
    useRecommendationWorkflow(
      { ...COMPLETE_INPUTS, genotypeInput: '', activeMedications: [] },
      api,
    ),
  )

  await waitFor(() => expect(result.current.state.status).toBe('empty'))
  const state = result.current.state
  if (state.status !== 'empty') throw new Error('unreachable')
  expect(state.missing).toEqual(['genotype_input'])
  expect(fetchImpl.calls).toHaveLength(0)
})

it('never issues a request for a pristine form (idle, not an error)', async () => {
  const fetchImpl = fakeFetch({})
  const api = apiWith(fetchImpl)
  const { result } = renderHook(() =>
    useRecommendationWorkflow(
      {
        gene: '',
        genotypeInput: '',
        targetDrug: '',
        indication: '',
        activeMedications: [],
        selfReportedAncestry: '',
      },
      api,
    ),
  )

  await new Promise((resolve) => setTimeout(resolve, 400))
  expect(result.current.state.status).toBe('idle')
  expect(fetchImpl.calls).toHaveLength(0)
})

it('exposes an explicit loading state and then a recommendation_available state', async () => {
  let release: (() => void) | undefined
  const gate = new Promise<void>((resolve) => {
    release = resolve
  })

  const fetchImpl: FetchLike = async (input) => {
    const path = requestPath(input)
    await gate
    const body = path.endsWith('/recommend') ? G2_RECOMMENDATION : DIPLOTYPE_NORMAL
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })
  }

  const api = apiWith(fetchImpl)
  const { result } = renderHook(() => useRecommendationWorkflow(COMPLETE_INPUTS, api))
  expect(result.current.state.status).toBe('idle')

  // Debounce elapses -> the request is in flight.
  await waitFor(() => expect(result.current.state.status).toBe('loading'), { timeout: 3000 })
  expect(result.current.state.status).not.toBe('recommendation_available')

  release?.()

  await waitFor(() => expect(result.current.state.status).toBe('recommendation_available'), {
    timeout: 3000,
  })
  const state = result.current.state
  if (state.status !== 'recommendation_available') throw new Error('unreachable')
  // genetic and effective phenotype are distinct, separately-carried values.
  expect(state.data.genetic_phenotype).toBe('normal')
  expect(state.data.effective_phenotype).toBe('poor')
  expect(state.genetic?.status).toBe('resolved')
})

it('sends only the documented request fields, omitting unset optional ones', async () => {
  const fetchImpl = fakeFetch({
    '/recommend': route(G2_RECOMMENDATION),
    '/diplotype': route(DIPLOTYPE_NORMAL),
  })
  const api = apiWith(fetchImpl)
  const { result } = renderHook(() => useRecommendationWorkflow(COMPLETE_INPUTS, api))

  await waitFor(() => expect(result.current.state.status).toBe('recommendation_available'))

  const recommendCall = fetchImpl.calls.find((call) => call.path === '/recommend')
  expect(recommendCall?.body).toEqual({
    gene: 'CYP2D6',
    genotype_input: '*1/*2',
    target_drug: 'codeine',
    active_medications: ['bupropion'],
  })
  expect(recommendCall?.body).not.toHaveProperty('indication')
  expect(recommendCall?.body).not.toHaveProperty('self_reported_ancestry')

  // The confidence badge needs /diplotype: `confidence` is not on /recommend.
  expect(fetchImpl.calls.some((call) => call.path === '/diplotype')).toBe(true)
})

describe('every clinical API outcome maps to its own UI state', () => {
  const scenarios: Array<{
    name: string
    recommend: { status: number; body: unknown }
    diplotype?: { status: number; body: unknown }
    expected: string
  }> = [
    {
      name: 'valid recommendation',
      recommend: { status: 200, body: G2_RECOMMENDATION },
      expected: 'recommendation_available',
    },
    {
      name: 'no_recommendation (sourced declination)',
      recommend: {
        status: 200,
        body: recommendationWith({
          recommendation_action: 'no_recommendation',
          evidence_level: 'No recommendation',
        }),
      },
      expected: 'no_recommendation',
    },
    {
      name: 'ambiguous (structured 422)',
      recommend: { status: 422, body: AMBIGUOUS_RECOMMENDATION_BODY },
      diplotype: { status: 422, body: AMBIGUOUS_DIPLOTYPE_BODY },
      expected: 'ambiguous',
    },
    {
      name: 'unsupported (404)',
      recommend: { status: 404, body: UNSUPPORTED_RECOMMENDATION_BODY },
      expected: 'unsupported',
    },
    {
      name: 'insufficient_data (422)',
      recommend: { status: 422, body: INSUFFICIENT_DATA_BODY },
      expected: 'insufficient_evidence',
    },
    {
      name: 'conflicting_source_data (409)',
      recommend: { status: 409, body: CONFLICTING_SOURCE_BODY },
      expected: 'conflict',
    },
    {
      name: 'validation error (400 invalid_input)',
      recommend: { status: 400, body: INVALID_INPUT_BODY },
      expected: 'validation_error',
    },
  ]

  for (const scenario of scenarios) {
    it(`maps ${scenario.name} to ${scenario.expected}`, async () => {
      const fetchImpl = fakeFetch({
        '/recommend': route(scenario.recommend.body, scenario.recommend.status),
        '/diplotype': route(
          scenario.diplotype?.body ?? DIPLOTYPE_NORMAL,
          scenario.diplotype?.status ?? 200,
        ),
      })

      const api = apiWith(fetchImpl)
      const { result } = renderHook(() => useRecommendationWorkflow(COMPLETE_INPUTS, api))

      await waitFor(() => expect(result.current.state.status).toBe(scenario.expected), {
        timeout: 3000,
      })
    })
  }
})

it('reports a network failure as an unknown result and retry succeeds', async () => {
  let attempt = 0
  const fetchImpl: FetchLike = async (input) => {
    attempt += 1
    if (attempt <= 2) throw new TypeError('Failed to fetch')
    const path = requestPath(input)
    const body = path.endsWith('/recommend') ? G2_RECOMMENDATION : DIPLOTYPE_NORMAL
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })
  }

  const api = apiWith(fetchImpl)
  const { result } = renderHook(() => useRecommendationWorkflow(COMPLETE_INPUTS, api))

  await waitFor(() => expect(result.current.state.status).toBe('network_error'), { timeout: 3000 })
  const failed = result.current.state
  if (failed.status !== 'network_error') throw new Error('unreachable')
  expect(failed.retryable).toBe(true)
  expect(failed.failureKind).toBe('network')

  result.current.retry()

  await waitFor(() => expect(result.current.state.status).toBe('recommendation_available'), {
    timeout: 3000,
  })
})

it('settles when a caller passes a freshly built inputs object on every render', async () => {
  // The `empty` path calls setState directly, so if the recompute effect were
  // keyed on the inputs object's IDENTITY, an inline literal would re-fire the
  // effect on every render (setState → render → new object → effect → setState)
  // and lock the page up. The hook must settle.
  const fetchImpl = fakeFetch({
    '/recommend': route(G2_RECOMMENDATION),
    '/diplotype': route(DIPLOTYPE_NORMAL),
  })
  const api = apiWith(fetchImpl)
  const { result } = renderHook(() =>
    useRecommendationWorkflow({ ...COMPLETE_INPUTS, genotypeInput: '', activeMedications: [] }, api),
  )

  await waitFor(() => expect(result.current.state.status).toBe('empty'))
  const state = result.current.state
  if (state.status !== 'empty') throw new Error('unreachable')
  expect(state.missing).toEqual(['genotype_input'])
  expect(fetchImpl.calls).toHaveLength(0)
})

it('recomputes on a medication change and never leaves the stale answer in place', async () => {
  const normalAfterRemoval = recommendationWith({
    effective_phenotype: 'normal',
    effective_activity_score: 2,
    phenoconversion_applied: false,
    contributing_edges: [],
  })

  let withMedication = true
  const fetchImpl: FetchLike = async (input) => {
    const path = requestPath(input)
    const body = path.endsWith('/recommend')
      ? withMedication
        ? G2_RECOMMENDATION
        : normalAfterRemoval
      : DIPLOTYPE_NORMAL
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })
  }

  const api = apiWith(fetchImpl)
  const { result, rerender } = renderHook(
    (inputs: WorkflowInputs) => useRecommendationWorkflow(inputs, api),
    { initialProps: COMPLETE_INPUTS },
  )

  await waitFor(() => expect(result.current.state.status).toBe('recommendation_available'))
  const first = result.current.state
  if (first.status !== 'recommendation_available') throw new Error('unreachable')
  expect(first.data.effective_phenotype).toBe('poor')

  // Remove the strong inhibitor: the answer must be recomputed, and the genetic
  // phenotype must be unchanged across the two calls (G10).
  withMedication = false
  rerender({ ...COMPLETE_INPUTS, activeMedications: [] })

  await waitFor(
    () => {
      const state = result.current.state
      if (state.status !== 'recommendation_available') throw new Error('not settled')
      expect(state.data.effective_phenotype).toBe('normal')
    },
    { timeout: 3000 },
  )

  const second = result.current.state
  if (second.status !== 'recommendation_available') throw new Error('unreachable')
  expect(second.data.genetic_phenotype).toBe(first.data.genetic_phenotype)
})

it('never lets a slow, superseded answer overwrite the newer one', async () => {
  // The dangerous ordering: the reader changes the medication list while the
  // first query is still in flight, so the FIRST response arrives LAST, carrying
  // a phenotype computed from a medication list that no longer exists. Showing
  // it would put a stale clinical value beside a live input.
  const normalForNoMedications = recommendationWith({
    effective_phenotype: 'normal',
    effective_activity_score: 2,
    phenoconversion_applied: false,
    contributing_edges: [],
  })

  // The first query (the one carrying bupropion) is held open; the second is not.
  let recommendCalls = 0
  let releaseFirst: (() => void) | undefined
  const blocked = new Promise<void>((resolve) => {
    releaseFirst = resolve
  })

  const fetchImpl: FetchLike = async (input, init) => {
    const path = requestPath(input)
    const json = (body: unknown) =>
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    if (path.endsWith('/diplotype')) return json(DIPLOTYPE_NORMAL)

    recommendCalls += 1
    const sent = JSON.parse(String(init?.body ?? '{}')) as { active_medications?: string[] }
    if (sent.active_medications?.includes('bupropion')) {
      await blocked
      return json(G2_RECOMMENDATION) // 'poor' — computed WITH bupropion
    }
    return json(normalForNoMedications) // 'normal' — the current selection
  }

  const api = apiWith(fetchImpl)
  const { result, rerender } = renderHook(
    (inputs: WorkflowInputs) => useRecommendationWorkflow(inputs, api),
    { initialProps: COMPLETE_INPUTS },
  )

  // Wait until the first query is genuinely in flight before changing the
  // selection, so the two requests really do overlap.
  await waitFor(() => expect(recommendCalls).toBe(1), { timeout: 3000 })

  // The second query is issued while the first is still open, and settles.
  rerender({ ...COMPLETE_INPUTS, activeMedications: [] })
  await waitFor(
    () => {
      const state = result.current.state
      if (state.status !== 'recommendation_available') throw new Error('not settled')
      expect(state.data.effective_phenotype).toBe('normal')
    },
    { timeout: 3000 },
  )
  expect(recommendCalls).toBe(2)

  // Now let the superseded response land, and give its continuation time to run
  // before asserting: the point of the test is that it arrives AND is discarded.
  releaseFirst?.()
  await new Promise((resolve) => setTimeout(resolve, 50))

  const settled = result.current.state
  if (settled.status !== 'recommendation_available') throw new Error('unreachable')
  expect(settled.data.effective_phenotype).toBe('normal')
  expect(settled.data.contributing_edges).toEqual([])
})
