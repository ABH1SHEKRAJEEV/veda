/**
 * Evidence & trace assembly for the recommendation layer (Prompt 11 §1/§5/§6).
 *
 * Two jobs, both purely mechanical:
 *
 *  1. PARTITION `reasoning_path` into the pipeline stages that produced it.
 *     The classifier matches the literal tokens each backend module writes at
 *     the start of its own entries (`star_allele_reference` from the diplotype
 *     caller, `enzyme_interaction_reference` from the phenoconversion engine,
 *     `cpic_guideline` from the recommendation composer, `ancestry flag` from
 *     the ancestry-coverage service). It does NOT interpret clinical prose, and
 *     an entry matching nothing is preserved under `unclassified` — never
 *     dropped, never reworded. Every entry is rendered verbatim.
 *
 *  2. Build the structured evidence table from `evidence_sources`, resolving
 *     each row's `source_class` to its epistemic weight and deriving — by
 *     membership in `contributing_edges`, not by reading prose — whether an
 *     interaction row actually changed the activity score or was consulted and
 *     disclosed only.
 *
 * INVARIANT: nothing here invents a citation, a row id, a class or a claim.
 * A row with no citation is reported as missing one; an applied edge with no
 * matching evidence row is reported as unmatched.
 */
import type { RecommendationResponse } from '../types/api'
import {
  ANCESTRY_COVERAGE_LABELS,
  CONFIDENCE_AMBIGUOUS_LABEL,
  confidenceTerm,
  evidenceLevelTerm,
  sourceClassTerm,
  type EvidenceLevelTerm,
  type SourceClassTerm,
} from '../types/domain'

// ---------------------------------------------------------------------------
// Trace stages
// ---------------------------------------------------------------------------

export type TraceStageKey =
  | 'diplotype_call'
  | 'interaction_evidence'
  | 'phenoconversion'
  | 'guideline_match'
  | 'composition'
  | 'ancestry_coverage'

export interface TraceStage {
  readonly key: TraceStageKey
  readonly label: string
  readonly description: string
  /**
   * The literal token the backend module writes into its own trace entries.
   * Checked in stage order, most specific first; a token may match only when no
   * earlier stage's token does.
   */
  readonly token: string
}

/**
 * Stage order mirrors the pipeline (input → diplotype → interaction →
 * phenoconversion → guideline → composition), with the ancestry disclosure
 * last because it is a separate, additive layer that never feeds the
 * recommendation.
 */
export const TRACE_STAGES: readonly TraceStage[] = [
  {
    key: 'diplotype_call',
    label: 'Diplotype call (genotype → star alleles)',
    description:
      'Which starred-allele reference row the genotype input resolved to, and the phenotype that row assigns it. This is the genetic layer.',
    token: 'star_allele_reference',
  },
  {
    key: 'interaction_evidence',
    label: 'Interaction evidence (medications → enzyme)',
    description:
      'Which enzyme-interaction reference rows the active medication list matched, and what the sourced row says about each one.',
    token: 'enzyme_interaction_reference',
  },
  {
    key: 'phenoconversion',
    label: 'Phenoconversion (genetic → effective)',
    description:
      'The arithmetic that was applied to the activity score, and the typed state that resulted. The genetic phenotype is preserved unchanged throughout.',
    token: 'phenoconversion',
  },
  {
    key: 'guideline_match',
    label: 'Guideline match (effective phenotype → sourced row)',
    description:
      'Which sourced guideline row was selected for the effective phenotype, and which branch of it applies.',
    token: 'cpic_guideline',
  },
  {
    key: 'composition',
    label: 'Composition decisions',
    description:
      'Decisions the recommendation composer recorded: how an ambiguous candidate set was handled, or why no dosing output was composed.',
    token: 'recommendation composer:',
  },
  {
    key: 'ancestry_coverage',
    label: 'Ancestry evidence coverage (separate layer)',
    description:
      'Data-availability provenance for the self-reported ancestry label. This layer never alters the phenotype, the activity score or the recommendation.',
    token: 'ancestry flag:',
  },
]

