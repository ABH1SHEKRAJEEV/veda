import { describe, expect, it } from 'vitest'

import { shiftDirection } from '../components/cascadeShift'

describe('shiftDirection — presentation of the genetic → effective comparison', () => {
  it('reports no shift when the phenotypes are equal', () => {
    expect(shiftDirection('normal', 'normal', 'resolved')).toBe('unchanged')
  })

  it('reports a reduced shift when the effective phenotype is lower', () => {
    expect(shiftDirection('normal', 'poor', 'resolved')).toBe('reduced')
    expect(shiftDirection('normal', 'intermediate', 'resolved')).toBe('reduced')
  })

  it('reports an increased shift when the effective phenotype is higher', () => {
    expect(shiftDirection('intermediate', 'normal', 'resolved')).toBe('increased')
  })

  it('refuses to imply a direction for an unresolved effective state', () => {
    expect(shiftDirection('normal', 'indeterminate', 'indeterminate_genotype')).toBe('indeterminate')
    expect(shiftDirection('normal', 'indeterminate', 'insufficient_data')).toBe('indeterminate')
  })

  it('does not order a phenotype value outside the sourced vocabulary', () => {
    expect(shiftDirection('normal', 'made-up-band', 'resolved')).toBe('indeterminate')
  })
})
