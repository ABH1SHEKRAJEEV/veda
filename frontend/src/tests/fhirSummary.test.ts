/**
 * `summariseFhirBundle` — the FHIR viewer's derivation (Prompt 12).
 *
 * Every bundle used here was captured from a live `POST /api/v1/recommend`
 * (`fixtures/fhir-bundles.json`), so these assertions describe the API's real
 * output rather than a hand-written imitation of it.
 *
 * The derivation must be TOTAL and HONEST: an absent value is reported absent,
 * an unexpected value is reported as unusable, and nothing is ever filled in.
 */
import { describe, expect, it } from 'vitest'

import {
  FHIR_COMPONENT,
  summariseFhirBundle,
} from '../state/fhirSummary'
import {
  FHIR_BUNDLE_CANDIDATE_SET,
  FHIR_BUNDLE_NO_RECOMMENDATION,
  FHIR_BUNDLE_PHENOCONVERTED,
  FHIR_BUNDLE_POOR_NO_MEDS,
  FHIR_BUNDLE_RANGE_SCORE,
  FHIR_BUNDLE_SPARSE_ANCESTRY,
} from './fixtures'

describe('summariseFhirBundle — real captured bundles', () => {
  it('reads the normal case', () => {
    const summary = summariseFhirBundle(FHIR_BUNDLE_POOR_NO_MEDS)

    expect(summary.available).toBe(true)
    expect(summary.reason).toBeNull()
    expect(summary.bundleType).toBe('collection')
    expect(summary.diplotype).toBe('*4/*4')
    expect(summary.geneticPhenotype).toBe('poor')
    expect(summary.effectivePhenotype).toBe('poor')
    expect(summary.preliminary).toBe(false)
    expect(summary.doNotPerform).toBe(false)
    expect(summary.hasDosageInstruction).toBe(true)
    expect(summary.effectivePhenotypeAbsentReason).toBeNull()
  })

  it('keeps the two phenotypes distinct in the phenoconverted case', () => {
    const summary = summariseFhirBundle(FHIR_BUNDLE_PHENOCONVERTED)

    expect(summary.geneticPhenotype).toBe('normal')
    expect(summary.effectivePhenotype).toBe('poor')
    expect(summary.geneticPhenotype).not.toBe(summary.effectivePhenotype)
  })

  it('counts the documented resource kinds', () => {
    const summary = summariseFhirBundle(FHIR_BUNDLE_PHENOCONVERTED)
    expect(summary.entries).toBe(4)
    expect(summary.resourceKinds).toEqual([
      { resourceType: 'Patient', count: 1 },
      { resourceType: 'Observation', count: 2 },
      { resourceType: 'MedicationRequest', count: 1 },
    ])
  })

  it('reports a declination as a declination, not a dose', () => {
    const summary = summariseFhirBundle(FHIR_BUNDLE_NO_RECOMMENDATION)
    expect(summary.doNotPerform).toBe(true)
    expect(summary.hasDosageInstruction).toBe(false)
    expect(summary.dosageText).toBeNull()
    // The phenotype is still asserted — only the dosing action is withheld.
    expect(summary.effectivePhenotype).toBe('ultrarapid')
  })

  it('marks a flagged candidate set as preliminary', () => {
    const summary = summariseFhirBundle(FHIR_BUNDLE_CANDIDATE_SET)
    expect(summary.preliminary).toBe(true)
    expect(summary.geneticPhenotype).toBe('intermediate')
    // The provisional candidate wording is still inside the bundle verbatim.
    const json = JSON.stringify(FHIR_BUNDLE_CANDIDATE_SET)
    expect(json).toContain('intermediate (provisional)')
    expect(json).toContain('Candidate set — clinical review required')
  })

  it('reports a range activity score without inventing a number', () => {
    const summary = summariseFhirBundle(FHIR_BUNDLE_RANGE_SCORE)
    expect(summary.geneticPhenotype).toBe('ultrarapid')
    expect(summary.effectivePhenotype).toBe('ultrarapid')
    // No single numeric score exists for '>2.25', and none is manufactured.
    expect(JSON.stringify(FHIR_BUNDLE_RANGE_SCORE)).not.toContain('>2.25')
  })

  it('carries the ancestry disclosure without a frequency value', () => {
    const json = JSON.stringify(FHIR_BUNDLE_SPARSE_ANCESTRY)
    expect(json).toContain('status=sparse')
    expect(json).not.toContain('%')
    const summary = summariseFhirBundle(FHIR_BUNDLE_SPARSE_ANCESTRY)
    // The disclosure is not a clinical field and never changes the phenotype.
    expect(summary.effectivePhenotype).toBe('poor')
  })

  it('counts the annotations the bundle carries', () => {
    const summary = summariseFhirBundle(FHIR_BUNDLE_PHENOCONVERTED)
    expect(summary.notes).toBeGreaterThan(0)
  })

  it('exposes the exact component labels the backend writes', () => {
    // If the formatter's labels change, this fails rather than silently
    // reporting "not present" forever.
    const components = (
      FHIR_BUNDLE_PHENOCONVERTED.entry.flatMap((entry) => {
        const components = (entry.resource as { component?: { code?: { text?: string } }[] })
          .component
        return components ?? []
      })
    ).map((component) => component.code?.text)

    expect(components).toContain(FHIR_COMPONENT.geneticPhenotype)
    expect(components).toContain(FHIR_COMPONENT.preservedGeneticPhenotype)
    expect(components).toContain(FHIR_COMPONENT.phenoconversionState)
    expect(components).toContain(FHIR_COMPONENT.phenoconversionApplied)
  })
})

