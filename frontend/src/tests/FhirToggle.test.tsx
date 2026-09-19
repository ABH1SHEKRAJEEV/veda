/**
 * `FhirToggle` — the FHIR output viewer (Prompt 12).
 *
 * The component's job is to present what the API returned and to claim nothing
 * more than that. These tests check the three honest outcomes:
 *
 *   - a real bundle → the bundle's own structure and values;
 *   - no bundle    → an explicit "not returned" note + the raw response labelled
 *                    as NOT a FHIR resource (a fabricated resource would be a
 *                    clinical misrepresentation);
 *   - a bad value  → "not a usable bundle", shown as-is.
 *
 * They also check the two safety claims a clinician could be misled by: a
 * declination must read as "no dose", and the interoperability scope must be
 * disclosed rather than implied.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { FhirToggle } from '../components/FhirToggle'
import {
  FHIR_BUNDLE_CANDIDATE_SET,
  FHIR_BUNDLE_NO_RECOMMENDATION,
  FHIR_BUNDLE_PHENOCONVERTED,
  FHIR_BUNDLE_POOR_NO_MEDS,
  withFhirBundle,
  recommendationWith,
} from './fixtures'

afterEach(cleanup)

function open(response = withFhirBundle()) {
  render(<FhirToggle response={response} />)
  fireEvent.click(screen.getByTestId('fhir-toggle'))
}

describe('FhirToggle — collapsed', () => {
  it('is collapsed until asked, and reports its state', () => {
    render(<FhirToggle response={withFhirBundle()} />)
    const toggle = screen.getByTestId('fhir-toggle')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByTestId('fhir-resource')).toBeNull()

    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByTestId('fhir-resource')).toBeTruthy()

    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
  })
})

describe('FhirToggle — a real bundle', () => {
  it('shows the bundle structure and the two distinct phenotypes', () => {
    open(withFhirBundle({}, FHIR_BUNDLE_PHENOCONVERTED))

    expect(screen.getByTestId('fhir-entry-count').textContent).toBe('4')
    expect(screen.getByTestId('fhir-resource-kinds').textContent).toBe(
      'Patient ×1, Observation ×2, MedicationRequest ×1',
    )
    expect(screen.getByTestId('fhir-diplotype').textContent).toBe('*1/*2')
    expect(screen.getByTestId('fhir-genetic-phenotype').textContent).toBe('normal')
    expect(screen.getByTestId('fhir-effective-phenotype').textContent).toBe('poor')
    expect(screen.getByTestId('fhir-observation-status').textContent).toBe('final')
  })

  it('states that no EHR is connected and that the official validator was not run', () => {
    open(withFhirBundle({}, FHIR_BUNDLE_PHENOCONVERTED))
    const body = screen.getByTestId('fhir-resource').textContent ?? ''
    expect(body).toContain('demonstrative output')
    expect(body).toMatch(/No EHR or hospital system is connected/i)
    expect(body).toMatch(/official HL7 validator/i)
  })

  it('shows the raw JSON exactly as the API returned it', () => {
    open(withFhirBundle({}, FHIR_BUNDLE_PHENOCONVERTED))
    const raw = screen.getByTestId('raw-fhir-json')
    expect(JSON.parse(raw.textContent ?? '')).toEqual(FHIR_BUNDLE_PHENOCONVERTED)
  })

  it('renders the dosage text as the verbatim sourced row', () => {
    const response = withFhirBundle({}, FHIR_BUNDLE_POOR_NO_MEDS)
    open(response)
    const dosage = screen.getByTestId('fhir-dosage').textContent ?? ''
    expect(dosage).toContain('verbatim')
    expect(dosage).toContain(response.recommendation)
  })

  it('shows a declination as doNotPerform with no dose anywhere', () => {
    open(withFhirBundle({ recommendation_action: 'no_recommendation' }, FHIR_BUNDLE_NO_RECOMMENDATION))

    const alert = screen.getByTestId('fhir-do-not-perform')
    expect(alert.textContent).toMatch(/does not authorise a dose/i)
    expect(alert.textContent).toContain('doNotPerform = true')
    expect(screen.queryByTestId('fhir-dosage')).toBeNull()
    // The verbatim sourced text travels as an annotation, not as a dose.
    expect(JSON.stringify(FHIR_BUNDLE_NO_RECOMMENDATION)).not.toContain('dosageInstruction')
  })

  it('flags a preliminary observation for a candidate set', () => {
    open(withFhirBundle({ is_ambiguous: true }, FHIR_BUNDLE_CANDIDATE_SET))
    expect(screen.getByTestId('fhir-observation-status').textContent).toBe(
      'preliminary (candidate set flagged)',
    )
    const json = screen.getByTestId('raw-fhir-json').textContent ?? ''
    expect(json).toContain('intermediate (provisional)')
  })
})

describe('FhirToggle — no bundle returned', () => {
  it('refuses to fabricate one and labels the raw response', () => {
    const response = recommendationWith({ fhir_resource: undefined })
    open(response)

    expect(screen.queryByTestId('fhir-resource')).toBeNull()
    const note = screen.getByTestId('fhir-unavailable')
    expect(note.textContent).toMatch(/No FHIR resource was returned/i)
    expect(note.textContent).toMatch(/does not synthesise one/i)
    expect(note.textContent).toMatch(/NOT a FHIR resource/i)

    const raw = screen.getByTestId('raw-response-json')
    expect(JSON.parse(raw.textContent ?? '')).toEqual(response)
    // No FHIR-shaped structure is invented anywhere in the panel.
    expect(note.textContent).not.toContain('resourceType')
  })
})

describe('FhirToggle — an unusable value', () => {
  it('reports it rather than rendering it as a clinical resource', () => {
    open(recommendationWith({ fhir_resource: { resourceType: 'MedicationRequest' } } as never))
    const notice = screen.getByTestId('fhir-unusable')
    expect(notice.textContent).toMatch(/not a usable FHIR bundle/i)
    expect(notice.textContent).toContain('MedicationRequest')
    expect(screen.queryByTestId('fhir-summary')).toBeNull()
  })
})
