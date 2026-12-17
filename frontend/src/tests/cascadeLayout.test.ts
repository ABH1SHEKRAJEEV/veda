/**
 * Cascade layout tests (Prompt 10 §7/§9/§11).
 *
 * The layout is presentation-only, so what matters here is that it is TOTAL
 * (never NaN, never a throw), DETERMINISTIC (identical input → identical
 * geometry, so re-renders are stable), and that a malformed edge set is
 * disclosed rather than drawn as if the direction meant something.
 */
import { describe, expect, it } from 'vitest'

import type { CascadeEdge } from '../state/cascadeGraph'
import {
  CASCADE_STATUS_LABELS,
  NODE_ID,
  buildCascadeGraph,
  type CascadeGraphInput,
} from '../state/cascadeGraph'
import { detectCycles, layoutCascade } from '../state/cascadeLayout'

function model(overrides: Partial<CascadeGraphInput> = {}) {
  return buildCascadeGraph({
    gene: 'CYP2D6',
    geneticPhenotype: 'normal',
    effectivePhenotype: 'poor',
    effectiveState: 'resolved',
    geneticActivityScore: 2,
    effectiveActivityScore: 0,
    edges: [],
    evidenceSources: [],
    activeMedications: [],
    recommendationAction: 'recommendation_provided',
    queryState: 'resolved',
    ...overrides,
    // Explicit, because a `Partial` spread widens the field to `| undefined`.
    targetDrug: overrides.targetDrug ?? null,
  })
}

function interactionSources(drugs: readonly string[]) {
  return drugs.map((drug, index) => ({
    kind: 'enzyme_interaction_reference',
    row_id: String(index + 1),
    source_class: null,
    citation: 'Flockhart Table classification (PMC12246248)',
    fields: { drug, enzyme: 'CYP2D6', interaction_type: 'inhibitor', strength: 'strong' },
  }))
}

function guidelineSource() {
  return {
    kind: 'cpic_guideline',
    row_id: '4',
    source_class: 'cpic_guideline',
    citation: 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype',
    fields: { gene: 'CYP2D6', drug: 'codeine', phenotype: 'poor' },
  }
}

/** The evaluated drug plus one perpetrator: both relationship types at once. */
function modelWithTargetDrug() {
  return model({
    targetDrug: 'codeine',
    activeMedications: ['bupropion'],
    evidenceSources: [...interactionSources(['bupropion']), guidelineSource()],
  })
}

function numbersAreFinite(layout: ReturnType<typeof layoutCascade>): boolean {
  const values = [
    ...layout.nodes.flatMap((node) => [node.x, node.y, node.width, node.height]),
    ...layout.edges.flatMap((edge) => [edge.x1, edge.y1, edge.x2, edge.y2, edge.labelX, edge.labelY]),
  ]
  return values.every((value) => Number.isFinite(value))
}

