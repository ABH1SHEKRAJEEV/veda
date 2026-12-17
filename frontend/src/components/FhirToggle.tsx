/**
 * FHIR Output Toggle (UI_SPEC.md §5).
 *
 * Shows the FHIR R4 output the API actually returned. It never fabricates a
 * resource: when `/recommend` returns no `fhir_resource`, the panel says so and
 * shows the raw clinical response clearly labelled as NOT a FHIR resource
 * (engineering rules 1 and 15).
 *
 * Two things this panel is careful about:
 *
 * 1. It claims no interoperability it does not have. The bundle is a FHIR R4
 *    (4.0.1) `Bundle` produced by `fhir_formatter.py` and structurally checked
 *    by `fhir_validation.py` — that is a demonstrative output, not a connection
 *    to any EHR (PRD.md non-goals). The disclosure says exactly that.
 * 2. It does not restate the clinical result as if FHIR were the source of
 *    truth. It describes what is IN the bundle; the clinical reading lives in
 *    the recommendation card above, and the panel links the two by showing the
 *    bundle's own phenotype values next to the "no dose" warning when the
 *    request is a declination.
 */
import { useState } from 'react'

import { summariseFhirBundle } from '../state/fhirSummary'
import type { RecommendationResponse } from '../types/api'

export interface FhirToggleProps {
  readonly response: RecommendationResponse
}

export function FhirToggle({ response }: FhirToggleProps) {
  const [expanded, setExpanded] = useState(false)
  const raw = response.fhir_resource

  return (
    <div className="fhir">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
        data-testid="fhir-toggle"
      >
        {expanded ? 'Hide structured output (FHIR)' : 'Show structured output (FHIR)'}
      </button>

      {expanded ? (
        raw === undefined ? (
          <div data-testid="fhir-unavailable" role="note" className="panel panel--notice">
            <p>
              <strong>No FHIR resource was returned by the API for this result.</strong> This build
              does not synthesise one — a fabricated resource would misrepresent what the API
              actually produced.
            </p>
            <p className="muted">
              The JSON below is the raw clinical API response for this query. It is NOT a FHIR
              resource.
            </p>
            <pre data-testid="raw-response-json" tabIndex={0}>
              {JSON.stringify(response, null, 2)}
            </pre>
          </div>
        ) : (
          <FhirBundleView raw={raw} />
        )
      ) : null}
    </div>
  )
}

function FhirBundleView({ raw }: { readonly raw: unknown }) {
  const summary = summariseFhirBundle(raw)

  if (!summary.available) {
    return (
      <div data-testid="fhir-unusable" role="note" className="panel panel--notice">
        <p>
          <strong>The API returned a value for `fhir_resource` that is not a usable FHIR bundle.</strong>{' '}
          {summary.reason ?? 'no reason could be determined from the value itself'}.
        </p>
        <p className="muted">
          This is reported as-is rather than rendered as though it were a valid clinical resource.
        </p>
        <pre data-testid="raw-fhir-json" tabIndex={0}>
          {JSON.stringify(raw, null, 2)}
        </pre>
      </div>
    )
  }

  return (
    <div data-testid="fhir-resource" className="fhir__body">
      <p>
        <strong>FHIR R4 ({summary.bundleType} Bundle)</strong> returned by the API
        {summary.bundleId ? (
          <span className="muted"> — bundle id {summary.bundleId}</span>
        ) : null}
        . This is a demonstrative output from VEDA's own formatter, checked structurally by VEDA's
        own validator. <strong>No EHR or hospital system is connected</strong>, and this resource has
        not been through the official HL7 validator.
      </p>

      <dl className="kv" data-testid="fhir-summary">
        <dt>Bundle entries</dt>
        <dd data-testid="fhir-entry-count">{summary.entries}</dd>
        <dt>Resources</dt>
        <dd data-testid="fhir-resource-kinds">
          {summary.resourceKinds
            .map((kind) => `${kind.resourceType} ×${kind.count}`)
            .join(', ')}
        </dd>
        <dt>Diplotype (Observation value)</dt>
        <dd data-testid="fhir-diplotype">{summary.diplotype ?? 'not present in the bundle'}</dd>
        <dt>Genetic phenotype component</dt>
        <dd data-testid="fhir-genetic-phenotype">
          {summary.geneticPhenotype ?? 'not present in the bundle'}
        </dd>
        <dt>Effective phenotype (Observation value)</dt>
        <dd data-testid="fhir-effective-phenotype">
          {summary.effectivePhenotype ?? 'no value asserted'}
        </dd>
        <dt>Observation status</dt>
        <dd data-testid="fhir-observation-status">
          {summary.preliminary ? 'preliminary (candidate set flagged)' : 'final'}
        </dd>
        <dt>Annotations carried</dt>
        <dd data-testid="fhir-note-count">{summary.notes}</dd>
      </dl>

      {summary.effectivePhenotypeAbsentReason ? (
        <p className="panel panel--notice" data-testid="fhir-effective-absent">
          The effective-phenotype Observation asserts no value and carries a data-absent reason:{' '}
          <em>{summary.effectivePhenotypeAbsentReason}</em>
        </p>
      ) : null}

      {summary.doNotPerform ? (
        <p className="panel panel--notice" role="alert" data-testid="fhir-do-not-perform">
          <strong>This bundle does not authorise a dose.</strong> The MedicationRequest carries
          <code> doNotPerform = true</code> and no <code>dosageInstruction</code>. The sourced text
          travels as an annotation, labelled as not a dose.
        </p>
      ) : null}

      {summary.hasDosageInstruction ? (
        <p className="panel panel--notice" data-testid="fhir-dosage">
          The MedicationRequest carries a <code>dosageInstruction</code> whose text is the selected
          guideline row <strong>verbatim</strong>:{' '}
          <em>{summary.dosageText ?? 'no text'}</em>
        </p>
      ) : null}

      <details className="fhir__details">
        <summary>Raw FHIR JSON</summary>
        <pre data-testid="raw-fhir-json" tabIndex={0}>
          {JSON.stringify(raw, null, 2)}
        </pre>
      </details>
    </div>
  )
}
