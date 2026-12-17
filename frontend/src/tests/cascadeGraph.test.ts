/**
 * Cascade graph MODEL tests (Prompt 10 §2/§3/§7/§11).
 *
 * The point of these tests is provenance: every node and edge must be traceable
 * to a structured API field, and every degenerate payload must degrade to a
 * disclosure instead of a fabricated relationship.
 */
import { describe, expect, it } from 'vitest'

import type { EvidenceSource, RecommendationAction } from '../types/api'
import {
  CASCADE_LEGEND,
  CASCADE_STATUS_LABELS,
  INTERACTION_EDGE_LABELS,
  INTERACTION_STATUS_LABELS,
  NODE_ID,
  buildCascadeGraph,
  cascadeQueryState,
  interactionStatusToCascadeStatus,
  truncateLabel,
  type CascadeGraphInput,
} from '../state/cascadeGraph'

function interactionRow(
  drug: string,
  overrides: Record<string, string | number | null> = {},
): EvidenceSource {
  return {
    kind: 'enzyme_interaction_reference',
    row_id: '1',
    source_class: null,
    citation: 'Flockhart Table classification (PMC12246248)',
    fields: {
      drug,
      enzyme: 'CYP2D6',
      interaction_type: 'inhibitor',
      strength: 'strong',
      ...overrides,
    },
  }
}

function guidelineRow(): EvidenceSource {
  return {
    kind: 'cpic_guideline',
    row_id: '4',
    source_class: 'cpic_guideline',
    citation: 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype',
    fields: { gene: 'CYP2D6', drug: 'codeine', phenotype: 'poor' },
  }
}

