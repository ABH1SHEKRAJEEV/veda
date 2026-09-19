/**
 * Active medications (Step 4).
 *
 * - "Add medication" is a dropdown constrained to the curated
 *   enzyme-interaction reference table. No free text (UI_SPEC.md §2).
 * - Add / remove / clear all each trigger a FULL recompute. The panel shows an
 *   explicit, text-labelled recalculation status while that is in flight, so a
 *   medication change is never silently applied.
 * - Two unsupported conditions are surfaced on the chip itself rather than only
 *   as a downstream error:
 *     * `BLOCKED-CONFLICTING` strength — the API will refuse to score it (409
 *       conflicting_source_data, G12);
 *     * a selection that is not in this gene's supported list at all (can only
 *       happen if the option snapshot is stale) — the API will reject the
 *       request with 400 invalid_input.
 * - The TARGET drug is deliberately absent: it is not a perpetrator, and
 *   including it makes the API reject the request (API_SPEC.md).
 */
import {
  BLOCKED_CONFLICTING_STRENGTH,
  medicationOptions,
  type MedicationOption,
} from '../reference/options'
import { StepHeading } from './StepHeading'

export interface MedicationListProps {
  readonly gene: string
  readonly selected: readonly string[]
  readonly recomputing: boolean
  readonly onAdd: (medication: string) => void
  readonly onRemove: (medication: string) => void
  readonly onClear: () => void
}

function findOption(gene: string, medication: string): MedicationOption | undefined {
  return medicationOptions(gene).find((option) => option.value === medication)
}

export function MedicationList({
  gene,
  selected,
  recomputing,
  onAdd,
  onRemove,
  onClear,
}: MedicationListProps) {
  const options = medicationOptions(gene)
  const available = options.filter((option) => !selected.includes(option.value))
  const disabled = !gene || options.length === 0

  return (
    <section className="panel" aria-labelledby="medications-heading">
      <StepHeading step={4} id="medications-heading">
        Active medications (perpetrators)
      </StepHeading>

      <div className="field">
        <label htmlFor="medication-select">Add medication</label>
        <select
          id="medication-select"
          value=""
          disabled={disabled || available.length === 0}
          aria-describedby="medication-help"
          onChange={(event) => {
            if (event.target.value) onAdd(event.target.value)
          }}
        >
          <option value="">
            {disabled
              ? 'Select a gene first'
              : available.length === 0
                ? 'All supported medications selected'
                : 'Select a medication…'}
          </option>
          {available.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label} ({option.strength} {gene} {option.interactionType})
            </option>
          ))}
        </select>
        <p className="muted" id="medication-help">
          Only medications present in the enzyme-interaction reference table for{' '}
          {gene || 'the selected gene'} can be added. Adding or removing a medication immediately
          recomputes the cascade and the recommendation.
        </p>
      </div>

      <div className="row">
        <button
          type="button"
          onClick={onClear}
          disabled={selected.length === 0}
          data-testid="clear-medications"
        >
          Clear all medications
        </button>
        <span
          className="recompute-status"
          role="status"
          aria-live="polite"
          data-testid="recompute-status"
        >
          {recomputing ? 'Recalculating…' : 'Up to date'}
        </span>
      </div>

      <ul className="chips" data-testid="medication-chips">
        {selected.map((medication) => {
          const option = findOption(gene, medication)
          const blocked = option?.strength === BLOCKED_CONFLICTING_STRENGTH
          const unsupported = option === undefined
          return (
            <li key={medication} className="chip">
              <span>
                {medication}
                {option ? ` — ${option.strength} ${option.interactionType}` : ''}
              </span>
              <button
                type="button"
                onClick={() => onRemove(medication)}
                aria-label={`Remove ${medication}`}
              >
                Remove
              </button>
              {blocked ? (
                <span className="chip__flag" data-testid={`blocked-${medication}`}>
                  Source conflict: the two cited sources disagree on this interaction's strength and
                  it has not been adjudicated. The API will refuse to score it (409
                  conflicting_source_data) rather than pick a side.
                </span>
              ) : null}
              {unsupported ? (
                <span className="chip__flag" data-testid={`unsupported-${medication}`}>
                  Not in the supported list for this gene. The API will reject this request as
                  invalid input.
                </span>
              ) : null}
            </li>
          )
        })}
      </ul>

      {selected.length === 0 ? (
        <p className="muted" data-testid="no-medications">
          No active medications selected. No medication adjustment will be applied, and the
          effective phenotype will equal the genetic phenotype.
        </p>
      ) : null}
    </section>
  )
}
