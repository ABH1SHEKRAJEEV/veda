/**
 * Cascade graph model — the semantic layer between the API payload and any
 * renderer.
 *
 * NON-NEGOTIABLE (Prompt 10 §2/§3, AGENTS.md Rules #1/#3): every node and every
 * edge below is constructed from a STRUCTURED field the API returned. Nothing is
 * inferred, matched out of prose, or duplicated from the clinical rules:
 *
 *   medication node        ← the active medication list the request carried
 *   interaction row        ← `evidence_sources[kind=enzyme_interaction_reference]`
 *                            ({drug, enzyme, interaction_type, strength, row_id, citation})
 *   "changed" interaction  ← membership in `contributing_edges` (the API's own
 *                            list of medications that moved the activity score)
 *   enzyme node            ← `evidence_sources[].fields.enzyme` / the queried gene
 *   genetic phenotype node ← `genetic_phenotype` (never medication-adjusted)
 *   effective phenotype    ← `effective_phenotype` + the typed `effective_state`
 *   recommendation node    ← `recommendation_action` (the API's dosing gate)
 *   target drug node       ← `target_drug` (the drug being asked about — never an
 *                            active medication, so never a perpetrator)
 *   recommendation basis  ← `evidence_sources[kind=cpic_guideline]` (the sourced
 *                            guideline row the recommendation was gated on)
 *   whole-query states     ← the workflow state the client classified
 *
 * The engine's `interaction_warnings` prose is deliberately NOT parsed to
 * classify a drug: attributing a warning to a medication would require
 * substring-matching clinical prose, and a wrong attribution in a graph is a
 * fabricated clinical relationship. Warnings are rendered verbatim alongside the
 * graph instead.
 *
 * There is no `any` here and no unguarded field access: an unexpected or missing
 * value degrades to the `unknown` status rather than throwing, so no payload can
 * crash the page (Prompt 10 §7).
 */
import type {
  ContributingEdge,
  EffectiveState,
  EvidenceSource,
  RecommendationAction,
} from '../types/api'
import type { WorkflowState } from './workflowState'

// ---------------------------------------------------------------------------
// Visual status vocabulary (Prompt 10 §8)
// ---------------------------------------------------------------------------

/**
 * The complete visual vocabulary. Six values, used identically for nodes, edges,
 * legend entries and list rows — and every one of them is always rendered with
 * its text label, never by colour or pattern alone.
 */
export type CascadeStatus =
  | 'normal'
  | 'changed'
  | 'uncertain'
  | 'unsupported'
  | 'conflicting'
  | 'unknown'

export const CASCADE_STATUS_LABELS: Record<CascadeStatus, string> = {
  normal: 'Normal',
  changed: 'Changed',
  uncertain: 'Uncertain',
  unsupported: 'Unsupported',
  conflicting: 'Conflicting',
  unknown: 'Unknown',
}

export const CASCADE_STATUS_MEANINGS: Record<CascadeStatus, string> = {
  normal: 'Sourced and resolved — nothing is unresolved about this element.',
  changed: 'This element actually changed the computed activity score.',
  uncertain:
    'The API returned this element but its effect was not applied, or could not be resolved.',
  unsupported: 'No sourced reference row exists, so nothing is computed or recommended here.',
  conflicting: 'The reference data for this element is disputed across sources and was not scored.',
  unknown: 'The API did not report a status for this element.',
}

/** The reason vocabulary for an individual interaction (more precise than the visual status). */
export type InteractionStatus =
  | 'applied'
  | 'disclosed_only'
  | 'no_row_returned'
  | 'blocked'
  | 'not_queried'

export const INTERACTION_STATUS_LABELS: Record<InteractionStatus, string> = {
  applied: 'Applied — changed the activity score',
  disclosed_only: 'Disclosed only — did not change the activity score',
  no_row_returned: 'No interaction row returned for this medication',
  blocked: 'Not scored — the reference data is disputed',
  not_queried: 'Not evaluated — this query produced no clinical result',
}

