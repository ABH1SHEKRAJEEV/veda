# DATA_MODEL_ADDENDUM.md — Resolves Blockers #4, #5, #6 from Biology Audit

This addendum amends `DATABASE_SCHEMA.md` and `API_SPEC.md`. Where it conflicts with those files, this document wins until they're formally updated.

## 1. Ambiguity Schema (Blocker #4)

Replace prose-based `ambiguous_alternatives` with a structured object:

```json
{
  "is_ambiguous": true,
  "ambiguity_type": "indeterminate" | "candidate_set",
  "candidate_diplotypes": ["*1/*2", "*1/*4"],
  "candidate_phenotypes": ["normal", "intermediate"],
  "recommendation_action": "no_recommendation" | "present_candidates_for_clinical_review"
}
```

- `ambiguity_type: "indeterminate"` (e.g., CYP2D6 `*1/*22`) → `recommendation_action` MUST be `no_recommendation`. The recommendation composer hard-blocks any dosing output regardless of what any other component does with the phenotype field.
- `ambiguity_type: "candidate_set"` (e.g., unphased genotype with multiple possible diplotypes) → present all candidates, never collapse to one.

## 2. Activity Score Representation (Blocker #5)

CYP2D6 uses numeric activity scores end-to-end, not phenotype-string manipulation:

```
allele activity value (per CPIC table) → sum both alleles → diplotype activity score → genetic_phenotype (via band lookup)
```

Phenoconversion applies to the **score**, not the phenotype string:

```
genetic activity score → apply interaction rule (from enzyme_interactions.csv phenotype_shift_rule column) → interaction-adjusted activity score → effective_phenotype (via same band lookup)
```

Activity score bands (CYP2D6, CPIC 2021):
- `0` = poor
- `0 < AS < 1.25` = intermediate
- `1.25 ≤ AS ≤ 2.25` = normal
- `> 2.25` = ultrarapid

**This arithmetic approach applies to CYP2D6 only.** CYP2C19 and CYP2C9 do not have a CPIC-published activity-score-based phenoconversion rule — see `enzyme_interactions.csv`, where every CYP2C19 row explicitly says `NO PHENOTYPE SHIFT`.

## 3. Indication Field (Blocker #6)

`cpic_guidelines.csv` and the `/recommend` API request/response now carry an `indication` field. This is **required**, not optional, for any gene-drug pair with indication-specific CPIC branches (currently: CYP2C19 + clopidogrel).

Updated `/recommend` request shape:

```json
{
  "gene": "CYP2C19",
  "genotype_input": "*1/*2",
  "target_drug": "clopidogrel",
  "indication": "ACS/PCI",
  "active_medications": [],
  "self_reported_ancestry": "..."
}
```

If `indication` is required for the gene-drug pair and not supplied, the API returns `422` with `"error": "indication_required"` — it does not default to the ACS/PCI recommendation silently.

### 3.1 The authorised indication vocabulary is CPIC's own

`indication` is a lookup dimension, so its value set must be exactly the set of
indications the cited guideline publishes. For CYP2C19 + clopidogrel that is
CPIC 2022 Table 2 (PMC9287492) **"ACS and/or PCI"** and **"non-ACS, non-PCI
cardiovascular"**, plus CPIC 2022 Table 3 **neurovascular** indications
(acute ischaemic stroke / TIA, secondary stroke prevention, and events after
neurointerventional procedures):

| `indication` value | Source column |
|---|---|
| `ACS/PCI` | Table 2, "ACS and/or PCI" (includes elective PCI) |
| `non-ACS/non-PCI` | Table 2, "non-ACS, non-PCI cardiovascular" |
| `neurovascular/stroke/TIA` | Table 3 |

Any value outside this set resolves to **404 `unsupported_combination`** — it
is never mapped onto a neighbouring branch.

> **Correction (clinical-data audit).** An earlier revision shipped a fourth
> value, `other cardiovascular`, whose row was attributed to
> `source_class=cpic_guideline` while actually citing a non-CPIC (UK CERSI-PGx)
> guideline. It has been removed: the CPIC columns above already cover that
> clinical space, so the extra value could only produce a recommendation that
> no CPIC citation supported. It is now asserted to be unreachable by
> `backend/tests/test_golden_case_matrix.py::test_unsourced_combinations_are_unsupported_never_approximated`,
> and the UI dropdown is held equal to the CSV by
> `frontend/src/tests/referenceOptions.test.ts`.

## 4. Provenance Fields (from Section 5 of the audit)

Every row across all reference CSVs now carries `source_class`, one of:
`cpic_guideline`, `dpwg_guideline`, `fda_label`, `fda_index`, `computed_from_dpwg`, `flockhart_secondary`.

`reasoning_path` entries in API responses must include `source_class` alongside the row reference, so a clinician-facing "Why?" trace can distinguish "this is CPIC's own recommendation" from "this is VEDA's arithmetic combining two DPWG factors" — these are not the same epistemic weight and must never be presented identically.

