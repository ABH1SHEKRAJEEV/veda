# ACCEPTANCE_CRITERIA.md — VEDA

A feature is **not** considered complete unless every applicable item below is satisfied and actually tested (AGENTS.md Rule #14).

Legend for the boxes below: `[x]` = verified by an observed, passing check named in the
Status column — not inferred from reading code. `[ ]` = not yet satisfied, with the reason
given. Deleting or pre-ticking an item is not allowed; an unchecked item is a real gap.

## Diplotype Caller

- [x] Given a supported gene + valid genotype, returns correct diplotype and genetic phenotype matching the pre-validated reference table (verified against at least 3 known test cases).
  - Status: `backend/tests/test_diplotype_caller.py` (CYP2D6/CYP2C19/CYP2C9 diplotypes), plus `test_clinical_core_hardening.py::TestDiplotypeNormalization`.
- [x] Given an ambiguous/unphaseable genotype, returns `is_ambiguous: true` with the full alternative set — never a single silently-guessed answer.
  - Status: `test_diplotype_caller.py` + `test_foundation_regression.py::TestCandidateSetAmbiguityExposed` (CYP2C19 `*2/*17`) + `test_clinical_core_hardening.py::TestDiplotypeAmbiguityStructurallyExposed` (CYP2D6 `*1/*22` → 422 hard-block with the structured object).
- [x] Given an unsupported gene, returns an explicit `unsupported` response, not a fabricated result.
  - Status: `test_diplotype_caller.py`; `test_recommendation_layer.py::TestUnsupportedStates` (an unsupported phenotype/indication combination is refused, never approximated).

## Phenoconversion Engine

- [x] Given a base phenotype + medication list with no interacting drugs, `effective_phenotype` equals `genetic_phenotype` exactly.
  - Status: `test_phenoconversion_hardening.py`, `test_golden_cases.py` (G1), `test_recommendation_layer.py`.
- [x] Given a medication list with a known strong inhibitor, `effective_phenotype` correctly shifts per the reference table, and the specific contributing edge is listed in `reasoning_path`.
  - Status: `test_golden_cases.py` (G2: CYP2D6 `*1/*2` + bupropion → normal ⇒ poor, `contributing_edges` = bupropion/strong), `test_recommendation_layer.py::TestEffectiveVsGeneticRecommendation`.
- [x] Adding/removing a medication triggers a full, correct recompute — verified by at least 2 add/remove sequences with known expected outcomes.
  - Status: `test_phenoconversion_hardening.py` (add/remove sequences), `test_recommendation_layer.py::TestEffectiveVsGeneticRecommendation::test_regimen_a_vs_b`.

## Recommendation Composer

- [x] Every returned recommendation includes a non-empty `reasoning_path` referencing specific reference-table rows.
  - Status: `test_recommendation_layer.py::TestInputPathTrace` and `test_reasoning_trace_contains_the_guideline_citation`, `test_golden_case_matrix.py` (the trace must cite the selected row's own citation), `test_fhir_output.py::TestClinicalTraceability`.
- [x] `genetic_phenotype` and `effective_phenotype` are always present as separate fields, never merged.
  - Status: `test_golden_cases.py` (G2), `test_clinical_core_hardening.py::TestRecommendationBoundaryUsesEffectivePhenotype`, `test_fhir_output.py` (two distinct Observation resources).
- [x] When `self_reported_ancestry` is supplied, `/recommend` includes the additive `ancestry_coverage` object (`self_reported_ancestry`, `status`, `detail`) with `status` correctly `covered` / `sparse` / `no_data` per DATA_MODEL_ADDENDUM.md §6.4 and the sanctioned API_SPEC wording in `detail`.
  - Status: `test_ancestry_coverage.py::{TestA1SparseAncestryEvidence, TestA2CoveredAncestryEvidence, TestAncestryOmitted}` (all three states reachable via HTTP), `test_fhir_output.py::test_ancestry_disclosure_is_carried_and_not_merged_into_interactions`.

## Security

- [x] No secrets present in repository history (verified by manual grep + `.gitignore` check).
  - Status: **partial — stated precisely.** A grep of every tracked source file finds no
    key-shaped literal; the only matches are *defensive* (the FHIR formatter's
    secret-shaped-string blocklist and the frontend's refusal of a
    `VITE_SUPABASE_SERVICE_ROLE_KEY`). `.gitignore` covers `.env`, `.env.*`, `*.env`, and the
    committed `backend/.env.example` / `frontend/.env.example` hold placeholders only. Full
    git-history scanning is not possible in this working copy (shallow clone, 2 commits) and
    is the remaining piece of this item.
- [ ] All reference-table reads and query-log access verified to respect RLS policies under a non-privileged test user.
  - Status: **NOT verified — needs a live PostgreSQL/Supabase instance** (no local Postgres,
    Docker, or Supabase CLI is available in this environment). What *is* now verified offline,
    and is the part that regresses in review, is that the schema and the policies are
    committed migrations rather than prose, that every created table has RLS enabled, that no
    reference table has a write policy, and that `query_log` is scoped to `auth.uid()`:
    `backend/tests/test_foundation_regression.py::TestSchemaAndRlsAreCommittedMigrations`
    (added with `supabase/migrations/20260910000000_baseline_schema.sql`, which also fixes the
    fact that a fresh `supabase db push` previously could not succeed).
- [x] All API endpoints reject malformed/out-of-whitelist input with a generic error, no stack trace leakage.
  - Status: `test_api_contract.py`; `test_foundation_regression.py::TestReferenceWhitelists` (D5) and `::TestGenericValidationErrorContract` (D6, no pydantic field paths leaked).

## UI

- [x] Genotype and medication selection are dropdown/chip-based only — no free text accepted for clinical fields.
  - Status: `frontend/src/tests/App.integration.test.tsx`, `referenceOptions.test.ts`, `a11y.structure.test.tsx`.
- [x] Cascade graph visibly updates within acceptable latency on every add/remove action.
  - Status: `frontend/src/tests/CascadeGraph.test.tsx`, `PhenoconversionPanel.test.tsx`, `RealApiPayload.test.tsx` + `RealCyp2c19Payload.test.tsx` (both drive the real `<App />` from captured live-API payloads).
  - **Correction:** this item was previously marked done on the strength of the tests above, and it was still broken in the live UI. See "Defect found after the first sign-off" below.
- [x] Confidence badges and the `ancestry_coverage` disclosure render with both color and text label.
  - Status: `frontend/src/tests/a11y.structure.test.tsx`, `evidenceTrace.test.ts`.

## General

- [x] All pre-validated demo scenarios produce identical, correct output across at least 3 repeated runs.
  - Status: `test_recommendation_layer.py::TestRecommendationDeterminism`, `test_phenoconversion_hardening.py::TestPhenoconversionDeterminism`, `test_fhir_output.py::test_no_clock_and_no_randomness`, `test_clinical_core_hardening.py::TestDeterminism`.
- [x] Relevant automated tests pass after each significant implementation phase.
  - Status: observed — backend `698 passed`, frontend `391 passed` (29 files), `python verify_seed.py` PASS, `npm run typecheck` clean, `npm run lint` clean, `npm run build` OK.
- [x] Frontend and backend are integrated as one unified interface (one origin, one command).
  - Status: observed live — `python run.py` built the frontend and served both halves from one
    origin: `GET /` → 200 HTML, `GET /assets/index-*.js` → 200, and a real clinical request
    `POST /api/v1/recommend` (codeine + bupropion, `*1/*1`) → 200 with `normal`/2.0 → `poor`/0.0,
    `contributing_edges: [bupropion]`, CPIC guideline row 4. The API contract was unchanged by
    the mount: `GET /api/v1/recommend` → 405, `POST /api/v1/recommendx` → 404, `GET /docs` → 200.
    The port-in-use guard was also observed: a second `run.py` on the same port exits with a
    clear message instead of a bind error.
  - Status: observed in a real browser — headless Chrome 153 loaded `http://localhost:8000/` from
    the unified origin and drove the actual UI (gene → diplotype → target drug → medication,
    21 / 2 / 10 options). The recommendation `Avoid codeine …` rendered, genetic `normal` and
    effective `poor` were both shown with the "Changed" badge, the bupropion edge and guideline
    evidence rendered, and there were **no page exceptions, no console errors, no `undefined`
    text, and none of the fabricated "no interaction row was returned" copy**.
  - Status: `backend/tests/test_unified_surface.py` (10 tests — the mount never matches an `/api`
    path, cannot serve a file under `/api`, leaves 404/405 semantics and the documented endpoint
    list identical, and is inactive when no build exists) and `frontend/src/tests/unifiedOrigin.test.ts`
    (9 tests — same-origin default, absolute-URL/override handling, protocol-relative rejection, and
    a static guard that the Vite dev proxy still points `/api` at the backend). Both guards were
    verified to bite by mutating the code they protect.
- [x] No feature is presented as "working" in the pitch or README without having been actually run and observed to produce correct output.
  - Status: observed live — `uvicorn app.main:app` was started on a real socket and driven with
    `curl` for the demo path (codeine + bupropion G2; clopidogrel IM + neurovascular; the
    corrected `*4/*10` activity score; and the removed non-CPIC indication correctly rejected
    with 404). The FHIR fixture file was re-captured from the live pipeline, not hand-edited.

## How to reproduce every Status above

```bash
cd backend && python -m pytest -q tests      # 698 passed
cd ..        && python verify_seed.py        # PASS: migration mirrors every CSV row/column/value 1:1
npm --prefix frontend run typecheck          # clean
npm --prefix frontend test                   # 391 passed / 29 files
npm --prefix frontend run lint               # clean
npm --prefix frontend run build              # OK
python run.py                                # unified UI + API on http://localhost:8000
```

## Repository and interface pass (final)

Measured in the live app at 1440x900 after this pass (headless Chrome, light and dark):

- **Cascade figure.** The four-column drawing was 964px wide inside a 772px pane, so the
  recommendation consequence column sat off-screen and edge labels were painted under
  the node boxes. The layout is now three columns (744px, 100px gutters) with the
  recommendation consequence below the effective phenotype; it renders at 1:1 with no
  clipping, node type is 14px, edge labels 11px and sit in the gutters.
- **Tables.** `overflow-wrap: anywhere` broke identifiers mid-word (`Chang/ed`,
  `cpic_gui/deline`). Tables now scroll at a width their columns fit in; short
  identifier columns never wrap.
- **Result density.** The right pane was 6,960px tall for the codeine + bupropion case
  (3,066px now): the recommendation answer moved directly under the state badges,
  `Why?` is a closed disclosure (one click), the structured evidence signals and the
  cascade text-equivalent tables are closed disclosures, and the six-status legend is a
  two-column grid. No clinical content was removed; all 391 frontend tests pass.
- **Prototype gate.** Added the labelled `Continue to the workflow` control beside the X
  (Tab order and focus trap updated in `prototypeGate.test.tsx`).
- **Workspace control.** The expand glyph now carries the visible label `Expand workspace`
  and keeps its accessible name.
- **Repository.** Removed stale duplicate trees (`backend_root_old`, `frontend_root_old`,
  `supabase_root_old`, the nested `veda-docs` copy), `veda-docs.zip`, root cache folders,
  the superseded combined spec, and the duplicated root env examples; `.gitignore` now
  guards these so they cannot be committed again. README rewritten for a visitor.

## Interface design pass (antislop, DURING mode)

Direction: `DESIGN.md`, transcribed from the product owner's brief (off-white ground, publication
clarity, inspectable reasoning, readable type). Dials declared: ENERGY 1 / RHYTHM 2 / MOTION 1.
Filter: `antislop` core + `antislop-ui` + `antislop-human` (installed under `.agents/skills/`,
pointed to from `AGENTS.md`).

Every value below was **measured in the live page** by the browser, not read off the stylesheet.

| Claim | Measured |
|---|---|
| Off-white ground, not pure white | body background `#f2efe7` light, `#14161a` dark |
| Publication voice for the document layer | `h1` computed font `"Iowan Old Style"` (serif), 41.6px |
| Exactly one focal point | elements with a box-shadow: **1**, owner `panel panel--result` |
| One deliberate accent, not zero and not everywhere | elements carrying the accent: **1**, the conclusion's heading rule |
| No gradient / glass / pill shapes | gradients **0**, backdrop-filter **0**, `border-radius: 999px` **0** |
| Motion limited to hover and focus | keyframe animations **0**; transitions owned by **4 buttons**, `background-color, border-color`, 120ms |
| Tap targets | control `min-height` **44px** |
| No overflow, mobile to desktop, both themes | 1280 / 820 / 375 px, light and dark: `overflows=false` at every size |
| Keyboard reachable with a visible ring | 12/12 controls in Tab order reported a visible focus ring |
| States exist | empty state present (`state-idle`); loading and error states are pinned by existing tests |
| Contrast, both palettes | all text pairs clear 4.5:1 (5.5:1 to 16:1), verified with `.agents/skills/antislop-human/contrast-check.py`; control borders raised to ≥3:1 (WCAG 1.4.11) |
| Runs with no errors | console errors **0**, page exceptions **0**, and the codeine + bupropion path still returns `normal` -> `poor` |

Evidence: `.preview/*.png` (desktop empty, desktop result, dark, phone light, expanded workspace
desktop and narrow). Screenshots were re-captured after the final UI pass below.

**Changed after that measurement, and not re-measured in the browser:** the prototype caution is now
an acknowledgement gate rather than a masthead banner. It opens on load as a modal dialog
(`PrototypeNoticeDialog`) with an X; the page behind it is `inert` and `aria-hidden` until the X (or
Escape) closes it, and the full wording stays one click away for the rest of the session as the
one-line caution in the masthead. Covered by `frontend/src/tests/prototypeGate.test.tsx`, and by
`renderApp`, the shared harness the App-level tests now start from. Two consequences for the numbers
above: the gate adds two controls (the masthead caution and the X), so the `12/12 controls` count
predates it, and a browser click-through has not been re-run since. Contrast for the new pairings was
re-checked with `.agents/skills/antislop-human/contrast-check.py`: every text pair clears 4.5:1
(5.16:1 at the lowest), and the dialog's control borders are ≥3:1 (WCAG 1.4.11).

**Open item, reported rather than silently fixed:** `R-02` forbids the em dash in agent-written
copy. The repository carries **45 em dashes in rendered component strings** (plus 24 in code
comments and 134 in test assertions/fixtures) written before this pass, including visible
headings such as `Step 6 Recommendation — CYP2D6 + codeine`. Some are the
`—` "no value" placeholder, where a mechanical replacement would corrupt the meaning, so this is
a copy sweep with test updates rather than a find-and-replace, and it was **not** attempted here.
No em dash was introduced by this pass, and the one in the masthead was removed by restructuring
it into a wordmark plus subtitle.

**Open item:** the cascade figure's internal SVG type runs 9px to 12px. Raising it requires
retuning the geometry in `state/cascadeLayout.ts` (node widths are derived from the current text
metrics), so it was left alone rather than half-changed. HTML text now meets the 0.8rem floor.

## Clinical-data accuracy audit (AGENTS.md Rules #1, #3, #14, #15)

Every seeded medicine was re-checked against the primary source the row cites. Findings fixed
in the same change as this document:

| Dataset | Source re-checked | Result |
|---|---|---|
| CYP2D6 + codeine (5 rows) | CPIC 2021 codeine guideline, NBK100662 Table 2 | Recommendation text, phenotype mapping and evidence strength (IM = Moderate, all others Strong) match verbatim. No change needed. |
| CYP2D6 diplotype activity scores | CPIC allele activity values, NBK574601 Table 1 (updated 13 Oct 2021) | **2 defects fixed**: `*4/*10` was `0.5`, and 5 intermediate rows carried no score at all. `*10` was downgraded to 0.25, so `*4/*10` = 0.25 (the old value contradicted this file's own `*1/*10` = 1.25 row); the blanks are now the derivable values 0.5 / 0.5 / 0.75 / 1.0 / 1.0. |
| CYP2C19 + clopidogrel (was 8 rows) | CPIC 2022 update, PMC9287492 Tables 1, 2 and 3 | **3 defects fixed**: (1) the whole neurovascular indication was missing — the one row present claimed "No CPIC recommendation established", but CPIC Table 3 *does* publish that recommendation (Moderate); (2) the non-ACS/non-PCI cardiovascular column was missing 4 of its 5 cells; (3) a `poor` + "other cardiovascular" row was attributed to `source_class=cpic_guideline` while citing a non-CPIC UK CERSI paper. The matrix is now all 15 phenotype × indication cells, verbatim, and the removed non-CPIC branch is asserted to be unreachable. |
| Citation integrity | — | **Fixed**: every CYP2C19 citation pointed at **PMC10365887**, which is not the CPIC 2022 update at all — it is a 2023 Maastricht thrombosis consensus paper containing no such table. All now cite PMC9287492 (`doi:10.1002/cpt.2526`), and SOURCES.md records the correction. |
| CYP2C9/VKORC1 + warfarin (26 rows) | FDA label table, NBK84174 Tables 1 and 2 | All 19 FDA Table A cells and all 7 DPWG Table B rows match exactly, including the "No action required" cells for `*1/*2` and `-1639 GA` and the 40%-of-normal combined example that the file correctly requires to be labelled `computed_from_dpwg`. No change needed. |
| Enzyme interaction strengths (12 rows) | CPIC 2021 codeine guideline (NBK100662) + Flockhart-derived classifications | Corroborated: the CPIC guideline lists duloxetine/paroxetine/fluoxetine/bupropion/quinidine as CYP2D6 inhibitors and explicitly notes amiodarone is a **weak** inhibitor, matching the seeded strengths. Terbinafine's genuinely disputed classification stays `BLOCKED-CONFLICTING` and is never scored. No change needed. |
| CYP2C19 phenotype mapping (10 rows) | CPIC 2022 update, PMC9287492 Table 1 | `*17/*17` UM, `*1/*17` RM, `*1/*1` NM, `*1/*2`/`*1/*3`/`*2/*17`/`*3/*17` IM, `*2/*2`/`*2/*3`/`*3/*3` PM all match. `*2/*17` stays flagged as "provisional" per the 2025 CPT study and is surfaced as a candidate set, never as a settled phenotype. |

## Defect found after the first sign-off

The tests above were green when this document first recorded them, and the live
UI was nonetheless misreporting interactions. Recording it here because a
document that hides a missed defect is worse than one with a shorter checklist.

**Observed in the running UI** (CYP2C19 + clopidogrel + fluvoxamine +
esomeprazole):

```
Interaction details — esomeprazole → CYP2C19
  Interaction direction  unknown
  Strength               unknown
  Clinical effect  The API returned no interaction row for esomeprazole and
                   CYP2C19, so no relationship is asserted here.
  Status           No interaction row returned for this medication
```

Every line of that is false. The engine had found row 12 (esomeprazole, a
`strong` CYP2C19 inhibitor, cited to the FDA clopidogrel label) and cited it in
`reasoning_path`.

**Root cause.** `evidence_sources` is built from `contributing_edges` +
`disclosure_only_edges`. The phenoconversion engine's CYP2C19/CYP2C9 branch —
correctly refusing to apply a phenotype shift (audit finding D) — raised its
warning and `continue`d **before** recording the row as a disclosure-only edge.
So a found-and-disclosed row never reached the structured field. Because the
cascade graph is contractually forbidden from attributing a relationship by
substring-matching warning prose, `evidence_sources` was its only sight of the
interaction, and it reported absence instead.

This is the dangerous direction for such an error to run: omeprazole and
esomeprazole carry an FDA **boxed warning** against concomitant use with
clopidogrel, so "no interaction row" understated a labelled risk. The same
branch also produced a self-contradictory trace — two lines citing
`enzyme_interaction_reference row id: 12 / 10` followed by a line asserting that
*no* active medication had a sourced row for CYP2C19.

**Second, independent defect in the same panel.** In the not-yet-queried state
(idle form; or a validation/network error) the graph reused the same
`no_row_returned` status, so it announced an API finding for a request that had
never succeeded. That is a fabricated negative result (AGENTS.md Rule #15).

**Why the suite missed both.** Every `evidence_sources` assertion used CYP2D6
only, and every graph test ran in the `resolved` state with hand-written
evidence sources — the exact shapes that happened to work.

**Fixes.** The engine now records the row as disclosure-only (clinical output
unchanged: `effective_state` stays `resolved`, `contribution_edges` stays empty,
the effective phenotype is untouched). A new `not_queried` interaction status
separates "the API returned no row" from "nothing was ever asked", in the model
and in `InteractionDetails`.

**Guards added, each verified to fail against the broken code by reverting the
fix:**

- `test_recommendation_layer.py::TestDisclosedOnlyInteractionRowsAreStructured`
  — structured rows present with row id + citation; `contributing_edges` still
  empty; the trace no longer contradicts itself; the no-op line still appears
  when it is genuinely true.
- `frontend/src/tests/RealCyp2c19Payload.test.tsx` — drives the real `<App />`
  from a captured live payload and asserts the UI shows
  `strong inhibitor`, `row 12`, its citation, and never the false sentence.
- `cascadeGraph.test.ts` — the pending/unsupported states claim nothing about
  the API.

Two new guards make this class of defect fail the build instead of shipping:
`frontend/src/tests/referenceOptions.test.ts` asserts the UI dropdowns equal the seed CSVs
exactly (parsing the CSVs themselves), and
`backend/tests/test_golden_case_matrix.py::test_unsourced_combinations_are_unsupported_never_approximated`
asserts the removed non-CPIC indication resolves to nothing.
