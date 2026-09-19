/**
 * Uncertainty signals for a recommendation response.
 *
 * Each entry restates a field the API returned; nothing is inferred and no
 * citation is invented (Prompt 9 §11, Prompt 11 §2/§7). When the API returns no
 * uncertainty disclosure, the caller must say exactly that — scoped to the API —
 * rather than asserting the result is certain.
 *
 * Prompt 11 adds the diplotype-confidence signal. It is a separate input
 * because `confidence` exists on `/diplotype` only (DATA_MODEL_ADDENDUM.md
 * §6.2), so /recommend alone cannot answer "how confident was the genotype
 * call?" — and an unavailable confidence must be reported as unavailable rather
 * than silently omitted or defaulted to "high".
 */
import type { RecommendationResponse } from '../types/api'
import {
  ANCESTRY_COVERAGE_LABELS,
  confidenceTerm,
  EVIDENCE_LEVEL_NO_RECOMMENDATION,
  isSourcedDeclination,
} from '../types/domain'

/** The `/diplotype` layer facts this derivation needs. */
export interface GeneticConfidenceInput {
  /** The `/diplotype` `confidence` value, or null when none was reported. */
  readonly confidence: string | null
  /** True when the API (either call) flagged the diplotype ambiguous. */
  readonly isAmbiguous: boolean
}

export function deriveUncertaintySignals(
  data: RecommendationResponse,
  genetic: GeneticConfidenceInput | null = null,
): readonly string[] {
  const signals: string[] = []

  if (data.is_ambiguous) {
    signals.push(
      'Diplotype ambiguity: this result carries a candidate set, shown below. It is not a single ' +
        'unambiguous diplotype call.',
    )
  }

  // --- Confidence in the genotype interpretation -------------------------
  // The value belongs to /diplotype; what matters here is that a non-high or
  // absent confidence is disclosed rather than left to look like a clean call.
  // A high-confidence, unambiguous call adds nothing to a limitations list.
  const ambiguous = data.is_ambiguous || (genetic?.isAmbiguous ?? false)
  if (!ambiguous) {
    const term = confidenceTerm(genetic === null ? null : genetic.confidence)
    if (term.isMissing) {
      signals.push(
        genetic === null
          ? 'No confidence value is available for the genotype interpretation: confidence exists on /diplotype only, and no usable diplotype layer was returned with this result.'
          : 'Diplotype call confidence is not available: the paired /diplotype call returned no confidence value, so no confidence is claimed for the genotype interpretation.',
      )
    } else if (term.isUnrecognised) {
      signals.push(
        `The /diplotype call reported confidence "${term.value}", which is outside the confidence vocabulary this build understands. It is reported as unrecognised rather than interpreted.`,
      )
    }
  } else if (!data.is_ambiguous && genetic?.isAmbiguous) {
    signals.push(
      'The paired /diplotype call reported an ambiguous diplotype, so the genotype interpretation is not a single confident call.',
    )
  }

  if (data.effective_state !== 'resolved') {
    signals.push(
      `Phenoconversion state is "${data.effective_state}", so the effective phenotype is not a ` +
        'definite sourced band.',
    )
  }

  if (data.interaction_warnings.length > 0) {
    signals.push(
      `${data.interaction_warnings.length} interaction disclosure(s) accompany this result — see ` +
        'the interaction disclosures below.',
    )
  }

  if (data.ancestry_coverage && data.ancestry_coverage.status !== 'covered') {
    signals.push(
      `Ancestry evidence coverage is "${ANCESTRY_COVERAGE_LABELS[data.ancestry_coverage.status]}" ` +
        'for the self-reported ancestry supplied — a data-availability limitation, not a clinical ' +
        'conclusion.',
    )
  }

  if (isSourcedDeclination(data.evidence_level)) {
    signals.push(
      `The selected sourced guideline row classifies itself as "${EVIDENCE_LEVEL_NO_RECOMMENDATION}" and declines ` +
        'to recommend a dose.',
    )
  }

  if (!data.evidence_level.trim()) {
    signals.push('No evidence classification was returned with the selected guideline row.')
  }

  // --- Missing provenance is itself a limitation (Prompt 11 §8) ----------
  // A recommendation that cannot be traced to a sourced row is not a neutral
  // absence: it belongs in the limitations list rather than leaving the reader
  // with a result that merely looks well-supported.
  if (data.evidence_sources.length === 0) {
    signals.push(
      'No structured evidence rows were returned with this result, so the recommendation cannot ' +
        'be traced to a sourced reference row from this response.',
    )
  }

  if (data.reasoning_path.length === 0) {
    signals.push(
      'No reasoning path was returned with this result, so the chain that produced it cannot be ' +
        'audited from this response.',
    )
  }

  return signals
}