/**
 * The edge label for a medication the API returned no structured row for.
 *
 * Split out because "the API returned no row" and "the API was never asked"
 * are different facts, and only one of them may be asserted in each case.
 */
export const INTERACTION_EDGE_LABELS: Record<'no_row_returned' | 'not_queried', string> = {
  no_row_returned: 'no interaction row returned',
  not_queried: 'not evaluated (no clinical result)',
}

export function interactionStatusToCascadeStatus(status: InteractionStatus): CascadeStatus {
  switch (status) {
    case 'applied':
      return 'changed'
    case 'disclosed_only':
      return 'uncertain'
    case 'no_row_returned':
      return 'unknown'
    case 'blocked':
      return 'conflicting'
    // No successful response exists, so no clinical status is known. `unknown`
    // is the vocabulary's existing value for "nothing was reported"; the
    // distinct meaning is carried by the text label, not by a new colour.
    case 'not_queried':
      return 'unknown'
  }
}

// ---------------------------------------------------------------------------
// Graph primitives
// ---------------------------------------------------------------------------

export type CascadeNodeKind =
  | 'medication'
  | 'enzyme'
  | 'genetic_phenotype'
  | 'effective_phenotype'
  | 'recommendation'
  | 'target_drug'

export type CascadeEdgeKind = 'interaction' | 'baseline' | 'transformation' | 'consequence' | 'recommendation_basis'

export interface CascadeNode {
  readonly id: string
  readonly kind: CascadeNodeKind
  /** Full, untruncated label. Truncation is a renderer concern. */
  readonly label: string
  readonly sublabel: string
  readonly status: CascadeStatus
  /** Short provenance sentence — what API field this node came from. */
  readonly detail: string
}

export interface CascadeEdge {
  readonly id: string
  readonly kind: CascadeEdgeKind
  readonly from: string
  readonly to: string
  readonly status: CascadeStatus
  readonly label: string
  /**
   * The record this edge depicts: the interaction record for an `interaction`
   * edge, and the guideline evidence **row id** for a `recommendation_basis`
   * edge (that is the row the relationship came from).
   */
  readonly interactionId: string | null
}

/**
 * One interaction the API reported, with its provenance.
 *
 * Every field except the two derived booleans/strings below is copied from the
 * API. `applied` is membership in `contributing_edges`; `clinicalEffect` states
 * that membership as a sentence — it asserts nothing beyond the API's own data.
 */
export interface InteractionRecord {
  readonly id: string
  readonly drug: string
  readonly enzyme: string
  readonly interactionType: string
  readonly strength: string
  readonly status: InteractionStatus
  readonly visualStatus: CascadeStatus
  readonly clinicalEffect: string
  /** `evidence_sources` row id, or null when the API returned no row for it. */
  readonly rowId: string | null
  readonly citation: string | null
  readonly sourceClass: string | null
}

export interface CascadeGraphModel {
  readonly nodes: readonly CascadeNode[]
  readonly edges: readonly CascadeEdge[]
  readonly interactions: readonly InteractionRecord[]
  readonly medicationCount: number
  /** Data-shape notes for the developer/clinician; never silent mutations. */
  readonly issues: readonly string[]
}

/**
 * The whole-query state, taken from the workflow state the client classified.
 *
 * `pending` covers every case where no clinical answer exists to draw.
 */
export type CascadeQueryState =
  | 'pending'
  | 'resolved'
  | 'unresolved'
  | 'conflict'
  | 'unsupported'

export interface CascadeGraphInput {
  readonly gene: string
  readonly geneticPhenotype: string | null
  readonly effectivePhenotype: string | null
  readonly effectiveState: EffectiveState | null
  readonly geneticActivityScore: number | null
  readonly effectiveActivityScore: number | null
  readonly edges: readonly ContributingEdge[]
  readonly evidenceSources: readonly EvidenceSource[]
  readonly activeMedications: readonly string[]
  readonly recommendationAction: RecommendationAction | null
  readonly queryState: CascadeQueryState
  readonly targetDrug: string | null
}

