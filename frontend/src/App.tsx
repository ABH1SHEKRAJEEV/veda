/**
 * VEDA application shell.
 *
 * Layout follows the clinical chain, and every panel is numbered so the stage of
 * the reasoning is never ambiguous:
 *
 *   Step 1 patient / genotype input      Step 5 phenoconversion → effective phenotype
 *   Step 2 genetic result                Step 6 recommendation, evidence & uncertainty
 *   Step 3 prescription context
 *   Step 4 active medications
 *
 * Holds only UI selection state; every clinical value on the page comes from the
 * API through `useRecommendationWorkflow`. There is no client-side computation
 * of a phenotype, an activity score or a recommendation anywhere in this tree.
 *
 * Recomputation is automatic: any selection change re-runs the workflow, so
 * adding or removing a medication never leaves a stale cascade or a stale
 * recommendation on screen (UI_SPEC.md "Live Recompute Behavior").
 */
import { useMemo, useState } from 'react'

import { env } from './config/env'
import { ErrorBoundary } from './components/ErrorBoundary'
import { GeneticResultPanel } from './components/GeneticResultPanel'
import { MedicationList } from './components/MedicationList'
import { PatientPanel } from './components/PatientPanel'
import { PhenoconversionPanel } from './components/PhenoconversionPanel'
import { PrototypeBanner } from './components/PrototypeBanner'
import { RecommendationCard } from './components/RecommendationCard'
import { ScopeDisclosurePanel } from './components/ScopeDisclosurePanel'
import { StatePanel } from './components/StatePanel'
import { TargetDrugPanel } from './components/TargetDrugPanel'
import { WhatIfPanel } from './components/WhatIfPanel'
import { buildRequest, useRecommendationWorkflow } from './state/useRecommendationWorkflow'
import { cascadeQueryState } from './state/cascadeGraph'
import {
  describeState,
  isSettled,
  type SettledWorkflowState,
  type WorkflowState,
} from './state/workflowState'

type AnswerState = Extract<
  WorkflowState,
  { status: 'recommendation_available' | 'no_recommendation' | 'ambiguous' }
>

function isAnswerState(state: WorkflowState): state is AnswerState {
  return (
    state.status === 'recommendation_available' ||
    state.status === 'no_recommendation' ||
    state.status === 'ambiguous'
  )
}

/**
 * The last settled state — `null` while a recompute is in flight.
 *
 * The workflow keeps the superseded state in `loading.previous`, but it is
 * deliberately NOT rendered: a medication list that has already changed makes
 * every previous phenotype a stale clinical value, and displaying it beside a
 * live input would invite exactly the misreading this interface exists to
 * prevent. During a recompute every clinical value is withdrawn and the
 * computing state is shown instead.
 */
function settledState(state: WorkflowState): SettledWorkflowState | null {
  return isSettled(state) ? state : null
}

/**
 * Assembly of the Step 5 (phenoconversion) payload.
 *
 * Every clinical value comes from the settled API response when there is one;
 * otherwise only the genetic layer (which the diplotype call produced) is
 * carried, and the effective side stays explicitly absent. Nothing is filled in
 * from anywhere else.
 */
function phenoconversionProps(state: WorkflowState, gene: string, medications: readonly string[]) {
  const settled = settledState(state)
  const genetic = settled?.genetic ?? null
  const geneticPhenotype = genetic?.status === 'resolved' ? genetic.geneticPhenotype : null

  const data =
    settled?.status === 'recommendation_available' || settled?.status === 'no_recommendation'
      ? settled.data
      : null

  return {
    gene: data?.gene ?? gene,
    geneticPhenotype: data?.genetic_phenotype ?? geneticPhenotype,
    effectivePhenotype: data?.effective_phenotype ?? null,
    effectiveState: data?.effective_state ?? null,
    geneticActivityScore: data?.genetic_activity_score ?? null,
    effectiveActivityScore: data?.effective_activity_score ?? null,
    edges: data?.contributing_edges ?? [],
    warnings: data?.interaction_warnings ?? [],
    evidenceSources: data?.evidence_sources ?? [],
    activeMedications: medications,
    recommendationAction: data?.recommendation_action ?? null,
    queryState: cascadeQueryState(state.status, data?.effective_state ?? null),
  }
}

