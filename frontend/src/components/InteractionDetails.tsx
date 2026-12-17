/**
 * Details for a selected interaction (Prompt 10 §4).
 *
 * Shows exactly what the API reported for that interaction row:
 * perpetrator, affected pathway, interaction direction, strength, sourced
 * evidence (row id + citation + source_class) and the clinical effect stated in
 * terms of the API's own data.
 *
 * It deliberately does NOT restate the engine's arithmetic rule. That rule's
 * exact text travels in the response's `reasoning_path` and is rendered verbatim
 * in Step 6's "Why?" trace; reproducing it here from memory is the fabrication
 * AGENTS.md Rule #1 forbids.
 */
import { INTERACTION_STATUS_LABELS } from '../state/cascadeGraph'
import type { InteractionRecord } from '../state/cascadeGraph'

export interface InteractionDetailsProps {
  readonly record: InteractionRecord
  readonly onClear: () => void
}

/**
 * What to show in the evidence cells when a medication was never evaluated.
 *
 * "no interaction row was returned" is a claim about an API response. In the
 * `not_queried` state there is no response to make that claim about, and
 * asserting a negative finding that was never looked up is the fabrication
 * AGENTS.md Rule #15 forbids. The cells must say what actually happened.
 */
const NOT_EVALUATED = {
  direction: 'not evaluated',
  strength: 'not evaluated',
  row: 'not evaluated — no clinical result exists for this query',
  citation: 'not evaluated — no evidence row was read for this interaction',
  sourceClass: 'not evaluated — the enzyme-interaction table was not consulted',
} as const

export function InteractionDetails({ record, onClear }: InteractionDetailsProps) {
  const notEvaluated = record.status === 'not_queried'
  return (
    <section
      className="subpanel interaction-details"
      aria-labelledby="interaction-details-heading"
      data-testid="interaction-details"
    >
      <h4 id="interaction-details-heading">
        Interaction details — {record.drug} → {record.enzyme}
      </h4>

      <dl className="kv">
        <dt>Perpetrator</dt>
        <dd data-testid="detail-perpetrator">{record.drug}</dd>
        <dt>Affected pathway</dt>
        <dd data-testid="detail-pathway">{record.enzyme}</dd>
        <dt>Interaction direction</dt>
        <dd data-testid="detail-direction">
          {notEvaluated ? NOT_EVALUATED.direction : record.interactionType}
        </dd>
        <dt>Strength</dt>
        <dd data-testid="detail-strength">
          {notEvaluated ? NOT_EVALUATED.strength : record.strength}
        </dd>
        <dt>Clinical effect</dt>
        <dd data-testid="detail-effect">{record.clinicalEffect}</dd>
        <dt>Status</dt>
        <dd data-testid="detail-status">
          {INTERACTION_STATUS_LABELS[record.status]} (visual status: {record.visualStatus})
        </dd>
        <dt>Evidence row</dt>
        <dd data-testid="detail-row">
          {record.rowId !== null
            ? record.rowId
            : notEvaluated
              ? NOT_EVALUATED.row
              : 'no interaction row was returned for this medication'}
        </dd>
        <dt>Citation</dt>
        <dd data-testid="detail-citation">
          {record.citation ?? (notEvaluated ? NOT_EVALUATED.citation : 'no citation was returned for this interaction')}
        </dd>
        <dt>Source class</dt>
        <dd data-testid="detail-source-class">
          {record.sourceClass ?? (notEvaluated ? NOT_EVALUATED.sourceClass : 'not reported by the enzyme-interaction table')}
        </dd>
      </dl>

      <p className="muted">
        The activity-score arithmetic the engine applied is quoted verbatim in the reasoning trace
        (Step 6, &ldquo;Why?&rdquo;) — it is not paraphrased here.
      </p>

      <button type="button" onClick={onClear} data-testid="clear-interaction-selection">
        Clear selection
      </button>
    </section>
  )
}