export interface TraceStageView extends TraceStage {
  readonly entries: readonly string[]
}

export interface PartitionedTrace {
  /** Stages in pipeline order, each with the entries that belong to it. */
  readonly stages: readonly TraceStageView[]
  /** Entries that matched no documented token. Preserved verbatim. */
  readonly unclassified: readonly string[]
  /** Total entries seen, so a caller can prove nothing was dropped. */
  readonly totalEntries: number
  /**
   * Stage keys with at least one entry. Used to report a missing layer rather
   * than letting an absent stage look like a checked-and-clean one.
   */
  readonly presentStages: readonly TraceStageKey[]
}

function stageFor(entry: string): TraceStage | null {
  for (const stage of TRACE_STAGES) {
    if (entry.includes(stage.token)) return stage
  }
  return null
}

export function partitionTrace(entries: readonly string[]): PartitionedTrace {
  const buckets = new Map<TraceStageKey, string[]>()
  for (const stage of TRACE_STAGES) buckets.set(stage.key, [])
  const unclassified: string[] = []

  for (const entry of entries) {
    const stage = stageFor(entry)
    if (stage === null) unclassified.push(entry)
    else buckets.get(stage.key)!.push(entry)
  }

  const stages: TraceStageView[] = TRACE_STAGES.map((stage) => ({
    ...stage,
    entries: buckets.get(stage.key) ?? [],
  }))

  return {
    stages,
    unclassified,
    totalEntries: entries.length,
    presentStages: stages.filter((stage) => stage.entries.length > 0).map((stage) => stage.key),
  }
}

/** Ancestry-coverage trace entries, verbatim (used by the Step 6 ancestry section). */
export function ancestryTraceEntries(entries: readonly string[]): readonly string[] {
  return entries.filter((entry) => entry.includes('ancestry flag:'))
}

/** True when the trace contains no entry at all. */
export function traceIsEmpty(entries: readonly string[]): boolean {
  return entries.length === 0
}

// ---------------------------------------------------------------------------
// Structured evidence table
// ---------------------------------------------------------------------------

export type EvidenceRole =
  | 'guideline'
  | 'interaction_applied'
  | 'interaction_consulted_only'
  | 'unclassified'

export interface EvidenceRoleTerm {
  readonly label: string
  readonly description: string
}

const EVIDENCE_ROLE_TERMS: Record<EvidenceRole, EvidenceRoleTerm> = {
  guideline: {
    label: 'Selected guideline row',
    description:
      'The sourced row the recommendation text was taken from. Without it no recommendation is composed.',
  },
  interaction_applied: {
    label: 'Applied — changed the activity score',
    description:
      'This interaction row is also listed in the API\'s contributing_edges, so it moved the activity score used to select the effective phenotype. The match is made against contributing_edges; no prose is interpreted.',
  },
  interaction_consulted_only: {
    label: 'Consulted — disclosed only',
    description:
      'This interaction row was returned and disclosed, but it is NOT in contributing_edges: it did not change the activity score. This is a sourced no-op, not an omission.',
  },
  unclassified: {
    label: 'Unrecognised evidence kind',
    description:
      'This build does not recognise this evidence kind. It is displayed verbatim and no interpretation is implied.',
  },
}

export interface EvidenceField {
  readonly name: string
  readonly value: string
}

export interface EvidenceRow {
  readonly kind: string
  readonly rowId: string | null
  readonly sourceClass: string | null
  readonly sourceClassTerm: SourceClassTerm
  readonly citation: string
  /** True when the API returned no citation for this row. */
  readonly citationMissing: boolean
  readonly fields: readonly EvidenceField[]
  readonly role: EvidenceRole
  readonly roleTerm: EvidenceRoleTerm
}