// ---------------------------------------------------------------------------
// Defensive field reads
// ---------------------------------------------------------------------------

function readField(
  fields: Record<string, string | number | null>,
  key: string,
): string {
  const value = fields[key]
  if (typeof value === 'string') return value.trim()
  if (typeof value === 'number') return String(value)
  return ''
}

function normalizeDrug(drug: string): string {
  return drug.trim().toLowerCase()
}

function interactionKey(drug: string, type: string, strength: string): string {
  return `${normalizeDrug(drug)}|${type.trim().toLowerCase()}|${strength.trim().toLowerCase()}`
}

function titleCase(value: string): string {
  return value ? value.charAt(0).toUpperCase() + value.slice(1) : value
}

// ---------------------------------------------------------------------------
// Node / edge identifiers
// ---------------------------------------------------------------------------

export const NODE_ID = {
  enzyme: 'enzyme',
  genetic: 'genetic-phenotype',
  effective: 'effective-phenotype',
  recommendation: 'recommendation',
  medication: (drug: string) => `medication:${normalizeDrug(drug)}`,
  targetDrug: 'target-drug',
} as const

// ---------------------------------------------------------------------------
// Mapping the workflow state onto a query state
// ---------------------------------------------------------------------------

/**
 * Translate the classified workflow state into the graph's query state.
 *
 * `effectiveState` is consulted only to distinguish a resolved phenoconversion
 * from an unresolved one; the rest maps one-to-one from the state the API
 * produced.
 */
export function cascadeQueryState(
  status: WorkflowState['status'],
  effectiveState: EffectiveState | null,
): CascadeQueryState {
  switch (status) {
    case 'recommendation_available':
    case 'no_recommendation':
      return effectiveState !== null && effectiveState !== 'resolved' ? 'unresolved' : 'resolved'
    case 'ambiguous':
    case 'insufficient_evidence':
      return 'unresolved'
    case 'conflict':
      return 'conflict'
    case 'unsupported':
      return 'unsupported'
    // idle / empty / loading / indication_required / validation_error /
    // network_error: no clinical answer exists to draw.
    default:
      return 'pending'
  }
}

// ---------------------------------------------------------------------------
// Builder
// ---------------------------------------------------------------------------

interface RawInteractionRow {
  readonly drug: string
  readonly enzyme: string
  readonly interactionType: string
  readonly strength: string
  readonly rowId: string | null
  readonly citation: string | null
  readonly sourceClass: string | null
}

function collectInteractionRows(
  sources: readonly EvidenceSource[],
  gene: string,
  issues: string[],
): RawInteractionRow[] {
  const rows: RawInteractionRow[] = []
  const seen = new Set<string>()

  for (const source of sources) {
    if (source.kind !== 'enzyme_interaction_reference') continue
    const fields = source.fields ?? {}
    const drug = readField(fields, 'drug')
    if (!drug) {
      issues.push('An enzyme-interaction evidence row carried no drug name and was not drawn.')
      continue
    }
    const row: RawInteractionRow = {
      drug,
      enzyme: readField(fields, 'enzyme') || gene,
      interactionType: readField(fields, 'interaction_type') || 'unknown',
      strength: readField(fields, 'strength') || 'unknown',
      rowId: source.row_id ? String(source.row_id) : null,
      citation: source.citation || null,
      sourceClass: source.source_class ?? null,
    }
    // Duplicate edges: the same (drug, row) reported twice would double-count a
    // pathway visually. Collapse it and say so rather than drawing it twice.
    const key = `${normalizeDrug(row.drug)}|${row.rowId ?? `${row.interactionType}|${row.strength}`}`
    if (seen.has(key)) {
      issues.push(`A duplicate interaction row for ${row.drug} was collapsed into one edge.`)
      continue
    }
    seen.add(key)
    rows.push(row)
  }

  return rows
}

/**
 * Build the graph model.
 *
 * Total by construction: any missing or unexpected field yields `unknown`
 * status, never a throw. Deterministic: identical input yields an identical
 * model (asserted by test), so re-renders are stable.
 */
