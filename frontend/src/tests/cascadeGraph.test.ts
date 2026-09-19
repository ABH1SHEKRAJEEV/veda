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

describe('cascade vocabulary and helpers', () => {
  it('maps every interaction status onto exactly one visual status', () => {
    expect(interactionStatusToCascadeStatus('applied')).toBe('changed')
    expect(interactionStatusToCascadeStatus('disclosed_only')).toBe('uncertain')
    expect(interactionStatusToCascadeStatus('no_row_returned')).toBe('unknown')
    expect(interactionStatusToCascadeStatus('blocked')).toBe('conflicting')
    for (const status of ['applied', 'disclosed_only', 'no_row_returned', 'blocked'] as const) {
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
