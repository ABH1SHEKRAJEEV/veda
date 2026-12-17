/**
 * Recommendation, evidence & uncertainty (Step 6).
 *
 * Renders the three answer-bearing states:
 *   recommendation_available, no_recommendation, ambiguous
 *
 * Contract and presentation rules enforced here:
 *  - `genetic_phenotype` and `effective_phenotype` are ALWAYS displayed as two
 *    separately-labelled fields, never merged (AGENTS.md Rule #4).
 *  - Dosing text is presented as a dose only when `recommendation_action` allows
 *    it. `no_recommendation` renders its verbatim sourced text under an explicit
 *    "do not dose" notice AND in a notice-styled card, so it cannot read as a
 *    successful recommendation (Prompt 9 §7).
 *  - An explicit uncertainty block states every limitation the API disclosed,
 *    and — when there are none — says exactly that, scoped to the API, instead
 *    of implying the result is certain (Prompt 9 §11).
 *  - The ancestry disclosure is a SEPARATE category from `interaction_warnings`
 *    and uses the API's own sanctioned `detail` strings verbatim.
 *  - The "Why?" trace shows `reasoning_path` and structured `evidence_sources`
 *    including `source_class`, so CPIC guidance and VEDA arithmetic are never
 *    presented with the same epistemic weight (§4 of the addendum).
 */
import {
  ANCESTRY_COVERAGE_LABELS,
  confidenceBadgeLabel,
  confidenceTerm,
  evidenceLevelTerm,
  isActionableRecommendation,
  phenotypeTerm,
  recommendationActionTerm,
} from '../types/domain'
import { deriveUncertaintySignals } from '../state/disclosures'
import {
  ancestryTraceEntries,
  buildEvidenceRows,
  deriveEvidenceSignals,
  partitionTrace,
  summarizeEvidence,
} from '../state/evidenceTrace'
import { ConfidencePanel } from './ConfidencePanel'
import { EvidenceTrace } from './EvidenceTrace'
import {
  EMPTY_AMBIGUITY,
  type AmbiguousState,
  type NoRecommendationState,
  type RecommendationAvailableState,
} from '../state/workflowState'
import { FhirToggle } from './FhirToggle'
import { StepHeading } from './StepHeading'

export type RecommendationCardState =
  | RecommendationAvailableState
  | NoRecommendationState
  | AmbiguousState

export interface RecommendationCardProps {
  readonly state: RecommendationCardState
}

function AmbiguityBlock({
  ambiguity,
}: {
  readonly ambiguity: {
    ambiguityType: string | null
    candidateDiplotypes: readonly string[]
    candidatePhenotypes: readonly string[]
    recommendationAction: string | null
    ambiguousAlternatives: readonly string[]
  }
}) {
  const diplotypes =
    ambiguity.candidateDiplotypes.length > 0
      ? ambiguity.candidateDiplotypes
      : ambiguity.ambiguousAlternatives
  return (
    <section className="subpanel" aria-labelledby="ambiguity-heading" data-testid="ambiguity-block">
      <h3 id="ambiguity-heading">Candidate set (clinical review required)</h3>
      <dl className="kv">
        <dt>Ambiguity type</dt>
        <dd>{ambiguity.ambiguityType ?? 'unreported'}</dd>
        <dt>Action</dt>
        <dd>{ambiguity.recommendationAction ?? 'unreported'}</dd>
        <dt>Candidate diplotypes</dt>
        <dd>{diplotypes.length > 0 ? diplotypes.join(', ') : 'none reported'}</dd>
        <dt>Candidate phenotypes</dt>
        <dd>
          {ambiguity.candidatePhenotypes.length > 0
            ? ambiguity.candidatePhenotypes.join(', ')
            : 'none reported'}
        </dd>
      </dl>
    </section>
  )
}

