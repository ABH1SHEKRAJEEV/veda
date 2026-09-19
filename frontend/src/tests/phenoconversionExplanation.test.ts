import { describe, expect, it } from 'vitest'

import { explainPhenoconversion } from '../state/phenoconversionExplanation'
import type { ExplanationInput } from '../state/phenoconversionExplanation'

const BASE: ExplanationInput = {
  gene: 'CYP2D6',
  geneticPhenotype: 'normal',
  effectivePhenotype: 'normal',
  effectiveState: 'resolved',
  edges: [],
  warnings: [],
  activeMedicationCount: 0,
}

function explain(overrides: Partial<ExplanationInput> = {}) {
  return explainPhenoconversion({ ...BASE, ...overrides })
}

describe('explainPhenoconversion — the two phenotypes differ', () => {
  it('names the medication(s) that moved the activity score', () => {
    const explanation = explain({
      effectivePhenotype: 'poor',
      edges: [{ drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' }],
      activeMedicationCount: 1,
    })

    expect(explanation.kind).toBe('adjusted')
    expect(explanation.adjusted).toBe(true)
    expect(explanation.headline).toContain('1 active medication interaction changed')
    expect(explanation.details).toEqual(['bupropion — strong inhibitor of CYP2D6'])
  })

  it('counts multiple contributing edges with correct pluralisation', () => {
    const explanation = explain({
      effectivePhenotype: 'poor',
      edges: [
        { drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' },
        { drug: 'duloxetine', interaction_type: 'inhibitor', strength: 'moderate' },
      ],
      activeMedicationCount: 2,
    })
    expect(explanation.headline).toContain('2 active medication interactions changed')
    expect(explanation.details).toHaveLength(2)
  })
})

describe('explainPhenoconversion — the two phenotypes match', () => {
  it('says equality is definitional when no medication is selected', () => {
    const explanation = explain({ activeMedicationCount: 0 })
    expect(explanation.kind).toBe('no_medications')
    expect(explanation.adjusted).toBe(false)
    expect(explanation.headline).toContain('no medication adjustment is possible')
    expect(explanation.headline).toContain('not the system ignoring medication input')
  })

  it('discloses why a selected medication did not change the score', () => {
    const explanation = explain({
      activeMedicationCount: 1,
      warnings: [
        'amiodarone is a weak CYP2D6 inhibitor — disclosed per CPIC, but weak inhibitors do not adjust the activity score (no phenotype shift).',
      ],
    })
    expect(explanation.kind).toBe('no_adjustment_disclosed')
    expect(explanation.adjusted).toBe(false)
    expect(explanation.headline).toContain('No selected medication changed the CYP2D6 activity score')
    expect(explanation.details[0]).toContain('amiodarone is a weak CYP2D6 inhibitor')
  })

  it('does not invent a reason when the API returned no disclosure', () => {
    const explanation = explain({ activeMedicationCount: 1 })
    expect(explanation.kind).toBe('no_adjustment')
    expect(explanation.details).toEqual([
      'The API returned no interaction disclosures for this medication list.',
    ])
  })
})

describe('explainPhenoconversion — unresolved and unavailable', () => {
  it('never reports the genetic value as an effective phenotype when unresolved', () => {
    const explanation = explain({
      geneticPhenotype: 'normal',
      effectivePhenotype: 'indeterminate',
      effectiveState: 'insufficient_data',
      activeMedicationCount: 1,
      warnings: ['bupropion is a moderate inducer with no sourced phenotype-shift rule'],
    })
    expect(explanation.kind).toBe('unresolved')
    expect(explanation.adjusted).toBe(false)
    expect(explanation.headline).toContain('No definite effective phenotype is reported')
    expect(explanation.headline).toContain('not the unadjusted genetic phenotype')
  })

  it('reports that no effective phenotype exists when none was computed', () => {
    const explanation = explain({ effectivePhenotype: null, effectiveState: null })
    expect(explanation.kind).toBe('not_available')
    expect(explanation.adjusted).toBe(false)
  })
})