describe('layoutCascade — total and deterministic', () => {
  it('places every node with finite geometry for a single-node graph', () => {
    const layout = layoutCascade(model(), CASCADE_STATUS_LABELS)
    expect(layout.nodes).toHaveLength(4)
    expect(numbersAreFinite(layout)).toBe(true)
  })

  it('produces identical geometry for identical input (no randomness)', () => {
    const a = layoutCascade(model({ activeMedications: ['bupropion'] }), CASCADE_STATUS_LABELS)
    const b = layoutCascade(model({ activeMedications: ['bupropion'] }), CASCADE_STATUS_LABELS)
    expect(JSON.stringify(a)).toBe(JSON.stringify(b))
  })

  it('grows vertically with the number of medications instead of overlapping', () => {
    const one = layoutCascade(model({ activeMedications: ['a'] }), CASCADE_STATUS_LABELS)
    const many = layoutCascade(
      model({ activeMedications: ['a', 'b', 'c', 'd', 'e', 'f', 'g'] }),
      CASCADE_STATUS_LABELS,
    )
    expect(many.height).toBeGreaterThan(one.height)
    // Medication nodes are stacked, never stacked on the same point.
    const ys = many.nodes.filter((n) => n.kind === 'medication').map((n) => n.y)
    expect(new Set(ys).size).toBe(ys.length)
  })

  it('handles an empty model without producing an invalid layout', () => {
    const layout = layoutCascade(
      { nodes: [], edges: [], interactions: [], medicationCount: 0, issues: [] },
      CASCADE_STATUS_LABELS,
    )
    expect(layout.nodes).toEqual([])
    expect(layout.edges).toEqual([])
    expect(layout.width).toBeGreaterThan(0)
    expect(layout.height).toBeGreaterThan(0)
  })

  it('skips an edge whose endpoint was never placed, rather than emitting NaN', () => {
    const layout = layoutCascade(
      {
        nodes: [],
        edges: [
          {
            id: 'edge:ghost',
            kind: 'interaction',
            from: 'medication:ghost',
            to: 'enzyme',
            status: 'unknown',
            label: 'ghost',
            interactionId: null,
          },
        ],
        interactions: [],
        medicationCount: 0,
        issues: [],
      },
      CASCADE_STATUS_LABELS,
    )
    expect(layout.edges).toEqual([])
  })

  it('labels every node with its status text and its full, untruncated label', () => {
    const longDrug = 'a-very-long-medication-name-that-does-not-fit'
    const layout = layoutCascade(
      model({ activeMedications: [longDrug] }),
      CASCADE_STATUS_LABELS,
    )
    const node = layout.nodes.find((n) => n.kind === 'medication')!
    expect(node.fullLabel).toBe(longDrug)
    expect(node.displayLabel.length).toBeLessThan(longDrug.length)
    expect(node.statusLabel).toBe(CASCADE_STATUS_LABELS[node.status])
    expect(node.fullText).toContain(node.statusLabel)
  })

  it('draws a disconnected component without dropping it', () => {
    // No medications: the genetic → enzyme → effective → recommendation chain is
    // disconnected from the medication column, and must still be placed.
    const layout = layoutCascade(model(), CASCADE_STATUS_LABELS)
    expect(layout.nodes.map((n) => n.kind)).toContain('genetic_phenotype')
    expect(layout.edges.some((edge) => edge.kind === 'baseline')).toBe(true)
  })

  it('gives every interaction edge a selectable interaction id', () => {
    const layout = layoutCascade(
      model({
        activeMedications: ['bupropion'],
        evidenceSources: interactionSources(['bupropion']),
      }),
      CASCADE_STATUS_LABELS,
    )
    const interactionEdges = layout.edges.filter((edge) => edge.kind === 'interaction')
    expect(interactionEdges).toHaveLength(1)
    expect(interactionEdges[0]!.interactionId).toBe('bupropion|inhibitor|strong')
  })
})