## 5. Warfarin Module Scope (Blocker: Section 6 of audit)

Warfarin does NOT go through the generic diplotype → phenotype → recommendation pipeline used for CYP2D6/CYP2C19. It requires its own module because:

- It's a two-gene (CYP2C9 × VKORC1) diplotype-level lookup, not a single-gene phenotype lookup.
- DPWG distinguishes diplotypes that share a broad phenotype category (see `warfarin_dosing_table.csv` Table B — `*1/*2` gets "no action" while other IM diplotypes get 65%).
- Combining Table A (FDA mg/day range) with Table B (DPWG %) is two independently-sourced tables, never merged into one number without explicit `computed_from_dpwg` labeling.

Do not implement warfarin until this module is scoped and built separately from the CYP2D6/CYP2C19 engine.

## 6. Ancestry Evidence-Coverage Disclosure (Layer 4 specification)

This section resolves the Layer 4 blockers identified in the ancestry-confidence inspection. It is **specification only** — no lookup code, no phenotype/dosing logic changes, and no invented data are authorized by this section. `self_reported_ancestry` is used exclusively for evidence-coverage disclosure (PRIVACY.md); it never alters phenotype, activity score, or recommendation text.

### 6.1 Canonical seed source and provenance chain

`supabase/seed-data/ancestry_frequencies.csv` is the canonical source for `ancestry_allele_frequency`, mirroring the convention of the other three reference tables. The file was reconstructed 1:1 from migration `20260910000001_seed_reference_data.sql` §4 (17 rows): `allele` maps to the schema's `diplotype` column (verify_seed.py mapping), `frequency_percent` remains a verbatim string range, and `sample_size`/numeric `frequency` remain NULL because no cited source provides them. The committed migration is the 1:1 mirror of the CSV and must not drift; `verify_seed.py` checks the correspondence.

### 6.2 Response contract (additive, disclosure-only)

Smallest additive contract to the existing `/recommend` 200 response — no existing field is renamed, retyped, or removed:

```json
{
  "ancestry_coverage": {
    "self_reported_ancestry": "<echoed input, null when not supplied>",
    "status": "covered" | "sparse" | "no_data",
    "detail": ["<engine wordings from §6.5>"]
  },
  "reasoning_path": ["...existing entries...",
    "ancestry flag: ancestry_allele_frequency row id: N — <status> (source_class=ancestry_frequency_literature)"]
}
```

Rules:
- This is a **separate disclosure category** — not an `interaction_warnings` entry. The `ancestry_warning` string formerly shown in API_SPEC's `/recommend` example now lives as the sanctioned `sparse` wording inside `ancestry_coverage.detail` (see API_SPEC.md, "Ancestry evidence-coverage statuses").
- The top-level `confidence` field shown in API_SPEC's `/recommend` example is **not adopted**: the implemented contract has no top-level confidence on `/recommend` (confidence exists on `/diplotype` only), and retrofitting one would change the existing response shape. Coverage status lives inside `ancestry_coverage.status`. API_SPEC's `/recommend` example now reflects this adopted contract.
- The sanctioned user-facing wordings for the three coverage states live in API_SPEC.md ("Ancestry evidence-coverage statuses") and are reproduced in §6.5; `detail` carries those sanctioned strings.
- `ancestry_coverage` is **omitted entirely** when `self_reported_ancestry` is not supplied (no warning, no `null`-valued noise).
- The disclosure never hard-blocks, never changes `recommendation`, `evidence_level`, `genetic_phenotype`, `effective_phenotype`, or any activity score.
- Input validation (engineering rule 8): `self_reported_ancestry` must be in the §6.3 input whitelist; anything else is rejected server-side with `invalid_input` — never silently coerced to a nearest label.

### 6.3 Ancestry label vocabulary and mapping

Distinct labels currently present in the restored seed data (verbatim, preserved — do not silently normalize the seed): `European`, `Ashkenazi Jewish`, `East Asian`, `Sub-Saharan African`, `South Asian`, `East/Southeast Asian`, `Native Oceanian`, `Near Eastern`, `Central/South Asian`, `African`.

Canonical application-level **input** vocabulary (a convenience/UI normalization only — it does not assert that the underlying populations are biologically identical):

