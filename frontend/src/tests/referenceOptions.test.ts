import { describe, expect, it } from 'vitest'

// Vite `?raw` imports of the authoritative seed files. They are read at
// transform time, so this needs no Node type definitions and no test-only
// runtime file IO. The CSVs are outside the Vite root, but only test modules
// import them - they are not part of the production bundle.
import cpicGuidelinesCsv from '../../../supabase/seed-data/cpic_guidelines.csv?raw'
import enzymeInteractionsCsv from '../../../supabase/seed-data/enzyme_interactions.csv?raw'
import starAllelesCsv from '../../../supabase/seed-data/star_alleles.csv?raw'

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

// ---------------------------------------------------------------------------
// Parity with the authoritative seed CSVs
// ---------------------------------------------------------------------------

/** Minimal RFC4180-ish reader: the seed files contain quoted cells with commas. */
function parseCsv(text: string): Array<Record<string, string>> {
  const rows: string[][] = []
  let row: string[] = []
  let cell = ''
  let inQuotes = false
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (inQuotes) {
      if (ch === '"' && text[i + 1] === '"') {
        cell += '"'
        i += 1
      } else if (ch === '"') {
        inQuotes = false
      } else {
        cell += ch
      }
    } else if (ch === '"') {
      inQuotes = true
    } else if (ch === ',') {
      row.push(cell)
      cell = ''
    } else if (ch === '\n') {
      row.push(cell)
      rows.push(row)
      row = []
      cell = ''
    } else if (ch !== '\r') {
      cell += ch
    }
  }
  if (cell !== '' || row.length > 0) {
    row.push(cell)
    rows.push(row)
  }
  const [header, ...body] = rows
  return body
    .filter((r) => r.length === header.length && r.some((v) => v !== ''))
    .map((r) => Object.fromEntries(header.map((key, idx) => [key, r[idx]])))
}

const SEED = {
  star_alleles: parseCsv(starAllelesCsv),
  cpic_guidelines: parseCsv(cpicGuidelinesCsv),
  enzyme_interactions: parseCsv(enzymeInteractionsCsv),
} as const

/**
 * The dropdown lists are a transcription of the seed CSVs (see the module
 * header). These tests make the transcription checkable instead of a comment:
 * a bare `pnpm test` now fails if a seed row is added, renamed or removed
 * without regenerating `options.ts`.
 *
 * Regression this guards: the UI used to offer a clopidogrel indication
 * ("other cardiovascular") that the CPIC seed table did not carry, so selecting
 * it could only ever produce a 404. Parity is the fix. The lists stay
 * non-authoritative for clinical output — the server still re-validates every
 * value (engineering rule 8).
 */
describe('reference options match the committed seed data', () => {
  it('offers exactly the diplotypes present in star_alleles.csv', () => {
    const seed = SEED.star_alleles
    for (const gene of GENES.map((option) => option.value)) {
      const fromSeed = seed.filter((r) => r.gene === gene).map((r) => r.diplotype)
      const offered = (DIPLOTYPES_BY_GENE[gene] ?? []).map((option) => option.value)
      expect(new Set(offered), `${gene} diplotype list drifted from the seed`).toEqual(
        new Set(fromSeed),
      )
    }
    // No gene may be offered without seed rows.
    for (const gene of Object.keys(DIPLOTYPES_BY_GENE)) {
      expect(seed.some((r) => r.gene === gene), `${gene} has no seed rows`).toBe(true)
    }
  })

  it('offers exactly the guideline indications in cpic_guidelines.csv', () => {
    const seed = SEED.cpic_guidelines
    for (const [gene, drugs] of Object.entries(TARGET_DRUGS_BY_GENE)) {
      for (const drug of drugs.map((option) => option.value)) {
        const fromSeed = seed
          .filter((r) => r.gene === gene && r.drug_name === drug)
          .map((r) => r.indication)
        const offered = (INDICATIONS_BY_GENE_DRUG[`${gene}|${drug}`] ?? []).map(
          (option) => option.value,
        )
        expect(
          new Set(offered),
          `${gene}/${drug} indication list drifted from the seed`,
        ).toEqual(new Set(fromSeed))
      }
    }
  })

  it('offers exactly the target drugs in cpic_guidelines.csv', () => {
    const seed = SEED.cpic_guidelines
    for (const gene of GENES.map((option) => option.value)) {
      const fromSeed = seed.filter((r) => r.gene === gene).map((r) => r.drug_name)
      const offered = (TARGET_DRUGS_BY_GENE[gene] ?? []).map((option) => option.value)
      expect(new Set(offered), `${gene} target drug list drifted from the seed`).toEqual(
        new Set(fromSeed),
      )
    }
  })

  it('offers exactly the perpetrator medications with verbatim seed strengths', () => {
    const seed = SEED.enzyme_interactions
    for (const gene of GENES.map((option) => option.value)) {
      const fromSeed = seed
        .filter((r) => r.enzyme === gene)
        .map((r) => ({ name: r.drug_name, strength: r.strength }))
      const offered = (PERPETRATOR_MEDICATIONS_BY_GENE[gene] ?? []).map((option) => ({
        name: option.value,
        strength: option.strength,
      }))
      expect(offered, `${gene} medication list drifted from the seed`).toEqual(fromSeed)
    }
  })
})
