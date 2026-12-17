/**
 * Scope Disclosure Panel (UI_SPEC.md §6) — static, always visible.
 *
 * States explicitly what the demo build simplifies. The wording is kept
 * truthful rather than reassuring (engineering rule 15): no claim here may
 * outrun what the implementation actually does.
 */

const SCOPE_DISCLOSURES: readonly string[] = [
  'Synthetic / sample data only. No real patient data is used at any point (PRIVACY.md).',
  'No structural-variant-aware diplotype calling (e.g. CYP2D6 gene duplication). Copy-number calls carry inherent detection uncertainty and are not presented with the same confidence as SNP-only calls.',
  'Rule-based / knowledge-graph reasoning only. No machine-learning model is used (ML_SPEC.md).',
  'No time-dynamic modeling: no pharmacokinetic decay or induction ramp. Each result is a static snapshot of the current medication list.',
  'FHIR-shaped output is demonstrative. The API does not yet return a `fhir_resource`; no FHIR resource is fabricated client-side.',
  'Warfarin (CYP2C9 × VKORC1) is out of scope until its separate two-gene module is built (DATA_MODEL_ADDENDUM.md §5).',
  'Self-reported ancestry is used only for the evidence-coverage disclosure. It never changes the phenotype, activity score, or recommendation (PRIVACY.md).',
]

export function ScopeDisclosurePanel() {
  return (
    <section className="panel" aria-labelledby="scope-heading">
      <h2 id="scope-heading">Scope of this build</h2>
      <ul>
        {SCOPE_DISCLOSURES.map((disclosure) => (
          <li key={disclosure}>{disclosure}</li>
        ))}
      </ul>
    </section>
  )
}
