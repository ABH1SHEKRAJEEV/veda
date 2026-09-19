/**
 * The page's clinical workflow hook.
 *
 * Every input change triggers a FULL recompute against the real API (UI_SPEC.md
 * "Live Recompute Behavior" — no stale state, no cached recommendation).
 *
 * Two calls are made per recompute, and both are required by the contract:
 *   - POST /recommend  → genetic + effective phenotype, recommendation, cascade edges
 *   - POST /diplotype  → `confidence`, which exists on /diplotype ONLY
 *                        (DATA_MODEL_ADDENDUM.md §6.2). Deriving the confidence
 *                        badge from recommendation prose instead would be a
 *                        frontend-only reinterpretation of the contract.
 *
 * No demo/fallback clinical data exists anywhere in this path: if the API does
 * not answer, the state is a failure state (Prompt 8 §6).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import type { RecommendRequest } from '../types/api'
import { vedaApi, type VedaApi } from '../api/vedaClient'
import {
  classifyOutcome,
  isSettled,
  missingInputs,
  type WorkflowState,
} from './workflowState'

/** Debounce so a burst of changes produces one recompute, per UI_SPEC.md. */
export const RECOMPUTE_DEBOUNCE_MS = 300

export interface WorkflowInputs {
  readonly gene: string
  readonly genotypeInput: string
  readonly targetDrug: string
  /** Only meaningful for pairs with indication-specific branches. */
  readonly indication: string
  /** Perpetrator medications only — never the target drug (API_SPEC.md). */
  readonly activeMedications: readonly string[]
  /** Disclosure-only; never alters clinical fields (PRIVACY.md). */
  readonly selfReportedAncestry: string
}

export interface RecommendationWorkflow {
  readonly state: WorkflowState
  /** Re-issue the current request immediately (used by error retry actions). */
  readonly retry: () => void
}

export function buildRequest(inputs: WorkflowInputs): RecommendRequest {
  const request: RecommendRequest = {
    gene: inputs.gene.trim(),
    genotype_input: inputs.genotypeInput.trim(),
    target_drug: inputs.targetDrug.trim(),
    active_medications: inputs.activeMedications.map((medication) => medication.trim()),
  }
  const indication = inputs.indication.trim()
  if (indication) request.indication = indication
  const ancestry = inputs.selfReportedAncestry.trim()
  if (ancestry) request.self_reported_ancestry = ancestry
  return request
}

export function useRecommendationWorkflow(
  inputs: WorkflowInputs,
  api: VedaApi = vedaApi,
): RecommendationWorkflow {
  const { gene, genotypeInput, targetDrug, indication, selfReportedAncestry } = inputs
  // Join keeps the memo dependency a primitive while still reacting to
  // add/remove (whose order the API itself treats as irrelevant).
  const medicationsKey = inputs.activeMedications.join('\u0000')

  const request = useMemo(
    () =>
      buildRequest({
        gene,
        genotypeInput,
        targetDrug,
        indication,
        activeMedications: medicationsKey ? medicationsKey.split('\u0000') : [],
        selfReportedAncestry,
      }),
    [gene, genotypeInput, targetDrug, indication, medicationsKey, selfReportedAncestry],
  )

  const [state, setState] = useState<WorkflowState>({ status: 'idle' })
  const runIdRef = useRef(0)

  // The API handle is held in a ref so `run` stays identity-stable. If `run`
  // depended on the `api` prop directly, a caller passing an inline object
  // (e.g. a test helper) would re-create `run`, re-fire the effect and loop.
  const apiRef = useRef(api)
  useEffect(() => {
    apiRef.current = api
  }, [api])

  const run = useCallback((current: RecommendRequest) => {
    const runId = (runIdRef.current += 1)
    setState((previous) => ({
      status: 'loading',
      request: current,
      previous: isSettled(previous) ? previous : null,
    }))

    void (async () => {
      const [recommendation, genetic] = await Promise.all([
        apiRef.current.recommend(current),
        apiRef.current.resolveDiplotype({
          gene: current.gene,
          genotype_input: current.genotype_input,
        }),
      ])
      // A newer recompute superseded this one — its answer must not be shown.
      if (runId !== runIdRef.current) return
      setState(
        classifyOutcome({ request: current, recommendation, genetic, receivedAt: Date.now() }),
      )
    })()
  }, [])

  const retry = useCallback(() => {
    const missing = missingInputs(request)
    if (missing.length > 0) {
      setState({ status: 'empty', missing })
      return
    }
    run(request)
  }, [request, run])

  useEffect(() => {
    const missing = missingInputs(request)
    if (missing.length > 0) {
      // Invalidate any in-flight recompute: a request built from inputs that no
      // longer satisfy the form must never land in the UI.
      runIdRef.current += 1
      setState((previous) => {
        // A pristine, untouched form is `idle`, not an error: nothing has been
        // asked yet. Once anything has been selected, the missing fields are a
        // real, actionable `empty` state.
        if (previous.status === 'idle' && isPristine(request)) return previous
        return { status: 'empty', missing }
      })
      return
    }

    const timer = setTimeout(() => run(request), RECOMPUTE_DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [request, run])

  return { state, retry }
}

function isPristine(request: RecommendRequest): boolean {
  return (
    !request.gene &&
    !request.genotype_input &&
    !request.target_drug &&
    request.active_medications.length === 0 &&
    !request.indication &&
    !request.self_reported_ancestry
  )
}