function normalize(value: string): string {
  return value.trim().toLowerCase()
}

/** Interaction-row key: the same (drug, type, strength) triple the API gates on. */
function interactionKey(drug: string, type: string, strength: string): string {
  return `${normalize(drug)}|${normalize(type)}|${normalize(strength)}`
}

function readField(value: unknown): string | null {
  if (typeof value === 'string') return value
  if (typeof value === 'number') return String(value)
  return null
}

export function buildEvidenceRows(data: RecommendationResponse): readonly EvidenceRow[] {
  const appliedKeys = new Set(
    data.contributing_edges.map((edge) =>
      interactionKey(edge.drug, edge.interaction_type, edge.strength),
    ),
  )

  return data.evidence_sources.map((source) => {
    const citation = (source.citation ?? '').trim()
    const rowId = source.row_id === null || source.row_id === undefined ? null : String(source.row_id)
    const fields: EvidenceField[] = Object.entries(source.fields ?? {}).map(([name, value]) => ({
      name,
      value: readField(value) ?? 'not reported',
    }))

    let role: EvidenceRole
    if (source.kind === 'cpic_guideline') {
      role = 'guideline'
    } else if (source.kind === 'enzyme_interaction_reference') {
      const key = interactionKey(
        readField(source.fields?.drug) ?? '',
        readField(source.fields?.interaction_type) ?? '',
        readField(source.fields?.strength) ?? '',
      )
      role = appliedKeys.has(key) ? 'interaction_applied' : 'interaction_consulted_only'
    } else {
      role = 'unclassified'
    }

    return {
      kind: source.kind,
      rowId,
      sourceClass: source.source_class ?? null,
      sourceClassTerm: sourceClassTerm(source.source_class ?? null),
      citation,
      citationMissing: citation === '',
      fields,
      role,
      roleTerm: EVIDENCE_ROLE_TERMS[role],
    }
  })
}

/** Kind labels for the summary. Unrecognised kinds are labelled verbatim. */
const KIND_LABELS: Record<string, string> = {
  cpic_guideline: 'CPIC guideline row',
  enzyme_interaction_reference: 'Enzyme-interaction reference row',
}

export interface EvidenceKindCount {
  readonly kind: string
  readonly label: string
  readonly count: number
}

export interface EvidenceSummary {
  readonly total: number
  readonly isEmpty: boolean
  readonly byKind: readonly EvidenceKindCount[]
  /** Rows the API returned without a citation — reported, never filled in. */
  readonly rowsMissingCitation: readonly string[]
  readonly hasGuidelineRow: boolean
  readonly hasInteractionRow: boolean
  /**
   * `contributing_edges` entries with no matching evidence row. Non-empty means
   * the API listed an interaction as having changed the score without returning
   * the row that justifies it.
   */
  readonly unmatchedContributedEdges: readonly string[]
}

export function summarizeEvidence(data: RecommendationResponse): EvidenceSummary {
  const rows = buildEvidenceRows(data)
  const counts = new Map<string, number>()
  for (const row of rows) counts.set(row.kind, (counts.get(row.kind) ?? 0) + 1)

  const interactionRowKeys = new Set(
    rows
      .filter((row) => row.kind === 'enzyme_interaction_reference')
      .map((row) => {
        const value = (name: string) => row.fields.find((f) => f.name === name)?.value ?? ''
        return interactionKey(value('drug'), value('interaction_type'), value('strength'))
      }),
  )

  const unmatchedContributedEdges = data.contributing_edges
    .filter(
      (edge) =>
        !interactionRowKeys.has(interactionKey(edge.drug, edge.interaction_type, edge.strength)),
    )
    .map((edge) => `${edge.drug} (${edge.strength} ${edge.interaction_type})`)

  return {
    total: rows.length,
    isEmpty: rows.length === 0,
    byKind: [...counts.entries()].map(([kind, count]) => ({
      kind,
      label: KIND_LABELS[kind] ?? `${kind} (unrecognised kind)`,
      count,
    })),
    rowsMissingCitation: rows.filter((row) => row.citationMissing).map((row) => row.kind),
    hasGuidelineRow: rows.some((row) => row.kind === 'cpic_guideline'),
    hasInteractionRow: rows.some((row) => row.kind === 'enzyme_interaction_reference'),
    unmatchedContributedEdges,
  }
}

