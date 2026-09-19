/**
 * useBaselineComparison tests (Prompt 10 §5/§6/§9).
 *
 * The hook must (a) never call anything the main workflow would not, (b) reuse
 * the same classifier so a baseline failure is a clinical state rather than a
 * thrown exception, and (c) discard a late baseline once the user turns the
 * comparison off, so no stale comparison can appear under a fresh result.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { FetchLike } from '../api/client'
import { createVedaApi } from '../api/vedaClient'
import { BASELINE_DEBOUNCE_MS, baselineRequest, useBaselineComparison } from '../state/useBaselineComparison'
import type { RecommendRequest } from '../types/api'
import { G2_RECOMMENDATION, fakeFetch, recommendationWith } from './fixtures'

const BASE_URL = 'http://api.test/api/v1'

const REQUEST: RecommendRequest = {
  gene: 'CYP2D6',
  genotype_input: '*1/*2',
  target_drug: 'codeine',
  active_medications: ['bupropion'],
}

function apiWith(fetchImpl: FetchLike) {
  return createVedaApi({ baseUrl: BASE_URL, fetchImpl, timeoutMs: 2000 })
}

describe('baselineRequest', () => {
  it('empties the medication list and changes nothing else', () => {
    const baseline = baselineRequest({
      ...REQUEST,
      indication: 'analgesia',
      self_reported_ancestry: 'european',
    })
    expect(baseline).toEqual({
      ...REQUEST,
      indication: 'analgesia',
      self_reported_ancestry: 'european',
      active_medications: [],
    })
  })
})

describe('useBaselineComparison', () => {
  it('stays idle and sends nothing while the comparison is off', async () => {
    const fetchImpl = fakeFetch({ '/recommend': { status: 200, body: G2_RECOMMENDATION } })
    const { result } = renderHook(() => useBaselineComparison(REQUEST, false, apiWith(fetchImpl)))

    await new Promise((resolve) => setTimeout(resolve, BASELINE_DEBOUNCE_MS + 100))
    expect(result.current.state.status).toBe('idle')
    expect(fetchImpl.calls).toHaveLength(0)
  })

  it('reports an incomplete selection instead of asking the API', async () => {
    const fetchImpl = fakeFetch({ '/recommend': { status: 200, body: G2_RECOMMENDATION } })
    const { result } = renderHook(() =>
      useBaselineComparison({ ...REQUEST, target_drug: '' }, true, apiWith(fetchImpl)),
    )

    await waitFor(() => expect(result.current.state.status).toBe('empty'))
    expect(fetchImpl.calls).toHaveLength(0)
  })

  it('sends exactly one request for an enabled baseline and classifies the outcome', async () => {
    const fetchImpl = fakeFetch({
      '/recommend': {
        status: 200,
        body: recommendationWith({ effective_phenotype: 'normal', contributing_edges: [] }),
      },
    })
    const { result } = renderHook(() => useBaselineComparison(REQUEST, true, apiWith(fetchImpl)))

    await waitFor(() => expect(result.current.state.status).toBe('recommendation_available'))
    expect(fetchImpl.calls).toHaveLength(1)
    expect(fetchImpl.calls[0]!.path).toBe('/recommend')
    expect(fetchImpl.calls[0]!.body).toMatchObject({ active_medications: [] })
  })

  it('classifies a declined baseline as no_recommendation, not as a failure', async () => {
    const fetchImpl = fakeFetch({
      '/recommend': {
        status: 200,
        body: recommendationWith({ recommendation_action: 'no_recommendation' }),
      },
    })
    const { result } = renderHook(() => useBaselineComparison(REQUEST, true, apiWith(fetchImpl)))

    await waitFor(() => expect(result.current.state.status).toBe('no_recommendation'))
  })

  it('classifies a transport failure as an unknown answer', async () => {
    const fetchImpl = fakeFetch({
      '/recommend': { status: 503, body: { error: 'unavailable', message: 'down' } },
    })
    const { result } = renderHook(() => useBaselineComparison(REQUEST, true, apiWith(fetchImpl)))

    await waitFor(() => expect(result.current.state.status).toBe('network_error'))
  })

  it('discards an in-flight baseline when the comparison is turned off', async () => {
    let release: (() => void) | null = null
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    const fetchImpl: FetchLike = async () => {
      await gate
      return new Response(JSON.stringify(G2_RECOMMENDATION), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }

    const { result, rerender } = renderHook(
      ({ enabled }: { enabled: boolean }) => useBaselineComparison(REQUEST, enabled, apiWith(fetchImpl)),
      { initialProps: { enabled: true } },
    )

    await waitFor(() => expect(result.current.state.status).toBe('loading'))
    rerender({ enabled: false })
    await waitFor(() => expect(result.current.state.status).toBe('idle'))

    await act(async () => {
      release?.()
      await gate
    })
    // The late 200 must not resurrect a comparison the user switched off.
    expect(result.current.state.status).toBe('idle')
  })
})