function build(overrides: Partial<CascadeGraphInput> = {}) {
  return buildCascadeGraph({
    gene: 'CYP2D6',
    geneticPhenotype: 'normal',
    effectivePhenotype: 'poor',
    effectiveState: 'resolved',
    geneticActivityScore: 2,
    effectiveActivityScore: 0,
    edges: [{ drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' }],
    evidenceSources: [interactionRow('bupropion'), guidelineRow()],
    activeMedications: ['bupropion'],
    recommendationAction: 'recommendation_provided',
    queryState: 'resolved',
    ...overrides,
    // Explicit, because a `Partial` spread widens the field to `| undefined`.
    // "No target drug" is the default for every test that does not set one.
    targetDrug: overrides.targetDrug ?? null,
  })
}

describe('buildCascadeGraph — every element traces to a structured API field', () => {
  it('draws the four concept kinds required by the spec', () => {
    const model = build()
    expect(model.nodes.map((node) => node.kind)).toEqual([
      'enzyme',
      'medication',
      'genetic_phenotype',
      'effective_phenotype',
      'recommendation',
    ])
  })

  it('keeps the genetic phenotype separate from the effective phenotype', () => {
    const model = build()
    const genetic = model.nodes.find((node) => node.id === NODE_ID.genetic)
    const effective = model.nodes.find((node) => node.id === NODE_ID.effective)

    expect(genetic?.label).toBe('normal')
    expect(genetic?.sublabel).toBe('Genetic phenotype (genotype only)')
    expect(effective?.label).toBe('poor')
    expect(effective?.sublabel).toBe('Effective phenotype (medication-adjusted)')
  })

  it('takes the interaction row from evidence_sources, not from prose', () => {
    const model = build()
    expect(model.interactions).toHaveLength(1)
    expect(model.interactions[0]).toMatchObject({
      drug: 'bupropion',
      enzyme: 'CYP2D6',
      interactionType: 'inhibitor',
      strength: 'strong',
      rowId: '1',
      citation: 'Flockhart Table classification (PMC12246248)',
    })
  })

  it('never reads a guideline row as an interaction', () => {
    const model = build({ activeMedications: [], edges: [], evidenceSources: [guidelineRow()] })
    expect(model.interactions).toHaveLength(0)
    expect(model.nodes.find((node) => node.kind === 'enzyme')?.status).toBe('normal')
  })

  it('marks an interaction "changed" only when contributing_edges lists it', () => {
    const applied = build()
    expect(applied.interactions[0]!.status).toBe('applied')
    expect(applied.nodes.find((node) => node.id === NODE_ID.medication('bupropion'))?.status).toBe(
      'changed',
    )

    // Same evidence row, but the API did NOT list it as contributing.
    const disclosed = build({ edges: [] })
    expect(disclosed.interactions[0]!.status).toBe('disclosed_only')
    expect(
      disclosed.nodes.find((node) => node.id === NODE_ID.medication('bupropion'))?.status,
    ).toBe('uncertain')
    expect(disclosed.interactions[0]!.clinicalEffect).toContain('does NOT appear in contributing_edges')
  })

  it('states the clinical effect in the API\'s own terms without restating a dosing rule', () => {
    const effect = build().interactions[0]!.clinicalEffect
    expect(effect).toContain('contributing_edges')
    expect(effect).not.toMatch(/activity score of \d/) // no arithmetic invented here
  })

  it('carries the recommendation consequence from recommendation_action', () => {
    const model = build({ recommendationAction: 'no_recommendation' })
    const node = model.nodes.find((n) => n.kind === 'recommendation')
    expect(node?.status).toBe('unsupported')
    expect(node?.detail).toContain('withheld')
  })

  it('has a meaning for every visual status it can emit', () => {
    for (const entry of CASCADE_LEGEND) {
      expect(CASCADE_STATUS_LABELS[entry.status]).toBeTruthy()
      expect(entry.meaning).toBeTruthy()
    }
  })
})

describe('buildCascadeGraph — empty and degenerate inputs (Prompt 10 §7)', () => {
  it('produces a single-node graph for no medications', () => {
    const model = build({ activeMedications: [], edges: [], evidenceSources: [] })
    expect(model.medicationCount).toBe(0)
    expect(model.interactions).toHaveLength(0)
    expect(model.nodes.every((node) => node.kind !== 'medication')).toBe(true)
    expect(model.issues).toEqual([])
  })

  it('falls back to "not resolved" labels rather than inventing a phenotype', () => {
    const model = build({
      geneticPhenotype: null,
      effectivePhenotype: null,
      effectiveState: null,
      geneticActivityScore: null,
      effectiveActivityScore: null,
      activeMedications: [],
      edges: [],
      evidenceSources: [],
      recommendationAction: null,
      queryState: 'pending',
    })
    expect(model.nodes.find((n) => n.kind === 'genetic_phenotype')?.label).toBe('not resolved')
    expect(model.nodes.find((n) => n.kind === 'effective_phenotype')?.label).toBe('not resolved')
    expect(model.nodes.find((n) => n.kind === 'effective_phenotype')?.status).toBe('unknown')
  })

  it('draws an explicit "no row returned" edge for a medication with no evidence', () => {
    const model = build({ evidenceSources: [interactionRow('bupropion')], activeMedications: ['aspirin'] })
    const aspirin = model.interactions.find((record) => record.drug === 'aspirin')
    expect(aspirin?.status).toBe('no_row_returned')
    expect(aspirin?.clinicalEffect).toContain('no interaction row')
    expect(aspirin?.rowId).toBeNull()
  })

  it('collapses duplicate evidence rows and discloses that it did', () => {
    const model = build({
      evidenceSources: [interactionRow('bupropion'), interactionRow('bupropion')],
    })
    expect(model.interactions).toHaveLength(1)
    expect(model.issues.join(' ')).toContain('duplicate interaction row')
  })

  it('reports an API interaction for a medication the request did not carry', () => {
    const model = build({
      activeMedications: ['bupropion'],
      evidenceSources: [interactionRow('bupropion'), interactionRow('fluoxetine')],
    })
    expect(model.medicationCount).toBe(2)
    expect(model.issues.join(' ')).toContain('fluoxetine')
  })

  it('draws an applied edge even when no matching evidence row was returned', () => {
    const model = build({ evidenceSources: [] })
    expect(model.interactions).toHaveLength(1)
    expect(model.interactions[0]!.status).toBe('applied')
    expect(model.interactions[0]!.citation).toBeNull()
    expect(model.issues.join(' ')).toContain('no matching evidence row')
  })

  it('drops an evidence row with no drug name instead of drawing an unnamed edge', () => {
    const model = build({
      activeMedications: [],
      edges: [],
      evidenceSources: [{ ...interactionRow('   ') }],
    })
    expect(model.interactions).toHaveLength(0)
    expect(model.issues.join(' ')).toContain('no drug name')
  })

  it('degrades a missing field to "unknown" rather than throwing', () => {
    const model = build({
      evidenceSources: [
        {
          kind: 'enzyme_interaction_reference',
          row_id: '9',
          source_class: null,
          citation: '',
          fields: { drug: 'terbinafine' },
        },
      ],
      activeMedications: ['terbinafine'],
      edges: [],
    })
    const record = model.interactions[0]!
    expect(record.interactionType).toBe('unknown')
    expect(record.strength).toBe('unknown')
    expect(record.enzyme).toBe('CYP2D6') // falls back to the queried gene
  })

  it('labels medications "changed" from contributing_edges only, never from a warning string', () => {
    // A warning naming a medication must not change the graph: warnings are prose.
    const model = build({
      edges: [],
      evidenceSources: [interactionRow('bupropion')],
      activeMedications: ['bupropion'],
    })
    expect(
      model.nodes.find((node) => node.id === NODE_ID.medication('bupropion'))?.status,
    ).not.toBe('changed')
  })
})

describe('buildCascadeGraph — query states propagate to the visual vocabulary', () => {
  it('maps workflow states onto graph query states', () => {
    expect(cascadeQueryState('recommendation_available', 'resolved')).toBe('resolved')
    expect(cascadeQueryState('no_recommendation', 'resolved')).toBe('resolved')
    expect(cascadeQueryState('no_recommendation', 'insufficient_data')).toBe('unresolved')
    expect(cascadeQueryState('ambiguous', null)).toBe('unresolved')
    expect(cascadeQueryState('insufficient_evidence', null)).toBe('unresolved')
    expect(cascadeQueryState('conflict', null)).toBe('conflict')
    expect(cascadeQueryState('unsupported', null)).toBe('unsupported')
    for (const status of ['idle', 'empty', 'loading', 'indication_required', 'validation_error', 'network_error'] as const) {
      expect(cascadeQueryState(status, null)).toBe('pending')
    }
  })

  it('marks every element unsupported for an unsupported combination', () => {
    const model = build({ queryState: 'unsupported' })
    expect(model.nodes.find((n) => n.kind === 'medication')?.status).toBe('unsupported')
    expect(model.nodes.find((n) => n.kind === 'effective_phenotype')?.status).toBe('unsupported')
  })

  it('blocks and flags conflicting reference data instead of scoring it', () => {
    const model = build({ queryState: 'conflict' })
    expect(model.interactions[0]!.status).toBe('blocked')
    expect(model.interactions[0]!.visualStatus).toBe('conflicting')
    expect(model.interactions[0]!.clinicalEffect).toContain('not scored')
  })

  it('shows unresolved phenoconversion as uncertain, not as a resolved value', () => {
    const model = build({
      queryState: 'unresolved',
      effectiveState: 'insufficient_data',
      effectivePhenotype: 'indeterminate',
      effectiveActivityScore: null,
    })
    const node = model.nodes.find((n) => n.kind === 'effective_phenotype')!
    expect(node.status).toBe('uncertain')
    expect(node.detail).toContain('insufficient_data')
  })
})

// ---------------------------------------------------------------------------
// The not-yet-queried state must never assert an API finding
// ---------------------------------------------------------------------------

/**
 * Regression: the empty/error form state used to report "the API returned no
 * interaction row for esomeprazole and CYP2C19".
 *
 * No successful response exists in that state — either the form was never
 * submitted, or the request failed (validation/network), or the API refused the
 * combination — so there was nothing to report a finding *from*. Producing a
 * definite negative finding for an interaction that was never evaluated is a
 * fabricated clinical statement (AGENTS.md Rule #15), and here it pointed the
 * wrong way: esomeprazole/omeprazole are strong CYP2C19 inhibitors with an FDA
 * boxed warning against concomitant use with clopidogrel.
 */
describe('buildCascadeGraph — the pending state claims nothing about the API', () => {
  const pendingWithMedications = (overrides: Partial<CascadeGraphInput> = {}) =>
    build({
      gene: 'CYP2C19',
      geneticPhenotype: null,
      effectivePhenotype: null,
      effectiveState: null,
      geneticActivityScore: null,
      effectiveActivityScore: null,
      edges: [],
      evidenceSources: [],
      activeMedications: ['fluvoxamine', 'esomeprazole'],
      recommendationAction: null,
      queryState: 'pending',
      ...overrides,
    })

  it('labels an unevaluated medication as not queried, not as a missing row', () => {
    const model = pendingWithMedications()
    expect(model.interactions.map((record) => record.drug)).toEqual([
      'fluvoxamine',
      'esomeprazole',
    ])
    for (const record of model.interactions) {
      expect(record.status).toBe('not_queried')
      expect(record.visualStatus).toBe('unknown')
      // The false claim this change removed.
      expect(record.clinicalEffect).not.toContain('no interaction row')
      expect(record.clinicalEffect).not.toContain("The API returned")
      expect(record.clinicalEffect).toContain('No effect is claimed either way')
    }
  })

  it('labels a pending interaction edge as unevaluated, not as an absent row', () => {
    const model = pendingWithMedications()
    const interactionEdges = model.edges.filter((edge) => edge.kind === 'interaction')
    expect(interactionEdges).toHaveLength(2)
    for (const edge of interactionEdges) {
      expect(edge.label).toBe(INTERACTION_EDGE_LABELS.not_queried)
      expect(edge.label).not.toContain('no interaction row')
    }
    // The distinction is preserved for the state where it IS true.
    expect(INTERACTION_EDGE_LABELS.no_row_returned).toContain('no interaction row')
  })

  it('says an unevaluated medication was not evaluated in the node provenance', () => {
    const model = pendingWithMedications()
    for (const drug of ['fluvoxamine', 'esomeprazole']) {
      const node = model.nodes.find((n) => n.id === NODE_ID.medication(drug))!
      expect(node.status).toBe('unknown')
      expect(node.detail).toContain('was not evaluated')
      expect(node.detail).not.toContain('No interaction row was returned')
    }
    const enzyme = model.nodes.find((n) => n.kind === 'enzyme')!
    expect(enzyme.detail).not.toContain('Interaction rows the API returned')
  })

  it('never claims an unchanged score for a query that was never run', () => {
    // Even with a full evidence payload present, a pending query cannot assert
    // that an interaction was applied or disclosed: the answer does not exist.
    const model = pendingWithMedications({
      evidenceSources: [interactionRow('esomeprazole', { enzyme: 'CYP2C19' })],
    })
    for (const record of model.interactions) {
      expect(record.status).toBe('not_queried')
    }
  })

  it('treats an unsupported combination the same way, without inventing a finding', () => {
    const model = pendingWithMedications({ queryState: 'unsupported' })
    for (const record of model.interactions) {
      expect(record.status).toBe('not_queried')
      expect(record.clinicalEffect).not.toContain('The API returned')
    }
    // The nodes still carry the stronger, accurate "unsupported" status.
    expect(model.nodes.find((n) => n.kind === 'enzyme')?.status).toBe('unsupported')
  })

  it('still reports a real returned row when a resolved query disclosed one', () => {
    // The positive path: CYP2C19 + esomeprazole. The API found the row (a strong
    // inhibitor ), recorded it as disclosed-only, and the graph must draw it.
    const model = build({
      gene: 'CYP2C19',
      geneticPhenotype: 'intermediate',
      effectivePhenotype: 'intermediate',
      geneticActivityScore: null,
      effectiveActivityScore: null,
      edges: [],
      activeMedications: ['esomeprazole'],
      evidenceSources: [
        interactionRow('esomeprazole', {
          enzyme: 'CYP2C19',
          strength: 'strong',
          interaction_type: 'inhibitor',
        }),
      ],
      queryState: 'resolved',
    })
    const record = model.interactions.find((r) => r.drug === 'esomeprazole')!
    expect(record.status).toBe('disclosed_only')
    expect(record.strength).toBe('strong')
    expect(record.rowId).toBe('1')
    expect(record.citation).toBe('Flockhart Table classification (PMC12246248)')
    expect(record.clinicalEffect).toContain('does NOT appear in contributing_edges')
    const node = model.nodes.find((n) => n.id === NODE_ID.medication('esomeprazole'))!
    expect(node.detail).toContain('1 interaction row(s) returned')
  })
})

describe('cascade vocabulary and helpers', () => {
  it('maps every interaction status onto exactly one visual status', () => {
    expect(interactionStatusToCascadeStatus('applied')).toBe('changed')
    expect(interactionStatusToCascadeStatus('disclosed_only')).toBe('uncertain')
    expect(interactionStatusToCascadeStatus('no_row_returned')).toBe('unknown')
    expect(interactionStatusToCascadeStatus('blocked')).toBe('conflicting')
    expect(interactionStatusToCascadeStatus('not_queried')).toBe('unknown')
    for (const status of [
      'applied',
      'disclosed_only',
      'no_row_returned',
      'blocked',
      'not_queried',
    ] as const) {
      expect(INTERACTION_STATUS_LABELS[status]).toBeTruthy()
    }
  })

  it('truncates long labels for display but keeps the full text in the model', () => {
    const long = 'a'.repeat(400)
    expect(truncateLabel(long, 24)).toHaveLength(24)
    expect(truncateLabel('short', 24)).toBe('short')

    const model = build({ activeMedications: [long], evidenceSources: [] })
    const node = model.nodes.find((n) => n.id === NODE_ID.medication(long))
    expect(node?.label).toBe(long)
  })

  it('is deterministic: identical input yields an identical model', () => {
    const a = build()
    const b = build()
    expect(JSON.stringify(a)).toBe(JSON.stringify(b))
  })
})

describe('buildCascadeGraph — recommendation actions map to consequences', () => {
  const cases: Array<[RecommendationAction, string]> = [
    ['recommendation_provided', 'normal'],
    ['present_candidates_for_clinical_review', 'uncertain'],
    ['no_recommendation', 'unsupported'],
  ]

  for (const [action, expected] of cases) {
    it(`maps ${action} to a ${expected} consequence`, () => {
      const model = build({ recommendationAction: action })
      const node = model.nodes.find((n) => n.kind === 'recommendation')!
      expect(node.status).toBe(expected)
      expect(node.label).toBe(action)
    })
  }
})
describe('buildCascadeGraph — target drug recommendation basis', () => {
  it('adds a target_drug node and recommendation_basis edge when CPIC guideline evidence present', () => {
    const model = build({
      targetDrug: 'codeine',
    })
    const targetNode = model.nodes.find((n) => n.id === NODE_ID.targetDrug)
    expect(targetNode).toBeTruthy()
    expect(targetNode?.kind).toBe('target_drug')
    expect(targetNode?.label).toBe('Target drug: codeine')
    expect(targetNode?.status).toBe('normal')

    const recEdge = model.edges.find((e) => e.kind === 'recommendation_basis')
    expect(recEdge).toBeTruthy()
    expect(recEdge?.from).toBe(NODE_ID.targetDrug)
    expect(recEdge?.to).toBe(NODE_ID.enzyme)
    expect(recEdge?.status).toBe('normal')
    expect(recEdge?.label).toBe('CPIC guideline')
  })

  it('does not create a medication interaction for the target drug', () => {
    const model = build({
      targetDrug: 'codeine',
      activeMedications: [],
      edges: [],
      evidenceSources: [guidelineRow()],
    })
    // No medication node for codeine
    const medNode = model.nodes.find((n) => n.id === NODE_ID.medication('codeine'))
    expect(medNode).toBeUndefined()
    // No interaction edge for codeine
    const intEdge = model.edges.find(
      (e) => e.kind === 'interaction' && e.from === NODE_ID.medication('codeine')
    )
    expect(intEdge).toBeUndefined()
  })

  it('states the guideline row it used with the API\'s own field names, never "undefined"', () => {
    const node = build({ targetDrug: 'codeine' }).nodes.find((n) => n.kind === 'target_drug')!

    expect(node.label).toBe('Target drug: codeine')
    expect(node.sublabel).toContain('not a perpetrator')
    // A cpic_guideline row carries gene / drug / phenotype — there is no
    // `metabolizer_phenotype` key, and a missing key must not be echoed.
    expect(node.detail).toContain('CPIC guideline row for CYP2D6 / codeine')
    expect(node.detail).toContain('phenotype band poor')
    expect(node.detail).toContain('evidence row 4')
    expect(node.detail).not.toContain('undefined')
  })

  it('omits a guideline field the API did not return instead of printing undefined', () => {
    const node = build({
      targetDrug: 'codeine',
      evidenceSources: [
        {
          kind: 'cpic_guideline',
          row_id: '7',
          source_class: null,
          citation: '',
          fields: { gene: 'CYP2D6' },
        },
      ],
    }).nodes.find((n) => n.kind === 'target_drug')!

    expect(node.detail).toContain('CPIC guideline row for CYP2D6')
    expect(node.detail).toContain('evidence row 7')
    expect(node.detail).not.toContain('undefined')
  })

  it('draws no target-drug node or basis edge when no guideline row was returned', () => {
    const model = build({ targetDrug: 'codeine', evidenceSources: [] })
    expect(model.nodes.some((n) => n.kind === 'target_drug')).toBe(false)
    expect(model.edges.some((e) => e.kind === 'recommendation_basis')).toBe(false)
  })

  it('keeps active medication phenoconversion separate from target drug recommendation basis', () => {
    const model = build({
      targetDrug: 'codeine',
      activeMedications: ['bupropion'],
      edges: [{ drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' }],
      evidenceSources: [interactionRow('bupropion'), guidelineRow()],
    })
    // bupropion medication node exists
    const bupNode = model.nodes.find((n) => n.id === NODE_ID.medication('bupropion'))
    expect(bupNode).toBeTruthy()
    // interaction edge for bupropion
    const bupEdge = model.edges.find(
      (e) => e.kind === 'interaction' && e.from === NODE_ID.medication('bupropion')
    )
    expect(bupEdge).toBeTruthy()
    // target drug node and recommendation_basis edge also exist
    const targetNode = model.nodes.find((n) => n.id === NODE_ID.targetDrug)
    expect(targetNode).toBeTruthy()
    const recEdge = model.edges.find((e) => e.kind === 'recommendation_basis')
    expect(recEdge).toBeTruthy()
  })
})
