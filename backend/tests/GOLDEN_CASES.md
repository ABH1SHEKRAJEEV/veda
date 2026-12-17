# GOLDEN_CASES.md — Reference Test Cases for VEDA

These are the authoritative test cases for the Diplotype Caller and Phenoconversion Engine. Every case below traces to the corrected seed data in `/Supabase/seed-data/`. Implement each as an automated pytest test. Do not invent additional cases with different expected outputs — if a new scenario is needed, it must be added here first with a cited source, not created ad hoc inside a test file.

Only G1-G4 and G10 are in scope for the current implementation phase (CYP2D6-only). G6, G7, G11 involve CYP2C19 or warfarin and are NOT yet in scope. G5 and G12 test that blocking behavior works correctly and ARE in scope, since blocking is part of this phase's required behavior.

---

## G1 — CYP2D6 Poor Metabolizer, No Medications

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*4/*4", "target_drug": "codeine", "active_medications": []}
```

**Expected output:**
- `genetic_phenotype`: `poor`
- `effective_phenotype`: `poor` (identical to genetic — no medications to trigger phenoconversion)
- `activity_score`: `0`
- `recommendation`: "Avoid codeine use because of possibility of diminished analgesia. If opioid use is warranted, consider a non-tramadol option."
- `evidence_level`: `Strong`
- `is_ambiguous`: `false`

**Source:** `star_alleles.csv` row (CYP2D6, *4/*4), `cpic_guidelines.csv` row (CYP2D6, codeine, poor)

---

## G2 — CYP2D6 Normal Metabolizer, Strong Inhibitor Present (Phenoconversion to Poor)

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*1/*2", "target_drug": "codeine", "active_medications": ["bupropion"]}
```

**Expected output:**
- `genetic_phenotype`: `normal`
- `genetic_activity_score`: `2.0`
- `effective_activity_score`: `0` (bupropion is a strong CYP2D6 inhibitor → activity_score = 0, per `enzyme_interactions.csv`)
- `effective_phenotype`: `poor`
- `phenoconversion_applied`: `true`
- `contributing_edges`: `[{"drug": "bupropion", "interaction_type": "inhibitor", "strength": "strong"}]`
- `recommendation`: should reflect the POOR metabolizer recommendation (avoid codeine), not the normal one — recommendation is composed from `effective_phenotype`, never `genetic_phenotype`
- `is_ambiguous`: `false`

**Source:** `star_alleles.csv` row (CYP2D6, *1/*2), `enzyme_interactions.csv` row (bupropion, CYP2D6, strong)

**This is the single most important test case in the whole system** — it's the concrete demonstration of why phenoconversion matters. If this test fails or produces the NORMAL recommendation instead of POOR, the core premise of the project is broken.

---

## G3 — CYP2D6 Normal (Reduced) Metabolizer, Moderate Inhibitor Present

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*1/*10", "target_drug": "codeine", "active_medications": ["duloxetine"]}
```

**Expected output:**
- `genetic_phenotype`: `normal`
- `genetic_activity_score`: `1.25`
- `effective_activity_score`: `0.625` (1.25 × 0.5, moderate inhibitor rule)
- `effective_phenotype`: `intermediate` (0.625 falls in the `0 < AS < 1.25` band)
- `phenoconversion_applied`: `true`
- `contributing_edges`: `[{"drug": "duloxetine", "interaction_type": "inhibitor", "strength": "moderate"}]`
- `recommendation`: reflects INTERMEDIATE metabolizer recommendation, `evidence_level: Moderate`
- `is_ambiguous`: `false`

**Source:** `star_alleles.csv` row (CYP2D6, *1/*10), `enzyme_interactions.csv` row (duloxetine, CYP2D6, moderate)

---

## G4 — CYP2D6 Normal Metabolizer, Weak Inhibitor Present (No Phenotype Change)

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*1/*1", "target_drug": "codeine", "active_medications": ["amiodarone"]}
```

**Expected output:**
- `genetic_phenotype`: `normal`
- `genetic_activity_score`: `2.0`
- `effective_activity_score`: `2.0` (weak inhibitors do NOT adjust activity score, per `enzyme_interactions.csv` and audit finding E)
- `effective_phenotype`: `normal`
- `phenoconversion_applied`: `false`
- `contributing_edges`: `[]` (weak interactions are disclosed but do not count as "applied" phenoconversion)
- `recommendation`: reflects NORMAL metabolizer recommendation

**Source:** `star_alleles.csv` row (CYP2D6, *1/*1), `enzyme_interactions.csv` row (amiodarone, CYP2D6, weak)

**This test guards against the exact bug the audit flagged** — a naive "any inhibitor shifts phenotype" implementation would incorrectly change this result. If this test fails by showing any phenotype shift, that's the bug.

---

## G5 — CYP2D6 Indeterminate Diplotype (Must Be Hard-Blocked)

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*1/*22", "target_drug": "codeine", "active_medications": []}
```

**Expected output:**
- `is_ambiguous`: `true`
- `ambiguity_type`: `"indeterminate"`
- `candidate_diplotypes`: `["*1/*22"]`
- `candidate_phenotypes`: `["indeterminate"]`
- `recommendation_action`: `"no_recommendation"`
- `recommendation`: `null` or absent entirely — **there must be no dosing text returned under any circumstances**
- `genetic_phenotype`: `null` or `"indeterminate"` — never a guessed standard phenotype like "intermediate"

**Source:** `star_alleles.csv` row (CYP2D6, *1/*22)

**This is a hard-block correctness test, not a soft warning test.** The test must assert that no recommendation text is present in the response at all, not merely that a warning is attached alongside a guessed recommendation. Fail this test if any recommendation string appears.

---

## G10 — Phenoconversion Reverses When Medication Is Removed

**Input (step 1):**
```json
{"gene": "CYP2D6", "genotype_input": "*1/*1", "target_drug": "codeine", "active_medications": ["bupropion"]}
```
Expected: `effective_phenotype: poor`, `genetic_phenotype: normal`

**Input (step 2, same session, bupropion removed):**
```json
{"gene": "CYP2D6", "genotype_input": "*1/*1", "target_drug": "codeine", "active_medications": []}
```
Expected: `effective_phenotype: normal`, `genetic_phenotype: normal` (unchanged from step 1)

**Assertion:** `genetic_phenotype` must be identical across both calls. Only `effective_phenotype` changes. This is the direct test of the architecture's core separation rule (`DATA_MODEL_ADDENDUM.md` / `docs/ENGINEERING_RULES.md` Rule #4).

---

## G12 — Terbinafine Must Be Blocked, Not Silently Classified

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*1/*10", "target_drug": "codeine", "active_medications": ["terbinafine"]}
```

**Expected output:**
- The API must NOT silently treat terbinafine as either strong or moderate.
- Expected response includes an explicit conflict-disclosure, e.g.:
  ```json
  {"error": "conflicting_source_data", "message": "Terbinafine's CYP2D6 inhibition strength is disputed across sources and has not been adjudicated. This interaction cannot be scored until resolved."}
  ```
- No `effective_phenotype` or `recommendation` should be computed for this medication list until the conflict is resolved.

**Source:** `enzyme_interactions.csv` row (terbinafine, CYP2D6, `BLOCKED-CONFLICTING`)

---

## Out of Scope for Current Phase (do not implement yet)

- **G6, G7** (CYP2C19 + clopidogrel cases) — blocked on the `indication` field being wired through the API first, per `DATA_MODEL_ADDENDUM.md` section 3.
- **G8, G9** (warfarin cases) — blocked on the separate warfarin module, per `DATA_MODEL_ADDENDUM.md` section 5.
- **G11** (CYP2D6 genotype + warfarin, expecting `unsupported_combination`) — can technically be implemented now since it only tests that an out-of-scope gene-drug pair returns `unsupported` rather than a fabricated answer, but is not required for this phase to be considered complete.

---

## Layer 4 Specification Cases — Ancestry Evidence-Coverage Disclosure (A1–A4)

These cases define the ancestry evidence-coverage disclosure behavior per `DATA_MODEL_ADDENDUM.md` §6. They are **specification-level**: implementation tests must assert exactly these outputs once Layer 4 is implemented. The disclosure is additive and disclosure-only — it must never alter `genetic_phenotype`, `effective_phenotype`, activity scores, `phenoconversion_applied`, `recommendation`, or `evidence_level`, and it must never hard-block. `ancestry_coverage` is omitted entirely when `self_reported_ancestry` is not supplied. All cases use only rows from `supabase/seed-data/ancestry_frequencies.csv` (mirrored in migration `20260910000001` §4) — no invented frequencies, no invented populations.

Coverage-state definitions and the diplotype→allele decomposition rules are in addendum §6.4–6.5. User-facing `detail` wording for all three states (`covered`, `sparse`, `no_data`) is sanctioned in API_SPEC.md ("Ancestry evidence-coverage statuses"); implementation tests must assert the exact sanctioned wording.

---

## A1 — Sparse Ancestry Evidence (CYP2D6 *4/*4, East Asian)

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*4/*4", "target_drug": "codeine", "active_medications": [], "self_reported_ancestry": "East Asian"}
```

**Expected output:**
- All G1 clinical outputs unchanged: `genetic_phenotype: poor`, `effective_phenotype: poor`, `recommendation` = G1 poor-band codeine text, `evidence_level: Strong`
- `ancestry_coverage.status`: `sparse` (constituent allele `*4` has a CYP2D6 East Asian row with `is_data_sparse=true`)
- `ancestry_coverage.self_reported_ancestry`: `"East Asian"`
- `ancestry_coverage.detail`: contains the API_SPEC sparse wording: "Reference allele frequency data for this diplotype is sparse for the selected ancestry group. Interpret with caution."
- `reasoning_path` gains exactly one entry citing `ancestry_allele_frequency row id` with `source_class=ancestry_frequency_literature`

**Source:** `ancestry_frequencies.csv` row (CYP2D6, *4, East Asian, is_data_sparse=true) — Gaedigk et al. 2021 / PMC8817534 / ResearchGate 11396839; wording from `API_SPEC.md` `/recommend` example.

---

## A2 — Covered Ancestry Evidence (CYP2D6 *4/*4, European)

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*4/*4", "target_drug": "codeine", "active_medications": [], "self_reported_ancestry": "European"}
```

**Expected output:**
- All G1 clinical outputs unchanged (poor/poor, G1 recommendation, Strong)
- `ancestry_coverage.status`: `covered` (constituent allele `*4` has a CYP2D6 European row with `is_data_sparse=false`)
- `ancestry_coverage.self_reported_ancestry`: `"European"`
- `ancestry_coverage.detail`: `["Reference allele frequency data for this ancestry group are available for all alleles in this diplotype."]` (sanctioned `covered` wording, API_SPEC.md)
- `reasoning_path` gains exactly one `ancestry_allele_frequency row id` entry

**Source:** `ancestry_frequencies.csv` row (CYP2D6, *4, European, is_data_sparse=false) — Gaedigk et al. 2021 (S1098360021015410); corroborated by PMC8817534.

---

## A3 — No Ancestry Data for a Constituent Allele (CYP2D6 *1/*2, European)

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*1/*2", "target_drug": "codeine", "active_medications": [], "self_reported_ancestry": "European"}
```

**Expected output:**
- All clinical outputs unchanged: `genetic_phenotype: normal`, `effective_phenotype: normal`, normal-band codeine recommendation
- `ancestry_coverage.status`: `no_data` — the seed data has CYP2D6 rows only for allele `*4`; constituent allele `*1` has no European row, and per addendum §6.4 aggregation any uncovered allele yields `no_data` (no frequency is invented, no label is remapped to manufacture a match)
- `ancestry_coverage.detail`: `["No matching ancestry-frequency reference data are available for this allele/ancestry combination, so ancestry-based evidence coverage cannot be assessed for this result."]` (sanctioned `no_data` wording, API_SPEC.md)

**Source:** `ancestry_frequencies.csv` — CYP2D6 rows exist for allele `*4` only (Gaedigk et al. 2021; Nieh & Roman 2025; NBK84174 Table 4). The absence of a `*1` row is itself the sourced fact.

---

## A4 — Ancestry Disclosure Coexists With an Interaction Warning (CYP2D6 *4/*4, amiodarone, European)

**Input:**
```json
{"gene": "CYP2D6", "genotype_input": "*4/*4", "target_drug": "codeine", "active_medications": ["amiodarone"], "self_reported_ancestry": "European"}
```

**Expected output:**
- All G4-style clinical outputs unchanged: `genetic_phenotype: poor`, `effective_activity_score: 0`, `effective_phenotype: poor` (weak inhibitor → no adjustment), `phenoconversion_applied: false`, `contributing_edges: []`, poor-band codeine recommendation, `evidence_level: Strong`
- `interaction_warnings` still contains exactly the engine's weak-inhibitor disclosure (amiodarone) — the ancestry disclosure is a separate category and must not be merged into it
- `ancestry_coverage.status`: `covered` (allele `*4`, European, non-sparse row)
- `ancestry_coverage.detail`: `["Reference allele frequency data for this ancestry group are available for all alleles in this diplotype."]` (sanctioned `covered` wording, API_SPEC.md)
- Both disclosures present simultaneously, each citing its own seed row in `reasoning_path` (`enzyme_interaction_reference row id` AND `ancestry_allele_frequency row id`)

**Source:** `enzyme_interactions.csv` row (amiodarone, CYP2D6, weak — audit finding E); `ancestry_frequencies.csv` row (CYP2D6, *4, European, is_data_sparse=false); `DATA_MODEL_ADDENDUM.md` §6.2 (separate disclosure categories).
