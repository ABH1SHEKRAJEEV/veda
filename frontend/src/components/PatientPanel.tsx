/**
 * Patient & genotype input (Step 1).
 *
 * - Genotype input is a dropdown constrained to the finite list of diplotypes
 *   the reference data supports. NO FREE TEXT is accepted for a clinical field
 *   (UI_SPEC.md, ACCEPTANCE_CRITERIA.md "UI").
 * - Minimal data collection (PRIVACY.md): the panel collects a gene, a
 *   diplotype and an optional self-reported ancestry label. It deliberately
 *   collects no name, no identifier, no date of birth and no free-text history —
 *   there is nothing here that would identify a person, and the ancestry field
 *   carries an explicit statement that it is disclosure-only.
 * - The genetic RESULT is not displayed here; it is Step 2, so an input cannot
 *   be mistaken for an interpreted clinical value.
 *
 * What the user sees: their own selection echoed by the Step 2 readout, never a
 * pre-filled demo genotype.
 */
import { ANCESTRY_OPTIONS, GENES, diplotypeOptions } from '../reference/options'
import { StepHeading } from './StepHeading'

export interface PatientPanelProps {
  readonly gene: string
  readonly genotypeInput: string
  readonly ancestry: string
  readonly onGeneChange: (gene: string) => void
  readonly onGenotypeChange: (diplotype: string) => void
  readonly onAncestryChange: (ancestry: string) => void
}

export function PatientPanel({
  gene,
  genotypeInput,
  ancestry,
  onGeneChange,
  onGenotypeChange,
  onAncestryChange,
}: PatientPanelProps) {
  const diplotypes = diplotypeOptions(gene)

  return (
    <section className="panel" aria-labelledby="patient-heading">
      <StepHeading step={1} id="patient-heading">
        Patient &amp; genotype input
      </StepHeading>

      <p className="muted">
        Synthetic test input only. This panel collects no patient identifiers — no name, no record
        number, no date of birth and no free-text history.
      </p>

      <div className="field">
        <label htmlFor="gene-select">Gene</label>
        <select
          id="gene-select"
          value={gene}
          onChange={(event) => onGeneChange(event.target.value)}
        >
          <option value="">Select a gene…</option>
          {GENES.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </div>

      <div className="field">
        <label htmlFor="diplotype-select">Diplotype</label>
        <select
          id="diplotype-select"
          value={genotypeInput}
          disabled={!gene || diplotypes.length === 0}
          aria-describedby="diplotype-help"
          onChange={(event) => onGenotypeChange(event.target.value)}
        >
          <option value="">
            {gene && diplotypes.length === 0 ? 'No supported diplotypes' : 'Select a diplotype…'}
          </option>
          {diplotypes.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <p className="muted" id="diplotype-help">
          {gene && diplotypes.length === 0
            ? 'No diplotype in the star-allele reference table is supported for this gene yet.'
            : 'Constrained to diplotypes present in the star-allele reference table. Free-text genotype entry is not accepted.'}
        </p>
      </div>

      <div className="field">
        <label htmlFor="ancestry-select">Self-reported ancestry (optional)</label>
        <select
          id="ancestry-select"
          value={ancestry}
          aria-describedby="ancestry-help"
          onChange={(event) => onAncestryChange(event.target.value)}
        >
          <option value="">Not provided</option>
          {ANCESTRY_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <p className="muted" id="ancestry-help">
          Used only for the evidence-coverage disclosure. It never changes the phenotype, the
          activity score or the recommendation.
        </p>
      </div>
    </section>
  )
}
