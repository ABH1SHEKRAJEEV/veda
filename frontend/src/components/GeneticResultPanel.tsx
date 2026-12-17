/**
 * Genetic result (Step 2) — the base phenotype from POST /diplotype.
 *
 * This panel exists so the genetic result is a distinct, labelled stage and can
 * never be mistaken for the medication-adjusted one (AGENTS.md Rule #4). It
 * shows, in order: the genotype input the user selected, the resolved diplotype,
 * the genetic phenotype, the diplotype-call confidence, the ambiguity state, and
 * the evidence rows the call cites.
 *
 * Ambiguity rules (Prompt 9 §4):
 *  - No definitive phenotype is shown when the call is ambiguous. The candidate
 *    alternatives are listed instead, with an explicit statement that the result
 *    remains unresolved.
 *  - `confidence` comes from /diplotype, which is the only endpoint that
 *    returns it (DATA_MODEL_ADDENDUM.md §6.2).
 */
import type { GeneticLayer } from '../state/workflowState'
import type { WorkflowState } from '../state/workflowState'
import { CONFIDENCE_AMBIGUOUS_LABEL, confidenceTerm, phenotypeTerm } from '../types/domain'
import { StepHeading } from './StepHeading'

export interface GeneticResultPanelProps {
  readonly gene: string
  readonly genotypeInput: string
  readonly genetic: GeneticLayer | null
  readonly status: WorkflowState['status']
}

function pendingMessage(status: WorkflowState['status']): string {
  switch (status) {
    case 'idle':
      return 'No genotype has been selected yet.'
    case 'empty':
      return 'Select a gene and a diplotype to resolve the genetic phenotype.'
    case 'loading':
      return 'Resolving the diplotype against the star-allele reference…'
    default:
      return 'No genetic result is available for this selection.'
  }
}

export function GeneticResultPanel({
  gene,
  genotypeInput,
  genetic,
  status,
}: GeneticResultPanelProps) {
  // The confidence value is reported through the single domain vocabulary
  // (`confidenceTerm`), the same one Step 6's badge uses, so the two stages can
  // never state different things about the same value.
  //
  // A resolved call carries exactly what the API reported: `high` reads "High
  // confidence", a value this build does not recognise is reported as
  // unrecognised, and a missing value is reported as not reported. None of them
  // may be relabelled "Ambiguous diplotype" — on a resolved call that would
  // assert an ambiguity the API never claimed, which is the fabricated state
  // AGENTS.md Rule #15 and `domain.ts` both forbid.
  //
  // The ambiguous LAYER is the one case where the label is the layer's own
  // state, and it is the API's own word for the call.
  const confidence =
    genetic?.status === 'resolved'
      ? confidenceTerm(genetic.confidence).label
      : genetic?.status === 'ambiguous'
        ? CONFIDENCE_AMBIGUOUS_LABEL
        : null

  return (
    <section className="panel" aria-labelledby="genetic-heading">
      <StepHeading step={2} id="genetic-heading">
        Genetic result (genotype only)
      </StepHeading>

      <p className="muted">
        Derived purely from the genotype. No medication has been applied to this value.
      </p>

      <dl className="kv" data-testid="genotype-context">
        <dt>Genotype input</dt>
        <dd data-testid="genotype-input">
          {gene || genotypeInput ? `${gene || '—'} · ${genotypeInput || '—'}` : 'not selected'}
        </dd>
        <dt>Diplotype</dt>
        <dd data-testid="diplotype">{genetic?.status === 'resolved' ? genetic.diplotype : '—'}</dd>
        <dt>Diplotype call confidence</dt>
        <dd data-testid="genetic-confidence-badge">
          {confidence ?? 'not resolved'}
        </dd>
      </dl>

      {genetic === null || genetic.status === 'unavailable' ? (
        <p className="muted" data-testid="genetic-pending">
          {genetic === null ? pendingMessage(status) : `Unavailable: ${genetic.message}`}
        </p>
      ) : null}

      {genetic?.status === 'resolved' ? (
        <div data-testid="genetic-resolved">
          <dl className="kv">
            <dt>Genetic phenotype</dt>
            <dd
              title={phenotypeTerm(genetic.geneticPhenotype).description}
              data-testid="genetic-result-phenotype"
            >
              {phenotypeTerm(genetic.geneticPhenotype).label}
            </dd>
          </dl>
          <h3 className="subpanel__heading">Relevant evidence</h3>
          {genetic.reasoningPath.length === 0 ? (
            <p role="alert">
              The API returned no evidence rows for this call. A genetic result without a traceable
              reference row must not be relied upon.
            </p>
          ) : (
            <ol data-testid="genetic-evidence" className="trace">
              {genetic.reasoningPath.map((entry) => (
                <li key={entry}>{entry}</li>
              ))}
            </ol>
          )}
        </div>
      ) : null}

      {genetic?.status === 'ambiguous' ? (
        <div role="alert" data-testid="genetic-ambiguous" className="notice">
          <p>
            <strong>{CONFIDENCE_AMBIGUOUS_LABEL}.</strong> The diplotype could not be resolved with
            confidence, so <strong>no definitive phenotype is asserted</strong>. This result remains
            unresolved and requires clinical confirmation.
          </p>
          {genetic.ambiguity.message ? <p>{genetic.ambiguity.message}</p> : null}
          <dl className="kv">
            <dt>Ambiguity type</dt>
            <dd>{genetic.ambiguity.ambiguityType ?? 'unreported'}</dd>
            <dt>Candidate diplotypes</dt>
            <dd data-testid="candidate-diplotypes">
              {genetic.ambiguity.candidateDiplotypes.length > 0
                ? genetic.ambiguity.candidateDiplotypes.join(', ')
                : 'none reported'}
            </dd>
            <dt>Candidate phenotypes</dt>
            <dd>
              {genetic.ambiguity.candidatePhenotypes.length > 0
                ? genetic.ambiguity.candidatePhenotypes.join(', ')
                : 'none reported'}
            </dd>
          </dl>
          <p className="muted">
            The candidates are shown as returned by the API. VEDA does not collapse them into a
            single phenotype.
          </p>
        </div>
      ) : null}

      {genetic?.status === 'unsupported' ? (
        <p role="alert" data-testid="genetic-unsupported" className="notice">
          {genetic.message}
        </p>
      ) : null}
    </section>
  )
}