// ---------------------------------------------------------------------------
// Structured confidence signals (Prompt 11 §2/§7)
// ---------------------------------------------------------------------------

export type SignalSeverity = 'info' | 'caution'

export interface EvidenceSignal {
  readonly key: string
  readonly question: string
  readonly label: string
  readonly value: string
  readonly detail: string
  readonly severity: SignalSeverity
}

export interface SignalInput {
  readonly data: RecommendationResponse
  /** The `/diplotype` layer, when the paired call produced one. */
  readonly geneticConfidence: string | null
  readonly geneticAmbiguous: boolean
  readonly geneticLayerAvailable: boolean
}

/**
 * Every structured signal the UI can state about this answer.
 *
 * These are the contract's own structured states (confidence, effective_state,
 * ambiguity, evidence_level, contributing_edges, ancestry coverage,
 * recommendation_action) — never a computed score, never inferred from prose.
 * A signal that is absent from the response is reported as absent, so an
 * unchecked question cannot look like a satisfied one.
 */
export function deriveEvidenceSignals(input: SignalInput): readonly EvidenceSignal[] {
  const { data } = input
  const signals: EvidenceSignal[] = []

  const level: EvidenceLevelTerm = evidenceLevelTerm(data.evidence_level)
  signals.push({
    key: 'evidence_classification',
    question: 'Which evidence supports this?',
    label: 'Evidence classification of the selected row',
    value: level.label,
    detail: level.description,
    severity: level.isUnrecognised ? 'caution' : 'info',
  })

  const changed = data.contributing_edges.length > 0
  const changeDetail = changed
    ? `Listed in the API's contributing_edges: ${data.contributing_edges
        .map((edge) => `${edge.drug} (${edge.strength} ${edge.interaction_type})`)
        .join(', ')}.`
    : data.phenoconversion_applied
      ? 'The API reported phenoconversion_applied=true but listed no contributing_edges.'
      : 'No active medication is listed in contributing_edges, so no medication changed the activity score. Any medication disclosed without a score change appears under interaction disclosures.'
  signals.push({
    key: 'medication_change',
    question: 'Did medication change the phenotype?',
    label: 'Medication effect on the phenotype',
    value: changed
      ? `Yes — ${data.contributing_edges.length} interaction(s) changed the activity score`
      : 'No — no interaction changed the activity score',
    detail: changeDetail,
    severity: changed && !data.phenoconversion_applied ? 'caution' : 'info',
  })

  signals.push({
    key: 'effective_state',
    question: 'Is there uncertainty?',
    label: 'Phenoconversion state',
    value: data.effective_state,
    detail:
      data.effective_state === 'resolved'
        ? 'The API reports a definite sourced effective phenotype for this medication list.'
        : 'The API reports that no definite effective phenotype exists in this state; a dosing recommendation must not be composed from it.',
    severity: data.effective_state === 'resolved' ? 'info' : 'caution',
  })

  const confidence = confidenceSignalFor(input)
  signals.push(confidence)

  signals.push({
    key: 'ambiguity',
    question: 'Is there uncertainty?',
    label: 'Diplotype ambiguity',
    value: data.is_ambiguous ? 'A candidate set was returned' : 'No ambiguity flag was returned',
    detail: data.is_ambiguous
      ? 'The genotype did not resolve to a single diplotype. The candidate set travels with this result and is listed above; it is never collapsed to one confident answer.'
      : 'The API returned is_ambiguous=false for this result.',
    severity: 'info',
  })

  signals.push(ancestrySignalFor(data))

  signals.push({
    key: 'dosing_action',
    question: 'Why did VEDA produce this?',
    label: 'Dosing action',
    value: data.recommendation_action,
    detail:
      data.recommendation_action === 'no_recommendation'
        ? 'No dose is being recommended by this response. The sourced text is presented as text, not as a dose.'
        : 'The selected sourced row supplies the text shown above.',
    severity: data.recommendation_action === 'no_recommendation' ? 'caution' : 'info',
  })

  const disclosures = data.interaction_warnings.length
  signals.push({
    key: 'interaction_disclosures',
    question: 'Is there uncertainty?',
    label: 'Interaction disclosures',
    value:
      disclosures === 0
        ? 'None returned'
        : `${disclosures} disclosure(s) returned`,
    detail:
      disclosures === 0
        ? 'The API returned no interaction_warnings for this result.'
        : 'These are the engine’s own disclosures, shown verbatim above. A disclosure is not a phenotype change.',
    severity: 'info',
  })

  return signals
}

