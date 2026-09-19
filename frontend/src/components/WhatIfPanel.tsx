/**
 * What-if: genetic baseline vs medication-adjusted result (Prompt 10 §5/§6).
 *
 * The comparison is produced by asking the real API the same question with an
 * empty medication list; this panel only presents the two answers side by side
 * and names which medications the API reported as changing the score. It never
 * derives a phenotype or a recommendation itself.
 *
 * When the two sides agree it says so explicitly — the point of the panel is to
 * distinguish "the medications made no difference" from "we did not check".
 */
import { useId, useState } from 'react'

import type { RecommendationResponse, RecommendRequest } from '../types/api'
import { isActionableRecommendation, recommendationActionTerm } from '../types/domain'
import { useBaselineComparison } from '../state/useBaselineComparison'
import type { WorkflowState } from '../state/workflowState'

export interface WhatIfPanelProps {
  /** The current request, exactly as sent to /recommend. */
  readonly request: RecommendRequest
  /** The current 200 payload, or null when there is no current answer to compare against. */
  readonly current: RecommendationResponse | null
}

function formatScore(score: number | null): string {
  return score === null ? 'undefined (range or not resolved)' : String(score)
}

function BaselineFailure({
  state,
  onRetry,
}: {
  readonly state: WorkflowState
  readonly onRetry: () => void
}) {
  switch (state.status) {
    case 'idle':
      return null
    case 'loading':
      return (
        <p role="status" data-testid="baseline-loading">
          Computing the baseline with an empty medication list…
        </p>
      )
    case 'empty':
      return (
        <p className="muted" data-testid="baseline-incomplete">
          The baseline needs the same complete selection as the main query.
        </p>
      )
    case 'recommendation_available':
    case 'no_recommendation':
      // Rendered as the comparison table by the caller, not as a failure.
      return null
    case 'ambiguous':
      // A structured ambiguity carries a candidate set, not a message field.
      return (
        <div className="notice" role="alert" data-testid="baseline-failure">
          <p>
            The baseline run returned an ambiguous diplotype, so there is no resolved baseline to
            compare against.
          </p>
          <p data-testid="baseline-failure-message">
            {state.ambiguity.message ||
              `Candidate diplotypes: ${state.ambiguity.candidateDiplotypes.join(', ') || 'none reported'}`}
          </p>
        </div>
      )
    default: {
      const retryable = state.status === 'network_error' && state.retryable
      return (
        <div className="notice" role="alert" data-testid="baseline-failure">
          <p>
            The baseline could not be computed, so no comparison is shown. This is reported rather
            than silently omitted.
          </p>
          <p data-testid="baseline-failure-message">{state.message}</p>
          {retryable ? (
            <button type="button" onClick={onRetry} data-testid="baseline-retry">
              Retry baseline
            </button>
          ) : null}
        </div>
      )
    }
  }
}

