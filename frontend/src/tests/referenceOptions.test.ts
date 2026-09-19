import { describe, expect, it } from 'vitest'

import {
  ANCESTRY_OPTIONS,
  DIPLOTYPES_BY_GENE,
  GENES,
  INDICATIONS_BY_GENE_DRUG,
  PERPETRATOR_MEDICATIONS_BY_GENE,
  TARGET_DRUGS_BY_GENE,
  isIndicationRequired,
  medicationOptions,
} from '../reference/options'

describe('reference option lists', () => {
  it('has unique gene values', () => {
    const values = GENES.map((option) => option.value)
    expect(new Set(values).size).toBe(values.length)
    expect(values).toContain('CYP2D6')
  })

  it('has unique diplotypes per gene', () => {
    for (const [gene, options] of Object.entries(DIPLOTYPES_BY_GENE)) {
      const values = options.map((option) => option.value)
      expect(new Set(values).size, `${gene} has duplicate diplotypes`).toBe(values.length)
      expect(values.length).toBeGreaterThan(0)
    }
  })

  it('has unique perpetrator medications per gene and never lists a target drug', () => {
    for (const [gene, options] of Object.entries(PERPETRATOR_MEDICATIONS_BY_GENE)) {
      const values = options.map((option) => option.value)
      expect(new Set(values).size, `${gene} has duplicate medications`).toBe(values.length)

      const drugs = (TARGET_DRUGS_BY_GENE[gene] ?? []).map((option) => option.value)
      for (const targetDrug of drugs) {
        // The target drug is not a perpetrator; sending it is a 400 invalid_input.
        expect(values, `${gene} lists its own target drug ${targetDrug}`).not.toContain(targetDrug)
      }
    }
  })

  it('records the sourced strength verbatim so a BLOCKED-CONFLICTING row is disclosed', () => {
    const terbinafine = medicationOptions('CYP2D6').find((option) => option.value === 'terbinafine')
    expect(terbinafine?.strength).toBe('BLOCKED-CONFLICTING')
  })

  it('requires an indication only for pairs with more than one sourced branch', () => {
    expect(isIndicationRequired('CYP2C19', 'clopidogrel')).toBe(true)
    expect(isIndicationRequired('CYP2D6', 'codeine')).toBe(false)
    expect(INDICATIONS_BY_GENE_DRUG['CYP2C19|clopidogrel']?.length).toBeGreaterThan(1)
  })

  it('offers no target drug for CYP2C9 (warfarin is a separate module)', () => {
    expect(TARGET_DRUGS_BY_GENE.CYP2C9).toEqual([])
  })

  it('uses the canonical ancestry input vocabulary with unique labels', () => {
    const values = ANCESTRY_OPTIONS.map((option) => option.value)
    expect(new Set(values).size).toBe(values.length)
    expect(values).toContain('South Asian')
    // 'South Asian' and 'Central/South Asian' are distinct seed labels and must
    // not be collapsed into one input option (addendum §6.3).
    expect(values).not.toContain('Central/South Asian')
  })
})
