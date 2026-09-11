# UI_SPEC.md — VEDA

## Interaction Model

Not drag-and-drop. Selection is via dropdown/searchable-select and chip-based add/remove, chosen specifically for demo reliability (no fumbled drag states under time pressure, no free-text typos breaking the diplotype caller).

## Screens / Panels

### 1. Patient Panel
- Genotype input: searchable dropdown per supported gene, constrained to the finite list of star alleles the system supports. No free text.
- Optional: self-reported ancestry selector (used only for the evidence-coverage disclosure, never used to alter the clinical recommendation itself).

### 2. Medication List Panel
- "Add medication" search/dropdown, constrained to the curated enzyme-interaction reference table.
- Selected medications render as removable chips.
- Add/remove triggers immediate recompute (see Live Recompute Behavior below).

### 3. Cascade Visualization Panel
- Node-link graph: enzyme nodes, drug edges.
- Node color reflects effective phenotype shift (e.g., neutral / reduced-function / high-risk).
- Animates on every recompute.

### 4. Recommendation Card
- Dosing guidance text.
- Confidence badge: `High confidence` / `Ambiguous diplotype`.
- Ancestry evidence-coverage disclosure (`ancestry_coverage.status` from the API): `Reference data available` (`covered`) / `Sparse reference data` (`sparse`) / `No matching reference data` (`no_data`), rendered with the sanctioned API_SPEC wording, separate from the confidence badge.
- Expandable "Why?" section showing the `reasoning_path` (which CPIC rule, which graph edges contributed).

### 5. FHIR Output Toggle
- Switches the Recommendation Card to a pretty-printed structured JSON view of the FHIR-shaped resource.

### 6. Scope Disclosure Panel (static, always visible or one click away)
- States explicitly what is simplified for the demo (e.g., no structural-variant calling, synthetic data only).

## Accessibility & Clarity

- No color-only signaling — every confidence/risk state must also carry a text label, not just a color.
- All clinical terms (e.g., "poor metabolizer") get a hover/tap tooltip with a plain-language explanation.

## Live Recompute Behavior

- Every add/remove action triggers a full recompute of the phenoconversion graph and recommendation — no stale state.
- Target: recompute + re-render within demo-acceptable latency; loading state shown for any request taking longer than ~300ms.