| Input label (canonical) | Seed label(s) matched | Mapping status |
|---|---|---|
| `European` | `European` | resolved — exact label match |
| `Ashkenazi Jewish` | `Ashkenazi Jewish` | resolved — exact label match |
| `East Asian` | `East Asian` | resolved — exact label match |
| `Sub-Saharan African` | `Sub-Saharan African` | resolved — exact label match |
| `African` | `African` | resolved — exact label match |
| `South Asian` | `South Asian`, `Central/South Asian` | **UNRESOLVED as biological equivalence** — no repository source states that "South Asian" and "Central/South Asian" denote the same population (NBK84174 Table 4 and Nieh & Roman 2025 both use subgroup breakdowns that keep them distinct). Application rule until sourced: an input of `South Asian` matches the `South Asian` seed label exactly; where a gene only carries `Central/South Asian` rows, the result is `no_data` for that input label, NOT a mapped match.|
| `Southeast Asian` | `East/Southeast Asian` | partially resolved — the seed label is a source-defined aggregate covering both; matching `East/Southeast Asian` rows for input `Southeast Asian` is a label-containment reading of the same source label, not a biological claim. The row's own citation mandates heterogeneous-range caution.|
| `East/Southeast Asian` | `East/Southeast Asian` | resolved — exact label match |
| `Native Oceanian` | `Native Oceanian` | resolved — exact label match |
| `Near Eastern` | `Near Eastern` | resolved — exact label match |

Mapping rule: **exact seed-label match first; otherwise the match table above; otherwise `no_data`.** No mapping may claim biological interchangeability that its cited source does not state. `Sub-Saharan African` and `African` remain distinct labels because their citations describe different populations (sub-Saharan African vs African-descent overall).

### 6.4 Diplotype → allele decomposition (specification, not implementation)

The ancestry table is allele-level (`allele` column holds single alleles). Coverage for a diplotype input is evaluated per constituent allele, using only the alleles literally present in the matched `star_alleles.csv` diplotype string. Syntax actually present in `star_alleles.csv`:

| Syntax | Example | Decomposition rule |
|---|---|---|
| Ordinary alleles | `*1/*4` | split on `/` → [`*1`, `*4`]; allele order is irrelevant (lookup is order-independent) |
| Duplicated allele with explicit count | `*2x2/*10` | strip the `xN` multiplier → [`*2`, `*10`]; the duplication count itself has no frequency semantics and is not looked up |
| Copy-number unknown multiplier | `*1/*1xN` | strip `xN` → [`*1`, `*1`]; de-duplicate → [`*1`] for coverage purposes |
| Deletion allele | `*1/*5`, `*5/*5`, `*5/*6` | `*5` is a whole-gene deletion; it is treated as a named allele like any other — no frequency row exists for it in the seed data, so it yields `no_data` for that allele (no invented frequency) |

Coverage aggregation (minimum safe rule): if **any** constituent allele has no matching ancestry row for the resolved ancestry group → the diplotype's status is `no_data`. Otherwise, if any matched row has `is_data_sparse=true` → `sparse`. Otherwise → `covered`. Rationale: partial allele coverage must not be presented as full coverage, and aggregating to the weakest evidence is the only rule that cannot overstate support. This deliberately makes most currently-supported diplotypes report `no_data` — that is the honest reflection of the 4-allele seed coverage, not a defect.

### 6.5 Coverage states and wording

| State | Definition | User-facing wording |
|---|---|---|
| `covered` | A seed row exists for every constituent allele × resolved ancestry group and every row has `is_data_sparse=false` | Sanctioned (API_SPEC.md): "Reference allele frequency data for this ancestry group are available for all alleles in this diplotype." Data-availability disclosure only — not a clinical conclusion and never a dosing input. |
| `sparse` | Every constituent allele has a row, and at least one row has `is_data_sparse=true` | Sanctioned: API_SPEC.md — "Reference allele frequency data for this diplotype is sparse for the selected ancestry group. Interpret with caution." |
| `no_data` | No seed row exists for at least one constituent allele × resolved ancestry group | Sanctioned (API_SPEC.md): "No matching ancestry-frequency reference data are available for this allele/ancestry combination, so ancestry-based evidence coverage cannot be assessed for this result." Data-availability disclosure only — it says nothing about the validity of the genotype or the patient. |

The citations on the seed rows themselves (e.g. "do not treat as single point estimate" on the CYP2C19 East/Southeast Asian row) are provenance text and may be surfaced in `reasoning_path`, but they are not user-facing warning strings.

### 6.6 Provenance / source_class

The addendum §4 vocabulary (`cpic_guideline`, `dpwg_guideline`, `fda_label`, `fda_index`, `computed_from_dpwg`, `flockhart_secondary`) does not contain an appropriate class for population-frequency literature, and forcing it into CPIC/FDA/DPWG classes would misstate its provenance. Resolution: **extend the vocabulary with `ancestry_frequency_literature`**, explicitly defined as: published population-frequency studies and guidelines cited on the restored seed rows (Gaedigk et al. 2021; Nieh & Roman 2025; NBK84174 Table 4; UK CERSI-PGX bcp.70370; PMC8817534; ResearchGate 11396839; the African-descent warfarin pharmacogenomics review). This is an epistemic-weight label — frequency literature is not dosing guidance and must never be presented with the same weight as a CPIC recommendation. A `source_class` column addition to `ancestry_allele_frequency` (schema migration) is required at implementation time; until then, `source_class=ancestry_frequency_literature` is carried in the reasoning-path entry per the §6.2 shape.
