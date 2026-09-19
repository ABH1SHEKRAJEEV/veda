/**
 * Prescription context (Step 3): the drug being asked about, and — where the
 * sourced guideline has indication-specific branches — the indication.
 *
 * The target drug is deliberately separated from the active-medication list:
 * it is not a perpetrator, and `/phenoconvert`/`/recommend` reject a request
 * that includes it as one (API_SPEC.md).
 */
import { indicationOptions, isIndicationRequired, targetDrugOptions } from '../reference/options'
import { StepHeading } from './StepHeading'

export interface TargetDrugPanelProps {
  readonly gene: string
  readonly targetDrug: string
  readonly indication: string
  readonly onTargetDrugChange: (drug: string) => void
  readonly onIndicationChange: (indication: string) => void
}

export function TargetDrugPanel({
  gene,
  targetDrug,
  indication,
  onTargetDrugChange,
  onIndicationChange,
}: TargetDrugPanelProps) {
  const drugs = targetDrugOptions(gene)
  const indications = indicationOptions(gene, targetDrug)
  const indicationIsRequired = isIndicationRequired(gene, targetDrug)

  return (
    <section className="panel" aria-labelledby="target-drug-heading">
      <StepHeading step={3} id="target-drug-heading">
        Prescription context
      </StepHeading>

      <div className="field">
        <label htmlFor="target-drug-select">Drug being prescribed</label>
        <select
          id="target-drug-select"
          value={targetDrug}
          disabled={!gene || drugs.length === 0}
          aria-describedby="target-drug-help"
          onChange={(event) => onTargetDrugChange(event.target.value)}
        >
          <option value="">
            {gene && drugs.length === 0
              ? 'No supported target drug for this gene'
              : 'Select a drug…'}
          </option>
          {drugs.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <p className="muted" id="target-drug-help">
          {!gene
            ? 'Select a gene first.'
            : gene === 'CYP2C9'
              ? 'CYP2C9 dosing is not offered through this pipeline: the only seeded CYP2C9 guideline is the two-gene warfarin table, which requires a separate module (DATA_MODEL_ADDENDUM.md §5). No substitute result is produced.'
              : 'This drug is not treated as a perpetrator. It is excluded from the enzyme-interaction lookup, and the API rejects a request that lists it as an active medication.'}
        </p>
      </div>

      {indications.length > 0 ? (
        <div className="field">
          <label htmlFor="indication-select">
            Indication{indicationIsRequired ? ' (required)' : ' (optional)'}
          </label>
          <select
            id="indication-select"
            value={indication}
            aria-describedby="indication-help"
            onChange={(event) => onIndicationChange(event.target.value)}
          >
            <option value="">
              {indicationIsRequired ? 'Select an indication…' : 'Not specified'}
            </option>
            {indications.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <p className="muted" id="indication-help">
            {indicationIsRequired
              ? 'This gene/drug pair has indication-specific CPIC branches. The API never defaults to a branch — it reports 422 indication_required instead.'
              : 'This pair has a single sourced indication branch, so the field is optional.'}
          </p>
        </div>
      ) : (
        <p className="muted" id="indication-help">
          No indication-specific branch exists for this pair.
        </p>
      )}
    </section>
  )
}
