/**
 * VEDA domain vocabulary — presentation-independent clinical concepts.
 *
 * This module introduces NO clinical rules. Every term below already exists in
 * the sourced reference data or the API contract; the mappings here are
 * label/lookup helpers only (AGENTS.md Rules #1, #15):
 *
 *   - phenotype terms : CPIC standard metabolizer phenotype terms, i.e. the
 *                       vocabulary stored in `star_alleles.csv`
 *                       `metabolizer_phenotype` and returned by the API.
 *   - coverage labels : the UI_SPEC.md-sanctioned labels for
 *                       `ancestry_coverage.status`. The sanctioned *wording* for
 *                       each status comes from the API in
 *                       `ancestry_coverage.detail` and is displayed verbatim —
 *                       it is never re-worded client-side.
 */
import type {
  AncestryCoverageStatus,
  EffectiveState,
  MetabolizerPhenotype,
  RecommendationAction,
} from './api'

// ---------------------------------------------------------------------------
// Phenotype terms (UI_SPEC.md: every clinical term carries a plain-language
// explanation accessible on hover/tap)
// ---------------------------------------------------------------------------

export interface PhenotypeTerm {
  /** Raw vocabulary value as returned by the API. */
  readonly value: string
  /** Short clinical label shown inline. */
  readonly label: string
  /** Plain-language explanation of the CPIC standard phenotype term. */
  readonly description: string
}

const PHENOTYPE_TERMS: Record<MetabolizerPhenotype, PhenotypeTerm> = {
  poor: {
    value: 'poor',
    label: 'Poor metabolizer (PM)',
    description:
      'CPIC standard phenotype term: little or no enzyme activity. Derived from the genotype alone unless the field is labelled "effective".',
  },
  intermediate: {
    value: 'intermediate',
    label: 'Intermediate metabolizer (IM)',
    description:
      'CPIC standard phenotype term: decreased enzyme activity relative to a normal metabolizer.',
  },
  normal: {
    value: 'normal',
    label: 'Normal metabolizer (NM)',
    description:
      'CPIC standard phenotype term: normal (fully functional) enzyme activity.',
  },
  rapid: {
    value: 'rapid',
    label: 'Rapid metabolizer (RM)',
    description: 'CPIC standard phenotype term: increased enzyme activity.',
  },
  ultrarapid: {
    value: 'ultrarapid',
    label: 'Ultrarapid metabolizer (UM)',
    description: 'CPIC standard phenotype term: highly increased enzyme activity.',
  },
  indeterminate: {
    value: 'indeterminate',
    label: 'Indeterminate',
    description:
      'Not a phenotype category. The reference data explicitly do not assign this diplotype a standard phenotype, so no dosing action may be derived from it.',
  },
}

/**
 * Look up the display term for a phenotype string.
 *
 * A value outside the sourced vocabulary is reported as "unknown", never
 * mapped onto a nearest known category (AGENTS.md Rule #15).
 */
export function phenotypeTerm(value: string): PhenotypeTerm {
  const known = PHENOTYPE_TERMS[value as MetabolizerPhenotype]
  if (known) return known
  return {
    value,
    label: `Unknown phenotype term: ${value}`,
    description:
      'This value is not part of the phenotype vocabulary in the reference data. VEDA does not guess a clinical meaning for it.',
  }
}

// ---------------------------------------------------------------------------
// Typed effective state
// ---------------------------------------------------------------------------

/** True only when a definite, sourced effective phenotype exists. */
export function isEffectiveStateActionable(state: EffectiveState): boolean {
  return state === 'resolved'
}

// ---------------------------------------------------------------------------
// Recommendation actionability (API_SPEC.md `recommendation_action`)
// ---------------------------------------------------------------------------

export interface RecommendationActionTerm {
  readonly label: string
  readonly description: string
  /** False when the consumer must not present the text as a dose. */
  readonly presentsDose: boolean
}

const RECOMMENDATION_ACTION_TERMS: Record<RecommendationAction, RecommendationActionTerm> = {
  recommendation_provided: {
    label: 'Dosing guidance',
    description:
      'A sourced CPIC guideline row supplies dosing guidance; the text below is that row verbatim and carries its own evidence classification.',
    presentsDose: true,
  },
  no_recommendation: {
    label: 'No dosing recommendation',
    description:
      'No dosing guidance is being given. The text below is the selected sourced row verbatim (a row may decline to recommend), or a hard block withheld dosing entirely. Do not present it as a dose.',
    presentsDose: false,
  },
  present_candidates_for_clinical_review: {
    label: 'Candidate set — clinical review required',
    description:
      'The diplotype carried a resolvable candidate set. The candidates are listed for clinical review. This API only composes dosing guidance when every candidate converges on the selected band, so the text below is still a dosing recommendation — but the candidate set must be shown beside it.',
    // API_SPEC.md gates on `no_recommendation` alone: this action means the
    // candidate set travels in `ambiguity` AND the recommendation was composed
    // because the candidates converged. Treating it as non-dosing would
    // withhold guidance the reference row does supply.
    presentsDose: true,
  },
}

