/**
 * What-if baseline comparison (Prompt 10 §5/§6).
 *
 * Asks the SAME authoritative engine the SAME question with the medication list
 * emptied. There is no second implementation of the clinical logic in
 * JavaScript: the baseline is whatever `/recommend` returns for an empty
 * `active_medications` list, classified by the same state machine as the main
 * request.
 *
 * Two deliberate differences from the main workflow:
 *  - It is ON DEMAND. A baseline is only fetched once the user asks to compare,
 *    so a normal recompute does not pay for a second request (Prompt 10 §9).
 *  - It calls `/recommend` only. `/diplotype` is not re-called, because the
 *    baseline shares the identical genotype — `genetic_phenotype` is defined as
 *    medication-independent (AGENTS.md Rule #4), so re-fetching it would be a
 *    redundant call, not an extra check.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import type { RecommendRequest } from '../types/api'
import { vedaApi, type VedaApi } from '../api/vedaClient'
import { classifyOutcome, missingInputs, type WorkflowState } from './workflowState'

export const BASELINE_DEBOUNCE_MS = 300

/** The same request with the medication list emptied — the genetic baseline run. */
export function baselineRequest(request: RecommendRequest): RecommendRequest {
  return { ...request, active_medications: [] }
}

export interface BaselineComparison {
  readonly state: WorkflowState
  readonly retry: () => void
}

export function useBaselineComparison(
  request: RecommendRequest,
  enabled: boolean,
  api: VedaApi = vedaApi,
): BaselineComparison {
  const [state, setState] = useState<WorkflowState>({ status: 'idle' })
  const runIdRef = useRef(0)

  // Latest-ref so a caller passing an inline API object cannot re-fire the
  // effect on every render.
  const apiRef = useRef(api)
  useEffect(() => {
    apiRef.current = api
  }, [api])

  // The memo is keyed on the request's PRIMITIVE fields, never on the object's
  // identity. Keying on identity would let a caller that passes an inline object
  // literal re-fire the effect on every render (setState → render → new
  // object → effect → setState), which never settles and locks up the page.
  // `active_medications` is deliberately NOT a dependency: emptying it is what
  // makes this the baseline run, and that is `baselineRequest`'s job alone.
  const { gene, genotype_input, target_drug, indication, self_reported_ancestry } = request
  const baseline = useMemo(
    () =>
      baselineRequest({
        gene,
        genotype_input,
        target_drug,
        active_medications: [],
        ...(indication ? { indication } : {}),
        ...(self_reported_ancestry ? { self_reported_ancestry } : {}),
      }),
    [gene, genotype_input, target_drug, indication, self_reported_ancestry],
  )

  const run = useCallback((current: RecommendRequest) => {
    const runId = (runIdRef.current += 1)
    setState({ status: 'loading', request: current, previous: null })
    void (async () => {
      const recommendation = await apiRef.current.recommend(current)
      if (runId !== runIdRef.current) return
      setState(
        classifyOutcome({
          request: current,
          recommendation,
          // The genetic layer is intentionally not re-fetched; it belongs to the
          // main workflow and is identical for this genotype.
          genetic: null,
          receivedAt: Date.now(),
        }),
      )
    })()
  }, [])

  useEffect(() => {
    if (!enabled) {
      // Disabling invalidates any in-flight baseline so a late response cannot
      // land after the user turned the comparison off.
      runIdRef.current += 1
      setState({ status: 'idle' })
      return
    }

    const missing = missingInputs(baseline)
    if (missing.length > 0) {
      runIdRef.current += 1
      setState({ status: 'empty', missing })
      return
    }

    const timer = setTimeout(() => run(baseline), BASELINE_DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [enabled, baseline, run])

  const retry = useCallback(() => {
    if (!enabled) return
    run(baseline)
  }, [enabled, baseline, run])

  return { state, retry }
}