export function buildCascadeGraph(input: CascadeGraphInput): CascadeGraphModel {
  const issues: string[] = []
  const gene = input.gene.trim()
  const { queryState } = input

  // --- Medication order: the supplied list first, then anything the API
  // --- reported that was not in it (defensive: never drop API-reported data).
  const medicationOrder: string[] = []
  const seenDrugs = new Set<string>()
  for (const medication of input.activeMedications) {
    const key = normalizeDrug(medication)
    if (!key || seenDrugs.has(key)) continue
    seenDrugs.add(key)
    medicationOrder.push(medication.trim())
  }

  const rawRows = collectInteractionRows(input.evidenceSources, gene, issues)
  for (const edge of input.edges) {
    if (!edge.drug) {
      issues.push('A contributing edge carried no drug name and was not drawn.')
    }
  }

  for (const row of rawRows) {
    const key = normalizeDrug(row.drug)
    if (!seenDrugs.has(key)) {
      seenDrugs.add(key)
      medicationOrder.push(row.drug)
      issues.push(
        `The API reported an interaction for ${row.drug}, which was not in the supplied medication list; it is shown for completeness.`,
      )
    }
  }

  // --- Enzyme node status
  const enzymeStatus: CascadeStatus =
    queryState === 'conflict'
      ? 'conflicting'
      : queryState === 'unsupported'
        ? 'unsupported'
        : queryState === 'pending'
          ? 'unknown'
          : 'normal'

  const nodes: CascadeNode[] = []
  const edges: CascadeEdge[] = []
  const interactions: InteractionRecord[] = []

  nodes.push({
    id: NODE_ID.enzyme,
    kind: 'enzyme',
    label: gene || 'No gene selected',
    sublabel: 'Enzyme / queried pathway',
    status: enzymeStatus,
    detail: !gene
      ? 'No gene has been selected, so no interaction rows exist for this cascade.'
      : queryState === 'pending'
        ? 'The queried gene. No clinical result exists for this query yet, so no interaction row is claimed for it.'
        : 'The queried gene. Interaction rows the API returned for it are drawn as incoming edges.',
  })

  // --- Medication nodes + interaction edges
  for (const drug of medicationOrder) {
    const drugRows = rawRows.filter((row) => normalizeDrug(row.drug) === normalizeDrug(drug))
    const drugApplied = input.edges.filter((edge) => normalizeDrug(edge.drug) === normalizeDrug(drug))
    const appliedRowKeys = new Set(
      drugApplied.map((edge) => interactionKey(edge.drug, edge.interaction_type, edge.strength)),
    )

    // A whole-query state OVERRIDES every per-interaction claim. For a query
    // that was never scored there is no truthful "this medication changed the
    // score": `contributing_edges` cannot be relied on when no sourced row
    // exists (unsupported), no answer exists yet (pending), or the reference
    // data itself is disputed (conflict). Without this precedence the
    // per-record `applied` flag would win and the graph would assert a
    // clinical effect that the query never computed.
    //
    // `pending` and `unsupported` must NOT use 'no_row_returned'. That status
    // asserts a specific API finding — "the response carried no row for this
    // medication" — which is unknowable in both states: in `pending` no
    // successful response exists at all (idle form, or a validation/network
    // error), and in `unsupported` the request was refused before any
    // interaction was assessed. Reporting an interaction as absent when it was
    // never evaluated is a false negative, and for this dataset it pointed the
    // wrong way clinically: esomeprazole/omeprazole are strong CYP2C19
    // inhibitors and carry an FDA boxed warning against concomitant use with
    // clopidogrel, so "no interaction row" would have understated a real risk.
    const interactionOverride: InteractionStatus | null =
      queryState === 'conflict'
        ? 'blocked'
        : queryState === 'unsupported' || queryState === 'pending'
          ? 'not_queried'
          : null

    const drugStatus: InteractionStatus =
      interactionOverride ??
      (drugApplied.length > 0
        ? 'applied'
        : drugRows.length > 0
          ? 'disclosed_only'
          : 'no_row_returned')

    // Build one record per structured row, plus one for an applied edge that has
    // no matching row (so no API-reported interaction is ever dropped).
    const records: RawInteractionRow[] = [...drugRows]
    for (const edge of drugApplied) {
      const key = interactionKey(edge.drug, edge.interaction_type, edge.strength)
      if (!records.some((row) => interactionKey(row.drug, row.interactionType, row.strength) === key)) {
        records.push({
          drug: edge.drug,
          enzyme: gene || 'unknown',
          interactionType: edge.interaction_type || 'unknown',
          strength: edge.strength || 'unknown',
          rowId: null,
          citation: null,
          sourceClass: null,
        })
        issues.push(
          `An applied interaction for ${edge.drug} had no matching evidence row; the edge is drawn from contributing_edges alone.`,
        )
      }
    }

    const drugRecords: InteractionRecord[] = []

    if (records.length === 0) {
      const record = makeInteractionRecord(
        {
          drug,
          enzyme: gene || 'unknown',
          interactionType: 'unknown',
          strength: 'unknown',
          rowId: null,
          citation: null,
          sourceClass: null,
        },
        drugStatus,
      )
      drugRecords.push(record)
      interactions.push(record)
      edges.push({
        id: `edge:${record.id}`,
        kind: 'interaction',
        from: NODE_ID.medication(drug),
        to: NODE_ID.enzyme,
        status: record.visualStatus,
        label:
          drugStatus === 'not_queried'
            ? INTERACTION_EDGE_LABELS.not_queried
            : INTERACTION_EDGE_LABELS.no_row_returned,
        interactionId: record.id,
      })
    } else {
      for (const row of records) {
        const applied = appliedRowKeys.has(
          interactionKey(row.drug, row.interactionType, row.strength),
        )
        const record = makeInteractionRecord(
          row,
          drugStatus,
          interactionOverride === null && applied ? 'applied' : undefined,
        )
        drugRecords.push(record)
        interactions.push(record)
        edges.push({
          id: `edge:${record.id}`,
          kind: 'interaction',
          from: NODE_ID.medication(drug),
          to: NODE_ID.enzyme,
          status: record.visualStatus,
          label: `${record.strength} ${record.interactionType}`,
          interactionId: record.id,
        })
      }
    }

    // A medication node reads "changed" exactly when the API listed it as
    // contributing to the activity score; otherwise it takes the per-drug
    // status. Derived from `drugRecords`, never from prose. The whole-query
    // states take precedence, exactly as they do on the enzyme, effective and
    // recommendation nodes, so all five node kinds agree on the query state.
    const nodeStatus: CascadeStatus =
      queryState === 'conflict'
        ? 'conflicting'
        : queryState === 'unsupported'
          ? 'unsupported'
          : queryState === 'pending'
            ? 'unknown'
            : drugRecords.some((record) => record.status === 'applied')
              ? 'changed'
              : interactionStatusToCascadeStatus(drugStatus)

    nodes.push({
      id: NODE_ID.medication(drug),
      kind: 'medication',
      label: drug,
      sublabel: 'Active medication (perpetrator)',
      status: nodeStatus,
      detail:
        records.length > 0
          ? `${records.length} interaction row(s) returned for this medication.`
          : queryState === 'pending'
            ? 'This medication was not evaluated: no clinical result exists for this query, so no interaction row is claimed.'
            : 'No interaction row was returned for this medication in this query.',
    })
  }

  // --- Genetic baseline node
  const geneticStatus: CascadeStatus =
    queryState === 'unsupported' || queryState === 'conflict'
      ? enzymeStatus
      : input.geneticPhenotype
        ? 'normal'
        : 'unknown'
  nodes.push({
    id: NODE_ID.genetic,
    kind: 'genetic_phenotype',
    label: input.geneticPhenotype ?? 'not resolved',
    sublabel: 'Genetic phenotype (genotype only)',
    status: geneticStatus,
    detail: 'Derived from the genotype alone. No medication has been applied to this value.',
  })
  edges.push({
    id: 'edge:baseline',
    kind: 'baseline',
    from: NODE_ID.genetic,
    to: NODE_ID.enzyme,
    status: geneticStatus === 'normal' ? 'normal' : geneticStatus,
    label: 'baseline (no medications)',
    interactionId: null,
  })

  // --- Effective phenotype node
  const effectiveStatus: CascadeStatus =
    queryState === 'conflict'
      ? 'conflicting'
      : queryState === 'unsupported'
        ? 'unsupported'
        : queryState === 'pending'
          ? 'unknown'
          : input.effectiveState !== null && input.effectiveState !== 'resolved'
            ? 'uncertain'
            : 'normal'

  nodes.push({
    id: NODE_ID.effective,
    kind: 'effective_phenotype',
    label: input.effectivePhenotype ?? 'not resolved',
    sublabel: 'Effective phenotype (medication-adjusted)',
    status: effectiveStatus,
    detail:
      input.effectiveActivityScore === null
        ? `Phenoconversion state: ${input.effectiveState ?? 'not available'}. No single numeric activity score was reported.`
        : `Effective activity score ${input.effectiveActivityScore} (genetic ${input.geneticActivityScore ?? 'undefined'}).`,
  })

  edges.push({
    id: 'edge:transformation',
    kind: 'transformation',
    from: NODE_ID.enzyme,
    to: NODE_ID.effective,
    status: effectiveStatus,
    label:
      input.effectiveState === null
        ? 'no phenoconversion result'
        : `effective_state: ${input.effectiveState}`,
    interactionId: null,
  })

  // --- Recommendation consequence node
  const recommendationStatus: CascadeStatus =
    input.recommendationAction === 'recommendation_provided'
      ? 'normal'
      : input.recommendationAction === 'present_candidates_for_clinical_review'
        ? 'uncertain'
        : input.recommendationAction === 'no_recommendation'
          ? 'unsupported'
          : 'unknown'

  nodes.push({
    id: NODE_ID.recommendation,
    kind: 'recommendation',
    label: input.recommendationAction ?? 'no recommendation result',
    sublabel: 'Recommendation consequence',
    status: recommendationStatus,
    detail:
      input.recommendationAction === 'no_recommendation'
        ? 'Dosing guidance is withheld: the selected sourced row declines to recommend.'
        : input.recommendationAction === null
          ? 'No recommendation consequence exists for this query.'
          : 'A recommendation consequence exists for this query.',
  })

  edges.push({
    id: 'edge:consequence',
    kind: 'consequence',
    from: NODE_ID.effective,
    to: NODE_ID.recommendation,
    status: recommendationStatus,
    label: input.recommendationAction ?? 'no recommendation result',
    interactionId: null,
  })

  // --- Target drug recommendation basis
  //
  // The evaluated drug is NOT an active medication: `target_drug` is the drug the
  // question was asked about, and `enzyme_interactions.csv` deliberately holds no
  // phenoconversion row for it (API_SPEC.md, `/phenoconvert`). Its gene
  // relationship is the CPIC guideline row the recommendation was gated on, so it
  // is drawn from that structured row — never from the recommendation prose.
  if (input.targetDrug) {
    const guidelineSrc = input.evidenceSources.find(
      (src) => src.kind === 'cpic_guideline'
    )
    if (guidelineSrc) {
      // Composed only from the row's OWN structured fields. `gene`, `drug` and
      // `phenotype` are the keys the API sets for this row kind; a key that was
      // not returned is omitted rather than rendered as "undefined".
      const guidelineFields = guidelineSrc.fields ?? {}
      const guidelineGene = readField(guidelineFields, 'gene')
      const guidelineDrug = readField(guidelineFields, 'drug')
      const guidelinePhenotype = readField(guidelineFields, 'phenotype')
      const guidelineSubject = [guidelineGene, guidelineDrug].filter(Boolean).join(' / ')
      const guidelineBasis = [
        guidelineSubject ? `CPIC guideline row for ${guidelineSubject}` : 'CPIC guideline row',
        guidelinePhenotype ? `phenotype band ${guidelinePhenotype}` : null,
        guidelineSrc.row_id ? `evidence row ${guidelineSrc.row_id}` : null,
      ].filter((piece): piece is string => piece !== null)

      nodes.push({
        id: NODE_ID.targetDrug,
        kind: 'target_drug',
        label: `Target drug: ${input.targetDrug}`,
        sublabel: 'Evaluated drug — not a perpetrator',
        status: 'normal',
        detail: `The evaluated drug, from the API's target_drug field. Guideline basis: ${guidelineBasis.join(' — ')}.`,
      })
      edges.push({
        id: `edge:recommendation_basis:${guidelineSrc.row_id ?? 'unknown'}`,
        kind: 'recommendation_basis',
        from: NODE_ID.targetDrug,
        to: NODE_ID.enzyme,
        status: 'normal',
        label: 'CPIC guideline',
        interactionId: guidelineSrc.row_id ?? null,
      })
    }
  }

  return {
    nodes,
    edges,
    interactions,
    medicationCount: medicationOrder.length,
    issues,
  }
}