export function recommendationActionTerm(action: RecommendationAction): RecommendationActionTerm {
  return RECOMMENDATION_ACTION_TERMS[action]
}

/**
 * True only when the API is actually recommending a dose.
 *
 * API_SPEC.md: consumers rendering or gating on dosing guidance must treat
 * `no_recommendation` as "do not present a dose" — and must not infer dosing
 * intent from `evidence_level` or prose alone.
 */
export function isActionableRecommendation(action: RecommendationAction): boolean {
  return recommendationActionTerm(action).presentsDose
}

// ---------------------------------------------------------------------------
// Ancestry evidence-coverage labels (UI_SPEC.md wording, separate disclosure
// category from interaction_warnings)
// ---------------------------------------------------------------------------

export const ANCESTRY_COVERAGE_LABELS: Record<AncestryCoverageStatus, string> = {
  covered: 'Reference data available',
  sparse: 'Sparse reference data',
  no_data: 'No matching reference data',
}

// ---------------------------------------------------------------------------
// Confidence (DATA_MODEL_ADDENDUM.md §6.2: `confidence` exists on /diplotype
// only — there is NO top-level confidence on /recommend, and no numeric score
// anywhere in the contract).
// ---------------------------------------------------------------------------

export const CONFIDENCE_HIGH_LABEL = 'High confidence'
export const CONFIDENCE_AMBIGUOUS_LABEL = 'Ambiguous diplotype'
export const CONFIDENCE_NOT_REPORTED_LABEL = 'Confidence not reported'

/**
 * The documented `/diplotype` `confidence` vocabulary, as implemented by the
 * caller (`diplotype_caller.call_diplotype` emits exactly these two). Anything
 * else is reported as unrecognised — never mapped onto a known state.
 */
const CONFIDENCE_VALUES = ['high', 'ambiguous'] as const

export interface ConfidenceTerm {
  /** The raw value as returned by the API ('' when absent). */
  readonly value: string
  readonly label: string
  readonly description: string
  /** True only for the documented high-confidence value. */
  readonly isHigh: boolean
  /** True when the API returned no confidence value at all. */
  readonly isMissing: boolean
  /** True when the value is outside the documented vocabulary. */
  readonly isUnrecognised: boolean
}

/**
 * Interpretation of a `/diplotype` `confidence` value.
 *
 * HARD RULE (Prompt 11 §2): this build does not manufacture a confidence
 * state. An absent value is reported as "not reported" and an unknown value is
 * reported as unrecognised — neither is silently rendered as "Ambiguous
 * diplotype", which would assert an ambiguity the API never claimed for this
 * genotype.
 */
export function confidenceTerm(confidence?: string | null): ConfidenceTerm {
  const raw = (confidence ?? '').trim()
  if (!raw) {
    return {
      value: '',
      label: CONFIDENCE_NOT_REPORTED_LABEL,
      description:
        'The paired /diplotype call did not return a confidence value, so no confidence is reported for the genotype interpretation. The absence is reported rather than filled in with a default.',
      isHigh: false,
      isMissing: true,
      isUnrecognised: false,
    }
  }
  if (raw === 'high') {
    return {
      value: raw,
      label: CONFIDENCE_HIGH_LABEL,
      description:
        "The API's own value for this diplotype call: the genotype resolved to a single sourced star-allele reference row. This is a structured state, never a probability or a 0-100 score.",
      isHigh: true,
      isMissing: false,
      isUnrecognised: false,
    }
  }
  if (raw === 'ambiguous') {
    return {
      value: raw,
      label: CONFIDENCE_AMBIGUOUS_LABEL,
      description:
        "The API's own value for this diplotype call: the genotype did not resolve to a single unambiguous reference row. The candidate set, not a single phenotype, is what the API returned.",
      isHigh: false,
      isMissing: false,
      isUnrecognised: false,
    }
  }
  return {
    value: raw,
    label: `Unrecognised confidence value: ${raw}`,
    description: `This value is outside the confidence vocabulary this build understands (${CONFIDENCE_VALUES.join(
      ', ',
    )}). VEDA does not map it onto a known confidence state, and does not treat it as either high or ambiguous.`,
    isHigh: false,
    isMissing: false,
    isUnrecognised: true,
  }
}

/**
 * The confidence badge text.
 *
 * A diplotype layer is ambiguous only when the API says so. Otherwise the badge
 * carries whatever the API reported — including "not reported".
 */
export function confidenceBadgeLabel(isAmbiguous: boolean, confidence?: string | null): string {
  if (isAmbiguous) return CONFIDENCE_AMBIGUOUS_LABEL
  return confidenceTerm(confidence).label
}

// ---------------------------------------------------------------------------
// Evidence classification (the selected guideline row's OWN classification)
// ---------------------------------------------------------------------------

/** The sourced `evidence_level` value meaning "this row declines to recommend". */
export const EVIDENCE_LEVEL_NO_RECOMMENDATION = 'No recommendation'