export function RecommendationCard({ state }: RecommendationCardProps) {
  if (state.status === 'ambiguous') {
    const ambiguity = state.ambiguity ?? EMPTY_AMBIGUITY
    return (
      <section
        className="panel panel--notice"
        aria-labelledby="recommendation-heading"
        role="alert"
        data-testid="card-ambiguous"
      >
        <StepHeading step={6} id="recommendation-heading">
          Recommendation — not provided
        </StepHeading>
        <p data-testid="status-badge-ambiguous">
          Ambiguous diplotype — clinical confirmation required.
        </p>
        <p data-testid="ambiguity-message">{ambiguity.message}</p>
        <AmbiguityBlock ambiguity={ambiguity} />
        <p className="muted">
          No dosing text is returned for this result. VEDA does not present a guessed phenotype or a
          provisional recommendation when the diplotype cannot be resolved.
        </p>
      </section>
    )
  }

  const { data, request } = state
  const action = recommendationActionTerm(data.recommendation_action)
  const actionable = isActionableRecommendation(data.recommendation_action)
  const geneticLayer = state.genetic
  const isAmbiguous = geneticLayer?.status === 'ambiguous' || data.is_ambiguous
  const confidence = geneticLayer?.status === 'resolved' ? geneticLayer.confidence : null
  const confidenceIsKnown = geneticLayer?.status === 'resolved'
  const geneticTerm = phenotypeTerm(data.genetic_phenotype)
  const effectiveTerm = phenotypeTerm(data.effective_phenotype)
  // The confidence value belongs to /diplotype; the uncertainty derivation is
  // given the layer's own facts so an absent value is reported as absent rather
  // than defaulted (Prompt 11 §2).
  const uncertainty = deriveUncertaintySignals(data, {
    confidence: confidenceIsKnown ? confidence : null,
    isAmbiguous: geneticLayer?.status === 'ambiguous',
  })
  const trace = partitionTrace(data.reasoning_path)
  const evidenceRows = buildEvidenceRows(data)
  const evidenceSummary = summarizeEvidence(data)
  const signals = deriveEvidenceSignals({
    data,
    geneticConfidence: confidence,
    geneticAmbiguous: isAmbiguous,
    // A resolved or ambiguous layer carries the confidence value; 'unavailable'
    // (transport/server failure) and 'unsupported' do not.
    geneticLayerAvailable:
      geneticLayer !== null && geneticLayer !== undefined && geneticLayer.status !== 'unavailable',
  })
  const levelTerm = evidenceLevelTerm(data.evidence_level)
  const ancestryEntries = ancestryTraceEntries(data.reasoning_path)

  return (
    <section
      className={`panel panel--result${actionable ? '' : ' panel--notice'}`}
      aria-labelledby="recommendation-heading"
      data-testid={actionable ? 'card-recommendation' : 'card-no-recommendation'}
    >
      <StepHeading step={6} id="recommendation-heading">
        Recommendation — {data.gene} + {data.target_drug}
      </StepHeading>

      <p className="badges">
        <span
          className="badge"
          data-testid="confidence-badge"
          title={confidenceTerm(confidence).description}
        >
          {confidenceBadgeLabel(isAmbiguous, confidence)}
        </span>
        <span className="badge" data-testid="recommendation-action-badge">
          {action.label}
        </span>
      </p>
      <p className="muted" data-testid="recommendation-action-description">
        {action.description}
      </p>

      {/* The answer first: the sourced dosing text is the one thing a clinician
          opens this card for, so it sits directly under the state badges. The
          context and phenotype pair that justify it follow underneath. */}
      <section className="subpanel subpanel--answer" aria-labelledby="dosing-heading">
        <h3 id="dosing-heading">
          {actionable ? 'Recommendation (verbatim from the sourced row)' : 'Sourced text — not a dose'}
        </h3>
        {!actionable ? (
          <p role="alert" data-testid="no-recommendation-notice">
            This response does not recommend a dose. Do not administer based on this text alone.
          </p>
        ) : null}
        <p data-testid="recommendation-text">{data.recommendation}</p>
        <p className="muted" data-testid="evidence-classification">
          Evidence classification of the selected row:{' '}
          <strong>{levelTerm.label}</strong>
        </p>
        <p className="muted">{levelTerm.description}</p>
      </section>

      <h3>Context</h3>
      <dl className="kv" data-testid="recommendation-context">
        <dt>Gene</dt>
        <dd>{data.gene}</dd>
        <dt>Target drug</dt>
        <dd>{data.target_drug}</dd>
        <dt>Indication</dt>
        <dd data-testid="indication-context">
          {request.indication ?? 'Not specified — no indication-specific branch was required'}
        </dd>
        <dt>Diplotype</dt>
        <dd>{data.diplotype}</dd>
      </dl>

      {/* Two distinct, separately-labelled phenotype fields — never merged. */}
      <h3>Phenotype used for this recommendation</h3>
      <dl className="kv" data-testid="phenotype-pair">
        <dt>Genetic phenotype (genotype only)</dt>
        <dd title={geneticTerm.description} data-testid="card-genetic-phenotype">
          {geneticTerm.label}
        </dd>
        <dt>Effective phenotype (medication-adjusted)</dt>
        <dd title={effectiveTerm.description} data-testid="card-effective-phenotype">
          {effectiveTerm.label}
        </dd>
        <dt>Genetic activity score</dt>
        <dd>{data.genetic_activity_score ?? 'undefined (range or not applicable)'}</dd>
        <dt>Effective activity score</dt>
        <dd>{data.effective_activity_score ?? 'undefined (not resolved)'}</dd>
        <dt>Phenoconversion applied</dt>
        <dd>{data.phenoconversion_applied ? 'Yes' : 'No'}</dd>
      </dl>
      <p className="muted" data-testid="composed-from-effective">
        The recommendation below is composed from the <strong>effective</strong> phenotype, never the
        genetic one.
      </p>

      {data.is_ambiguous && data.ambiguity ? (
        <AmbiguityBlock
          ambiguity={{
            ambiguityType: data.ambiguity.ambiguity_type,
            candidateDiplotypes: data.ambiguity.candidate_diplotypes,
            candidatePhenotypes: data.ambiguity.candidate_phenotypes,
            recommendationAction: data.ambiguity.recommendation_action,
            ambiguousAlternatives: [],
          }}
        />
      ) : null}

      {/* Structured states the API returned — never a numeric confidence score. */}
      <ConfidencePanel signals={signals} />

      <section className="subpanel" aria-labelledby="uncertainty-heading" data-testid="uncertainty">
        <h3 id="uncertainty-heading">Uncertainty &amp; limitations</h3>
        {uncertainty.length > 0 ? (
          <ul data-testid="uncertainty-list">
            {uncertainty.map((signal) => (
              <li key={signal}>{signal}</li>
            ))}
          </ul>
        ) : (
          <p data-testid="uncertainty-none">
            The API returned no ambiguity, interaction, phenotype-resolution or ancestry-coverage
            disclosures with this result. The evidence classification above still applies, and this
            prototype is not clinically validated.
          </p>
        )}
      </section>

      {data.interaction_warnings.length > 0 ? (
        <section className="subpanel" aria-labelledby="warnings-heading">
          <h3 id="warnings-heading">Interaction disclosures</h3>
          <ul data-testid="interaction-warnings">
            {data.interaction_warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </section>
      ) : null}

      {/* Separate disclosure category — never merged into interaction_warnings. */}
      {data.ancestry_coverage ? (
        <section
          className="subpanel"
          aria-labelledby="coverage-heading"
          data-testid="ancestry-coverage"
        >
          <h3 id="coverage-heading">Ancestry evidence coverage</h3>
          <p>
            <strong>{ANCESTRY_COVERAGE_LABELS[data.ancestry_coverage.status]}</strong>{' '}
            (<code>{data.ancestry_coverage.status}</code>) — self-reported ancestry:{' '}
            {data.ancestry_coverage.self_reported_ancestry}
          </p>
          {data.ancestry_coverage.detail.map((line) => (
            <p key={line}>{line}</p>
          ))}
          <p className="muted">
            Data-availability disclosure only. It does not assess the validity of the genotype or the
            patient, and it never changes the recommendation. Ancestry is never used to interpret the
            genotype, and no population frequency is applied to this patient.
          </p>

          {ancestryEntries.length > 0 ? (
            <>
              <h4>Ancestry provenance (quoted verbatim from the API)</h4>
              <ul data-testid="ancestry-provenance">
                {ancestryEntries.map((entry) => (
                  <li key={entry}>{entry}</li>
                ))}
              </ul>
              <p className="muted">
                The cited frequency row&rsquo;s own citation is not reproduced here: the seed
                citations embed the published frequency values, and a population frequency placed
                beside an individual&rsquo;s genotype invites exactly the inference this layer exists
                to prevent. The row id above identifies the source row in the reference table.
              </p>
            </>
          ) : (
            <p role="alert" data-testid="ancestry-provenance-missing">
              No ancestry provenance entry was returned with this disclosure, so the coverage status
              cannot be traced to a specific reference row from this response.
            </p>
          )}
        </section>
      ) : null}

      <FhirToggle response={data} />

      <details className="why">
        <summary>
          Why? — rationale and source attribution ({evidenceRows.length} evidence row
          {evidenceRows.length === 1 ? '' : 's'})
        </summary>
        <EvidenceTrace trace={trace} rows={evidenceRows} summary={evidenceSummary} />
      </details>
    </section>
  )
}