/** The current 200 payload, when there is one to compare the baseline against. */
function currentAnswer(state: WorkflowState) {
  const settled = settledState(state)
  if (
    settled?.status === 'recommendation_available' ||
    settled?.status === 'no_recommendation'
  ) {
    return settled.data
  }
  return null
}

/**
 * Visually hidden live region announcing the current clinical state.
 * Keeps screen-reader users informed of a recompute without moving focus.
 */
function StatusAnnouncer({ state }: { readonly state: WorkflowState }) {
  return (
    <p className="sr-only" role="status" aria-live="polite" data-testid="status-announcer">
      Current result state: {describeState(state.status)}.
    </p>
  )
}

export default function App() {
  const [gene, setGene] = useState('')
  const [genotypeInput, setGenotypeInput] = useState('')
  const [targetDrug, setTargetDrug] = useState('')
  const [indication, setIndication] = useState('')
  const [medications, setMedications] = useState<readonly string[]>([])
  const [ancestry, setAncestry] = useState('')

  const workflowInputs = useMemo(
    () => ({
      gene,
      genotypeInput,
      targetDrug,
      indication,
      activeMedications: medications,
      selfReportedAncestry: ancestry,
    }),
    [gene, genotypeInput, targetDrug, indication, medications, ancestry],
  )

  const { state, retry } = useRecommendationWorkflow(workflowInputs)

  // The request is rebuilt here (it is a pure function of the selection) so the
  // what-if panel can ask the same question with an emptied medication list.
  const request = useMemo(() => buildRequest(workflowInputs), [workflowInputs])
  const genetic = settledState(state)?.genetic ?? null
  const phenoconversion = phenoconversionProps(state, gene, medications)
  const comparisonBaseline = currentAnswer(state)
  const recomputing = state.status === 'loading'

  const handleGeneChange = (next: string) => {
    // Gene-scoped selections must not survive a gene change: the reference
    // whitelists are per-gene, so a carried-over diplotype or medication would
    // produce a guaranteed validation error.
    setGene(next)
    setGenotypeInput('')
    setTargetDrug('')
    setIndication('')
    setMedications([])
  }

  const handleTargetDrugChange = (next: string) => {
    setTargetDrug(next)
    setIndication('')
  }

  return (
    <div className="app">
      <header className="app__header">
        <h1>VEDA — Variant &amp; Enzyme Drug-response Analytics</h1>
        <p className="muted">
          Pharmacogenomic clinical decision support prototype. Results are computed live by the API;
          no sample, cached or fallback clinical output is displayed.
        </p>
        <PrototypeBanner />
        {env.warnings.length > 0 ? (
          <div role="alert" data-testid="env-warnings">
            {env.warnings.map((warning) => (
              <p key={warning}>{warning}</p>
            ))}
          </div>
        ) : null}
      </header>

      <main className="app__main" aria-label="VEDA clinical workflow">
        <ErrorBoundary>
          <StatusAnnouncer state={state} />

          <div className="column column--input">
            <PatientPanel
              gene={gene}
              genotypeInput={genotypeInput}
              ancestry={ancestry}
              onGeneChange={handleGeneChange}
              onGenotypeChange={setGenotypeInput}
              onAncestryChange={setAncestry}
            />

            <GeneticResultPanel
              gene={gene}
              genotypeInput={genotypeInput}
              genetic={genetic}
              status={state.status}
            />

            <TargetDrugPanel
              gene={gene}
              targetDrug={targetDrug}
              indication={indication}
              onTargetDrugChange={handleTargetDrugChange}
              onIndicationChange={setIndication}
            />

            <MedicationList
              gene={gene}
              selected={medications}
              recomputing={recomputing}
              onAdd={(medication) => setMedications((current) => [...current, medication])}
              onRemove={(medication) =>
                setMedications((current) => current.filter((item) => item !== medication))
              }
              onClear={() => setMedications([])}
            />
          </div>

          <div className="column column--result" aria-busy={recomputing}>
            <PhenoconversionPanel {...phenoconversion} />

            {isAnswerState(state) ? (
              <RecommendationCard state={state} />
            ) : (
              <StatePanel state={state} onRetry={retry} />
            )}

            <WhatIfPanel request={request} current={comparisonBaseline} />
          </div>
        </ErrorBoundary>

        <ScopeDisclosurePanel />
      </main>
    </div>
  )
}