function Comparison({
  baseline,
  current,
}: {
  readonly baseline: RecommendationResponse
  readonly current: RecommendationResponse
}) {
  const phenotypeChanged = baseline.effective_phenotype !== current.effective_phenotype
  const recommendationChanged = baseline.recommendation !== current.recommendation
  const scoreChanged = baseline.effective_activity_score !== current.effective_activity_score
  const anyChange = phenotypeChanged || recommendationChanged || scoreChanged
  const geneticDisagreement = baseline.genetic_phenotype !== current.genetic_phenotype

  return (
    <div data-testid="baseline-comparison">
      <div className="table-scroll">
        <table>
          <caption>
            Baseline = the same request with no active medications, computed by the same API.
          </caption>
          <thead>
            <tr>
              <th scope="col">Field</th>
              <th scope="col">Baseline (no medications)</th>
              <th scope="col">Current (with medications)</th>
              <th scope="col">Changed?</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Genetic phenotype</th>
              <td data-testid="baseline-genetic-phenotype">{baseline.genetic_phenotype}</td>
              <td data-testid="current-genetic-phenotype">{current.genetic_phenotype}</td>
              <td>{geneticDisagreement ? 'Unexpected — see warning' : 'No (genotype-derived)'}</td>
            </tr>
            <tr>
              <th scope="row">Effective phenotype</th>
              <td data-testid="baseline-effective-phenotype">{baseline.effective_phenotype}</td>
              <td data-testid="current-effective-phenotype">{current.effective_phenotype}</td>
              <td data-testid="phenotype-changed">{phenotypeChanged ? 'Yes' : 'No'}</td>
            </tr>
            <tr>
              <th scope="row">Effective activity score</th>
              <td>{formatScore(baseline.effective_activity_score)}</td>
              <td>{formatScore(current.effective_activity_score)}</td>
              <td>{scoreChanged ? 'Yes' : 'No'}</td>
            </tr>
            <tr>
              <th scope="row">Recommendation action</th>
              <td>{recommendationActionTerm(baseline.recommendation_action).label}</td>
              <td data-testid="current-recommendation-action">
                {recommendationActionTerm(current.recommendation_action).label}
              </td>
              <td>
                {baseline.recommendation_action !== current.recommendation_action ? 'Yes' : 'No'}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      {geneticDisagreement ? (
        <p role="alert" data-testid="baseline-genetic-disagreement">
          The two runs returned different <code>genetic_phenotype</code> values for the same
          genotype. That should be impossible — a genotype-derived value is medication-independent.
          Treat this comparison as unreliable until the discrepancy is explained.
        </p>
      ) : null}

      <h4>Recommendation, verbatim from each run</h4>
      <dl className="kv">
        <dt>Baseline (no medications)</dt>
        <dd data-testid="baseline-recommendation">
          {baseline.recommendation || 'no recommendation text returned'}
        </dd>
        <dt>Current (with medications)</dt>
        <dd data-testid="current-recommendation">
          {current.recommendation || 'no recommendation text returned'}
        </dd>
      </dl>
      {!isActionableRecommendation(baseline.recommendation_action) ? (
        <p className="muted">
          Note: the baseline run itself does not recommend a dose (action:{' '}
          <code>{baseline.recommendation_action}</code>).
        </p>
      ) : null}

      <h4>Which medication(s) caused the difference</h4>
      {!anyChange ? (
        <p data-testid="no-medication-effect">
          No difference. The current medication list produces the same effective phenotype, activity
          score and recommendation as the baseline, so no medication changed the computed result.
          This is a computed finding, not an unchecked assumption — both sides came from the API.
        </p>
      ) : current.contributing_edges.length > 0 ? (
        <ul data-testid="causing-medications">
          {current.contributing_edges.map((edge) => (
            <li key={`${edge.drug}-${edge.interaction_type}-${edge.strength}`}>
              {edge.drug} — {edge.strength} {edge.interaction_type} (listed by the API in{' '}
              <code>contributing_edges</code>)
            </li>
          ))}
        </ul>
      ) : (
        <p data-testid="no-attributed-cause">
          The two runs differ, but the API listed no <code>contributing_edges</code> for the current
          run, so this panel does not attribute the difference to a specific medication.
        </p>
      )}

      {anyChange && current.contributing_edges.length > 0 ? (
        <p className="muted" data-testid="causing-medications-note">
          Attribution is limited to medications the API itself listed as contributing. Medications
          that were disclosed without changing the score are not named here.
        </p>
      ) : null}
    </div>
  )
}

export function WhatIfPanel({ request, current }: WhatIfPanelProps) {
  const [enabled, setEnabled] = useState(false)
  const checkboxId = useId()
  const { state, retry } = useBaselineComparison(request, enabled)

  const ready = current !== null

  return (
    <section className="panel" aria-labelledby="what-if-heading" data-testid="what-if-panel">
      <h2 id="what-if-heading">What-if — compare with no medications</h2>
      <p className="muted">
        Runs the same authoritative engine again with an empty medication list, so the genetic
        baseline can be compared with the medication-adjusted result. No clinical logic is
        re-implemented here: the baseline is whatever the API returns.
      </p>

      <div className="row">
        <input
          id={checkboxId}
          type="checkbox"
          checked={enabled}
          disabled={!ready}
          onChange={(event) => setEnabled(event.target.checked)}
        />
        <label htmlFor={checkboxId}>Show baseline comparison</label>
      </div>

      {!ready ? (
        <p className="muted" data-testid="what-if-unavailable">
          A current result is required before a comparison can be made.
        </p>
      ) : null}

      {enabled && ready ? (
        state.status === 'recommendation_available' || state.status === 'no_recommendation' ? (
          <Comparison baseline={state.data} current={current} />
        ) : (
          <BaselineFailure state={state} onRetry={retry} />
        )
      ) : null}
    </section>
  )
}