function makeInteractionRecord(
  row: RawInteractionRow,
  fallbackStatus: InteractionStatus,
  forcedStatus?: InteractionStatus,
): InteractionRecord {
  const status: InteractionStatus = forcedStatus ?? fallbackStatus
  return {
    id: `${normalizeDrug(row.drug)}|${row.interactionType}|${row.strength}`,
    drug: row.drug,
    enzyme: row.enzyme,
    interactionType: row.interactionType,
    strength: row.strength,
    status,
    visualStatus: interactionStatusToCascadeStatus(status),
    clinicalEffect: describeClinicalEffect(row.drug, row.enzyme, status),
    rowId: row.rowId,
    citation: row.citation,
    sourceClass: row.sourceClass,
  }
}

/**
 * State the interaction's effect using only what the API reported.
 *
 * The engine's arithmetic rule text lives in `reasoning_path` and is rendered
 * verbatim in Step 6's trace; this function must not restate it, because
 * restating a dosing rule from memory is exactly the fabrication AGENTS.md
 * Rule #1 forbids.
 */
function describeClinicalEffect(
  drug: string,
  enzyme: string,
  status: InteractionStatus,
): string {
  switch (status) {
    case 'applied':
      return `${titleCase(drug)} is listed in the API's contributing_edges for ${enzyme}: it changed the activity score used to select the effective phenotype.`
    case 'disclosed_only':
      return `${titleCase(drug)} has a sourced interaction row for ${enzyme} but does NOT appear in contributing_edges, so the activity score was not changed by it.`
    case 'no_row_returned':
      return `The API returned no interaction row for ${drug} and ${enzyme}, so no relationship is asserted here.`
    case 'not_queried':
      // No claim about the API's data is made here, because no clinical result
      // exists to claim it from. Stating "no interaction row" would be a
      // fabricated negative finding (AGENTS.md Rule #15).
      return `No effect is claimed either way: this query produced no clinical result, so ${drug} was never evaluated against ${enzyme}'s reference rows.`
    case 'blocked':
      return `${titleCase(drug)} was not scored: the reference data for this interaction list is disputed, so no effect is claimed.`
  }
}

// ---------------------------------------------------------------------------
// Renderer helpers
// ---------------------------------------------------------------------------

/** Truncate for SVG display; the full text always remains in the accessible list. */
export function truncateLabel(text: string, max: number): string {
  if (text.length <= max) return text
  return `${text.slice(0, Math.max(0, max - 1))}\u2026`
}

/** Every legend entry, in a fixed order, with its text label and meaning. */
export const CASCADE_LEGEND: readonly {
  readonly status: CascadeStatus
  readonly label: string
  readonly meaning: string
}[] = (
  ['normal', 'changed', 'uncertain', 'unsupported', 'conflicting', 'unknown'] as const
).map((status) => ({
  status,
  label: CASCADE_STATUS_LABELS[status],
  meaning: CASCADE_STATUS_MEANINGS[status],
}))