function confidenceSignalFor(input: SignalInput): EvidenceSignal {
  const { geneticConfidence, geneticAmbiguous, geneticLayerAvailable } = input

  if (geneticAmbiguous) {
    return {
      key: 'diplotype_confidence',
      question: 'Is there uncertainty?',
      label: 'Diplotype call confidence',
      value: CONFIDENCE_AMBIGUOUS_LABEL,
      detail:
        'The paired /diplotype call reported an ambiguous diplotype, so no single confident genotype interpretation exists for this result.',
      severity: 'caution',
    }
  }

  if (!geneticLayerAvailable) {
    return {
      key: 'diplotype_confidence',
      question: 'Is there uncertainty?',
      label: 'Diplotype call confidence',
      value: 'Not available — the /diplotype call did not return a usable layer',
      detail:
        'The /recommend response does not carry a confidence value (confidence exists on /diplotype only), and the paired call did not supply one. No confidence is claimed for the genotype interpretation.',
      severity: 'caution',
    }
  }

  const term = confidenceTerm(geneticConfidence)
  const severity: SignalSeverity =
    term.isHigh && !term.isUnrecognised && !term.isMissing ? 'info' : 'caution'
  return {
    key: 'diplotype_confidence',
    question: 'Is there uncertainty?',
    label: 'Diplotype call confidence',
    value: term.label,
    detail: term.description,
    severity,
  }
}

function ancestrySignalFor(data: RecommendationResponse): EvidenceSignal {
  const coverage = data.ancestry_coverage
  if (!coverage) {
    return {
      key: 'ancestry_coverage',
      question: 'Is ancestry evidence sparse?',
      label: 'Ancestry evidence coverage',
      value: 'Not assessed — no self-reported ancestry was supplied',
      detail:
        'The API omits ancestry_coverage entirely when no self-reported ancestry is supplied, so no coverage assessment exists for this result. Ancestry is never used to interpret the genotype.',
      severity: 'info',
    }
  }
  const status = coverage.status
  return {
    key: 'ancestry_coverage',
    question: 'Is ancestry evidence sparse?',
    label: 'Ancestry evidence coverage',
    value: `${ANCESTRY_COVERAGE_LABELS[status]} (${status}) for ${coverage.self_reported_ancestry}`,
    detail:
      status === 'covered'
        ? 'Published frequency reference data exist for every allele of this diplotype and the selected ancestry label. This is a data-availability statement only.'
        : status === 'sparse'
          ? 'Published frequency reference data exist but are flagged sparse for this ancestry label. This is a data-availability limitation, not a clinical conclusion.'
          : 'No matching frequency reference row exists for at least one allele of this diplotype and this ancestry label, so coverage cannot be assessed. Nothing is inferred from population frequencies about this patient.',
    severity: status === 'covered' ? 'info' : 'caution',
  }
}
