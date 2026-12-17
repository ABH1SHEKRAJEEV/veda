/**
 * Renders every workflow state that is NOT a recommendation card:
 * initial, empty, loading, and the explicit non-answer states.
 *
 * Design rule (Prompt 8 §5/§8): none of these is a "success". Each one names
 * the clinical reason no answer is shown, and errors are never hidden behind a
 * blank panel or a generic "something went wrong".
 */
import type { MissingInput, WorkflowState } from '../state/workflowState'
import { isRetryable } from '../api/errors'
import type { ApiFailure } from '../api/errors'
import { SkeletonPanel } from './LoadingSkeletons'
import { StepHeading } from './StepHeading'

const MISSING_LABELS: Record<MissingInput, string> = {
  gene: 'gene',
  genotype_input: 'diplotype / genotype input',
  target_drug: 'target drug',
  indication: 'indication (required for this gene/drug pair)',
}

interface NonAnswerCopy {
  readonly title: string
  readonly message: string
  readonly retryable: boolean
  /** True when the *data* (not the request) is the problem — never retryable. */
  readonly sourceDataProblem: boolean
}

function nonAnswerCopy(state: WorkflowState): NonAnswerCopy | null {
  switch (state.status) {
    case 'unsupported':
      return {
        title: 'Unsupported combination',
        message: state.message,
        retryable: false,
        sourceDataProblem: true,
      }
    case 'insufficient_evidence':
      return {
        title: 'Insufficient evidence for a definite result',
        message: state.message,
        retryable: false,
        sourceDataProblem: true,
      }
    case 'indication_required':
      return {
        title: 'Indication required',
        message: state.message,
        retryable: false,
        sourceDataProblem: false,
      }
    case 'conflict':
      return {
        title: 'Conflicting source data',
        message: state.message,
        retryable: false,
        sourceDataProblem: true,
      }
    case 'validation_error':
      return {
        title: 'Invalid input',
        message: state.message,
        retryable: false,
        sourceDataProblem: false,
      }
    case 'network_error': {
      const failure: ApiFailure = {
        ok: false,
        kind: state.failureKind,
        status: null,
        message: state.message,
      }
      return {
        title:
          state.failureKind === 'timeout'
            ? 'The API did not respond in time'
            : 'Could not obtain a result from the API',
        message: `${state.message} The result is unknown — no clinical conclusion may be drawn from this screen.`,
        retryable: state.retryable && isRetryable(failure),
        sourceDataProblem: false,
      }
    }
    default:
      return null
  }
}

export interface StatePanelProps {
  readonly state: WorkflowState
  readonly onRetry: () => void
}

export function StatePanel({ state, onRetry }: StatePanelProps) {
  if (state.status === 'idle') {
    return (
      <section className="panel" aria-labelledby="state-heading" data-testid="state-idle">
        <StepHeading step={6} id="state-heading">
          Recommendation — no result yet
        </StepHeading>
        <p>
          Select a gene, a diplotype and a target drug to compute a recommendation. Every result is
          computed live by the API — nothing is pre-selected and no sample answer is shown.
        </p>
      </section>
    )
  }

  if (state.status === 'empty') {
    return (
      <section className="panel" aria-labelledby="state-heading" data-testid="state-empty">
        <StepHeading step={6} id="state-heading">
          Recommendation — incomplete selection
        </StepHeading>
        <p>No request has been sent. Still required:</p>
        <ul data-testid="missing-inputs">
          {state.missing.map((missing) => (
            <li key={missing}>{MISSING_LABELS[missing]}</li>
          ))}
        </ul>
      </section>
    )
  }

  if (state.status === 'loading') {
    return (
      <section
        className="panel"
        aria-labelledby="state-heading"
        aria-busy="true"
        data-testid="state-loading"
      >
        <StepHeading step={6} id="state-heading">
          Recommendation — computing
        </StepHeading>
        <p role="status" data-testid="loading-state">
          Recomputing the cascade and the recommendation from the API.
        </p>
        {/* The skeleton reserves the slot the answer will occupy. It carries no
            clinical content — that stays true to the withdrawal rule above: the
            previous result is gone, and nothing is shown in its place. */}
        <SkeletonPanel
          variant="panel"
          label="Loading the recommendation and its evidence"
          rows={[1, 0.85, 0.85, 1, 0.7]}
        />
        {state.previous ? (
          <p className="muted" data-testid="loading-previous">
            The previous result has been <strong>withdrawn</strong> for the duration of this
            recompute. It was computed from a different selection, so nothing from it is displayed —
            a stale clinical value must never sit beside a live input.
          </p>
        ) : null}
      </section>
    )
  }

  const copy = nonAnswerCopy(state)
  if (!copy) return null

  return (
    <section
      className="panel panel--notice"
      aria-labelledby="state-heading"
      role="alert"
      data-testid={`state-${state.status}`}
    >
      <StepHeading step={6} id="state-heading">
        {copy.title}
      </StepHeading>
      <p data-testid="non-answer-message">{copy.message}</p>
      {copy.sourceDataProblem ? (
        <p className="muted">
          This is a limitation of the sourced reference data, not a request error. VEDA does not
          substitute an approximate or fabricated answer.
        </p>
      ) : null}
      {copy.retryable ? (
        <button type="button" onClick={onRetry} data-testid="retry-button">
          Retry
        </button>
      ) : null}
    </section>
  )
}