describe('layoutCascade — the evaluated drug gets its own lane', () => {
  it('places every node the model produced, for every node kind', () => {
    const built = modelWithTargetDrug()
    const layout = layoutCascade(built, CASCADE_STATUS_LABELS)

    // The regression this guards: a node kind with no placement rule is dropped
    // from the drawing AND from the accessible tables, silently, at runtime.
    expect(layout.nodes.map((node) => node.id).sort()).toEqual(
      built.nodes.map((node) => node.id).sort(),
    )
    expect(layout.nodes.some((node) => node.kind === 'target_drug')).toBe(true)
    expect(numbersAreFinite(layout)).toBe(true)
  })

  it('gives every node drawn text, so no kind is missing a truncation width', () => {
    const layout = layoutCascade(modelWithTargetDrug(), CASCADE_STATUS_LABELS)
    for (const node of layout.nodes) {
      expect(node.displayLabel.length, `${node.kind} display label`).toBeGreaterThan(0)
      expect(node.statusLabel, `${node.kind} status label`).toBeTruthy()
      expect(node.detail, `${node.kind} provenance`).toBeTruthy()
    }
  })

  it('truncates a long target-drug label instead of drawing an empty one', () => {
    const layout = layoutCascade(
      model({ targetDrug: 'a-very-long-evaluated-drug-name', evidenceSources: [guidelineSource()] }),
      CASCADE_STATUS_LABELS,
    )
    const node = layout.nodes.find((entry) => entry.kind === 'target_drug')!
    expect(node.fullLabel).toBe('Target drug: a-very-long-evaluated-drug-name')
    expect(node.displayLabel.length).toBe(22)
  })

  it('keeps the target drug out of the perpetrator rows and labels its own lane', () => {
    const layout = layoutCascade(modelWithTargetDrug(), CASCADE_STATUS_LABELS)
    const medication = layout.nodes.find((node) => node.kind === 'medication')!
    const targetDrug = layout.nodes.find((node) => node.kind === 'target_drug')!

    expect(targetDrug.y).toBeGreaterThan(medication.y)
    const labels = layout.columns.map((column) => column.label)
    expect(labels).toContain('Target drug (evaluated)')
    expect(labels).toContain('Active medications (perpetrators)')
    // The lane label is drawn at its own band, not stacked on the stage headers.
    const lane = layout.columns.find((column) => column.key === 'target_drug')!
    expect(lane.y).toBeGreaterThan(18)
  })

  it('draws the recommendation basis from the target drug into the enzyme column', () => {
    const layout = layoutCascade(modelWithTargetDrug(), CASCADE_STATUS_LABELS)
    const enzyme = layout.nodes.find((node) => node.kind === 'enzyme')!
    const edge = layout.edges.find((entry) => entry.kind === 'recommendation_basis')

    expect(edge).toBeDefined()
    expect(edge!.from).toBe(NODE_ID.targetDrug)
    expect(edge!.to).toBe(NODE_ID.enzyme)
    expect(edge!.label).toBe('CPIC guideline')
    expect(edge!.status).toBe('normal')
    // The guideline evidence row travels with the edge rather than being dropped.
    expect(edge!.interactionId).toBe('4')
    // It lands on the enzyme node's own box, not in the blank space beside it:
    // the target-drug lane sits below the axis, so a flat line would miss.
    expect(edge!.x2).toBe(enzyme.x)
    expect(edge!.y2).toBe(enzyme.y + enzyme.height / 2)
    expect(edge!.x1).toBeLessThan(edge!.x2)

    const targetDrug = layout.nodes.find((node) => node.kind === 'target_drug')!
    expect(edge!.x1).toBe(targetDrug.x + targetDrug.width)
    expect(edge!.y1).toBe(targetDrug.y + targetDrug.height / 2)
  })

  it('lays out no target-drug lane when the API returned no target drug', () => {
    const layout = layoutCascade(model(), CASCADE_STATUS_LABELS)
    expect(layout.nodes.some((node) => node.kind === 'target_drug')).toBe(false)
    expect(layout.columns.map((column) => column.key)).not.toContain('target_drug')
    expect(layout.edges.some((edge) => edge.kind === 'recommendation_basis')).toBe(false)
  })
})

describe('detectCycles — discloses an impossible payload instead of drawing it', () => {
  const edge = (id: string, from: string, to: string): CascadeEdge => ({
    id,
    kind: 'interaction',
    from,
    to,
    status: 'normal',
    label: id,
    interactionId: null,
  })

  it('returns nothing for the layered model the renderer produces', () => {
    const layout = layoutCascade(
      model({ activeMedications: ['bupropion'], evidenceSources: interactionSources(['bupropion']) }),
      CASCADE_STATUS_LABELS,
    )
    const built = model({
      activeMedications: ['bupropion'],
      evidenceSources: interactionSources(['bupropion']),
    })
    expect(detectCycles(built.edges)).toEqual([])
    expect(layout.nodes.length).toBeGreaterThan(0)
  })

  it('reports the offending edges when a cycle is present', () => {
    expect(detectCycles([edge('e1', 'a', 'b'), edge('e2', 'b', 'a')])).toEqual(['e2'])
  })

  it('terminates on a self-loop', () => {
    expect(detectCycles([edge('e1', 'a', 'a')])).toEqual(['e1'])
  })

  it('returns nothing for an empty edge set', () => {
    expect(detectCycles([])).toEqual([])
  })
})