/**
 * True when the selected guideline row classifies itself as declining.
 *
 * The seed table carries exactly this string (`cpic_guidelines.csv`), and the
 * backend gates `recommendation_action` on it — the same comparison is made
 * here so the UI never treats a declination as dosing guidance.
 */
export function isSourcedDeclination(evidenceLevel: string): boolean {
  return evidenceLevel.trim().toLowerCase() === EVIDENCE_LEVEL_NO_RECOMMENDATION.toLowerCase()
}

export interface EvidenceLevelTerm {
  readonly value: string
  readonly label: string
  readonly description: string
  readonly isUnrecognised: boolean
}

/**
 * Present a row's `evidence_level`.
 *
 * This is the classification the SELECTED SOURCED ROW carries about its own
 * recommendation — reported verbatim. It is not a probability, not a
 * confidence score, and not something this build computes. The three values
 * present in `cpic_guidelines.csv` are recognised by name only; no grading
 * definition is asserted here, because the reference data does not define one
 * (AGENTS.md Rule #1).
 */
export function evidenceLevelTerm(value: string): EvidenceLevelTerm {
  const raw = (value ?? '').trim()
  const base = {
    value: raw,
    description:
      "The evidence classification carried by the selected sourced row itself, quoted verbatim from the reference data. It is not a probability and not a confidence score, and this build does not compute or reinterpret it.",
  }
  if (!raw) {
    return {
      ...base,
      label: 'No evidence classification was returned',
      isUnrecognised: false,
    }
  }
  if (raw.toLowerCase() === EVIDENCE_LEVEL_NO_RECOMMENDATION.toLowerCase()) {
    return { ...base, label: raw, isUnrecognised: false }
  }
  if (raw.toLowerCase() === 'strong' || raw.toLowerCase() === 'moderate') {
    return { ...base, label: raw, isUnrecognised: false }
  }
  return {
    ...base,
    label: `${raw} (outside the classifications in this reference data)`,
    isUnrecognised: true,
  }
}

// ---------------------------------------------------------------------------
// source_class — epistemic weight of a cited row (addendum §4, §6.6)
// ---------------------------------------------------------------------------

export interface SourceClassTerm {
  readonly label: string
  readonly description: string
  /** False for a class this build has no documented meaning for. */
  readonly isKnown: boolean
}

/**
 * The documented `source_class` vocabulary (DATA_MODEL_ADDENDUM.md §4 plus the
 * §6.6 extension) with its epistemic weight.
 *
 * The distinction is the point of the field: an externally authored guideline
 * row and VEDA's own arithmetic over a sourced factor are not the same kind of
 * claim and must never be presented with the same weight.
 */
const SOURCE_CLASS_TERMS: Record<string, SourceClassTerm> = {
  cpic_guideline: {
    label: 'cpic_guideline',
    description:
      'An externally authored CPIC guideline recommendation, quoted from the reference row. This is the strongest provenance class in this build.',
    isKnown: true,
  },
  dpwg_guideline: {
    label: 'dpwg_guideline',
    description: 'An externally authored DPWG guideline recommendation.',
    isKnown: true,
  },
  fda_label: {
    label: 'fda_label',
    description: 'Text from an FDA product label.',
    isKnown: true,
  },
  fda_index: {
    label: 'fda_index',
    description: 'An entry from the FDA drug-interaction index.',
    isKnown: true,
  },
  computed_from_dpwg: {
    label: 'computed_from_dpwg',
    description:
      "VEDA's own arithmetic over a DPWG-sourced factor. This is NOT an external recommendation — it is a computed value and must be read as one.",
    isKnown: true,
  },
  flockhart_secondary: {
    label: 'flockhart_secondary',
    description:
      'A classification from the Flockhart table — a secondary compilation, not a guideline recommendation.',
    isKnown: true,
  },
  ancestry_frequency_literature: {
    label: 'ancestry_frequency_literature',
    description:
      'Published population-frequency literature (addendum §6.6). Data-availability provenance only: frequency literature is not dosing guidance and never carries the weight of a guideline row.',
    isKnown: true,
  },
}

/**
 * Interpret a `source_class` value.
 *
 * `null` means the reference table that produced the row has no `source_class`
 * column (the enzyme-interaction table) — reported as not provided rather than
 * guessed. An unrecognised class is reported as such.
 */
export function sourceClassTerm(sourceClass: string | null | undefined): SourceClassTerm {
  if (sourceClass === null || sourceClass === undefined || sourceClass.trim() === '') {
    return {
      label: 'not reported by this table',
      description:
        'This reference table has no source_class column, so the row carries no epistemic-weight class. VEDA reports the absence rather than assuming one.',
      isKnown: false,
    }
  }
  const known = SOURCE_CLASS_TERMS[sourceClass.trim()]
  if (known) return known
  return {
    label: sourceClass,
    description:
      'This source class is outside the vocabulary this build knows. It is displayed verbatim; VEDA does not assign it an epistemic weight.',
    isKnown: false,
  }
}
