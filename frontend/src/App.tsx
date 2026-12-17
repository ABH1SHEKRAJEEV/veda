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
 *
 * The prototype notice is a gate, not a banner: `isNoticeOpen` starts `true`, and
 * while it is open the page is `inert` and `aria-hidden` so nothing behind it can
 * be operated. Closing it hands focus to the workflow; the one-line caution in the
 * masthead reopens it.
 *
 * The Step 5+ pane doubles as a focused workspace. `isExpanded` moves that same
 * subtree to a fixed, viewport-filling position over the frame; it is a layout
 * change only, because no second copy is rendered. Every selection, the settled
 * API response and the cascade live in state above that subtree, so they survive
 * entering and leaving the workspace untouched.
 */
import { useEffect, useMemo, useRef, useState } from 'react'

import { env } from './config/env'
import { ClinicalWorkspaceBar } from './components/ClinicalWorkspaceBar'
import { ErrorBoundary } from './components/ErrorBoundary'
import { GeneticResultPanel } from './components/GeneticResultPanel'
import { MedicationList } from './components/MedicationList'
import { PatientPanel } from './components/PatientPanel'
import { PhenoconversionPanel } from './components/PhenoconversionPanel'
import { PrototypeNoticeDialog, PrototypeNoticeMarker } from './components/PrototypeNotice'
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
    targetDrug: data?.target_drug ?? null,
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
  const [isExpanded, setIsExpanded] = useState(false)
  // The prototype notice gates the page: it is open on load and nothing in the
  // workflow is operable until it is closed.
  const [isNoticeOpen, setIsNoticeOpen] = useState(true)
  const mainRef = useRef<HTMLElement>(null)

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

  // Closing the gate would otherwise drop focus: the control that closed it is
  // unmounted with the dialog. Handing it to the workflow means the next Tab
  // starts inside the page instead of at the top of an aria-hidden tree.
  useEffect(() => {
    if (!isNoticeOpen) mainRef.current?.focus()
  }, [isNoticeOpen])

  // Escape leaves the workspace (R-32: a viewport-filling surface must be
  // closable from the keyboard). The listener exists only while expanded, so
  // the key keeps its ordinary meaning for the rest of the page.
  useEffect(() => {
    if (!isExpanded) return undefined
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setIsExpanded(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [isExpanded])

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
    <>
      {/* While the gate is open the page is not merely dimmed behind it. Two
          attributes do the holding: `inert` takes it out of the pointer and
          keyboard order (the platform enforces that, not our CSS) and
          `aria-hidden` takes it out of the accessibility tree. Both are lifted
          by the X, and only by the X.

          `inert` is spread rather than written inline because React 18's JSX
          types predate the attribute (it is typed in React 19); `''` is the
          attribute in the form HTML itself defines. */}
      <div
        className={isExpanded ? 'app app--expanded' : 'app'}
        {...(isNoticeOpen ? { inert: '' } : {})}
        aria-hidden={isNoticeOpen || undefined}
        data-testid="app-shell"
      >
        <header className="app__header">
          {/* The wordmark carries the identity; the full name sits beneath it as a
              subtitle, the way a journal sets a title and its own subtitle. Both lines
              are inside the single `<h1>`, so the accessible name is unchanged. */}
          <h1>
            VEDA
            <span className="masthead__full">
              Variant &amp; Enzyme Drug-response Analytics
            </span>
          </h1>
          <p className="muted">
            Pharmacogenomic clinical decision support prototype. Results are computed live by the API;
            no sample, cached or fallback clinical output is displayed.
          </p>
          <PrototypeNoticeMarker onOpen={() => setIsNoticeOpen(true)} />
          {env.warnings.length > 0 ? (
            <div role="alert" data-testid="env-warnings">
              {env.warnings.map((warning) => (
                <p key={warning}>{warning}</p>
              ))}
            </div>
          ) : null}
        </header>

        <main
          className={isExpanded ? 'app__main app__main--expanded' : 'app__main'}
          aria-label="VEDA clinical workflow"
          /* Focusable only so the gate can hand focus to it when it closes
             (controlled focus, not a tab stop): it stays out of the tab order. */
          tabIndex={-1}
          ref={mainRef}
        >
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

            <div
              className={
                isExpanded
                  ? 'column column--result column--result--expanded'
                  : 'column column--result'
              }
              aria-busy={recomputing}
              data-testid="clinical-workspace"
              data-expanded={isExpanded}
            >
              {/* The workspace control sits above Step 5, at the top-right of the
                  pane, in both modes; only its glyph and name change. */}
              <ClinicalWorkspaceBar
                isExpanded={isExpanded}
                onToggle={() => setIsExpanded((current) => !current)}
              />

              {/* `loading` only swaps the drawn figure and the step-6 slot for
                  same-shape placeholders while a recompute is in flight; no
                  clinical value, state or prop changes with it. */}
              <PhenoconversionPanel {...phenoconversion} loading={recomputing} />

              {isAnswerState(state) ? (
                <RecommendationCard state={state} />
              ) : (
                <StatePanel state={state} onRetry={retry} />
              )}

              <WhatIfPanel request={request} current={comparisonBaseline} />
            </div>
          </ErrorBoundary>
        </main>

        {/* Frame furniture under the panes: the standing scope disclosures stay
            on screen at all times but no longer occupy a scroll column (layout
            change only; content and wording are unchanged). */}
        <div className="app__disclosure">
          <ScopeDisclosurePanel />
        </div>
      </div>

      {/* The gate is a sibling of the page, never a child: it has to stay
          outside the `aria-hidden` subtree it is holding shut. */}
      {isNoticeOpen ? <PrototypeNoticeDialog onDismiss={() => setIsNoticeOpen(false)} /> : null}
    </>
  )
}