describe('summariseFhirBundle — malformed input', () => {
  it('rejects a value that is not an object', () => {
    for (const raw of [null, undefined, 'Bundle', 42, [], true]) {
      const summary = summariseFhirBundle(raw)
      expect(summary.available).toBe(false)
      expect(summary.reason).toBeTruthy()
    }
  })

  it('rejects a resource that is not a Bundle', () => {
    const summary = summariseFhirBundle({ resourceType: 'MedicationRequest', id: 'x' })
    expect(summary.available).toBe(false)
    expect(summary.reason).toContain('expected a Bundle')
    expect(summary.reason).toContain('MedicationRequest')
  })

  it('rejects a Bundle with no entries rather than showing an empty success', () => {
    const summary = summariseFhirBundle({ resourceType: 'Bundle', type: 'collection', id: 'x', entry: [] })
    expect(summary.available).toBe(false)
    expect(summary.reason).toBe('the bundle carries no entries')
  })

  it('never invents a phenotype for a value that is absent', () => {
    const summary = summariseFhirBundle({
      resourceType: 'Bundle',
      type: 'collection',
      id: 'minimal',
      entry: [
        {
          fullUrl: 'urn:uuid:a',
          resource: { resourceType: 'Observation', id: 'a', status: 'final', code: { text: 'x' } },
        },
      ],
    })
    expect(summary.available).toBe(true)
    expect(summary.diplotype).toBeNull()
    expect(summary.geneticPhenotype).toBeNull()
    expect(summary.effectivePhenotype).toBeNull()
    expect(summary.effectivePhenotypeAbsentReason).toBeNull()
    expect(summary.hasDosageInstruction).toBe(false)
    expect(summary.doNotPerform).toBe(false)
  })

  it('reports a data-absent reason when no effective phenotype is asserted', () => {
    const summary = summariseFhirBundle({
      resourceType: 'Bundle',
      type: 'collection',
      id: 'absent',
      entry: [
        {
          fullUrl: 'urn:uuid:a',
          resource: {
            resourceType: 'Observation',
            id: 'a',
            status: 'final',
            code: { text: 'CYP2D6 effective phenotype (medication-adjusted)' },
            dataAbsentReason: { text: 'No definite effective phenotype', coding: [{ code: 'unknown' }] },
          },
        },
      ],
    })
    expect(summary.effectivePhenotype).toBeNull()
    expect(summary.effectivePhenotypeAbsentReason).toBe('No definite effective phenotype')
  })

  it('does not treat a boolean component value as a phenotype string', () => {
    const summary = summariseFhirBundle({
      resourceType: 'Bundle',
      type: 'collection',
      id: 'b',
      entry: [
        {
          fullUrl: 'urn:uuid:a',
          resource: {
            resourceType: 'Observation',
            id: 'a',
            status: 'final',
            code: { text: 'CYP2D6 diplotype call' },
            component: [
              { code: { text: FHIR_COMPONENT.ambiguityFlag }, valueBoolean: true },
            ],
          },
        },
      ],
    })
    expect(summary.geneticPhenotype).toBeNull()
  })
})
