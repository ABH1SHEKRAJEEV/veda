# API_SPEC.md — VEDA

Base URL: `/api/v1`

## `POST /diplotype`
Resolve genotype to star-allele diplotype and base (genetic) phenotype.

**Request:**
```json
{
  "gene": "CYP2D6",
  "genotype_input": "*1/*4"
}
```

**Response (200):**
```json
{
  "gene": "CYP2D6",
  "diplotype": "*1/*4",
  "genetic_phenotype": "intermediate",
  "confidence": "high",
  "is_ambiguous": false,
  "ambiguous_alternatives": [],
  "reasoning_path": ["star_allele_reference row id: ..."]
}
```

**Response (422) — ambiguous input:**
```json
{
  "gene": "CYP2D6",
  "is_ambiguous": true,
  "ambiguous_alternatives": ["*1/*2", "*1/*4"],
  "message": "Diplotype phase could not be resolved with available input. Clinical confirmation required."
}
```

## `POST /phenoconvert`
Compute effective phenotype given base phenotype + active medication list.

**Request:**
```json
{
  "gene": "CYP2D6",
  "genetic_phenotype": "intermediate",
  "active_medications": ["bupropion", "codeine"]
}
```

**Response (200):**
```json
{
  "gene": "CYP2D6",
  "genetic_phenotype": "intermediate",
  "effective_phenotype": "poor",
  "phenoconversion_applied": true,
  "contributing_edges": [
    {"drug": "bupropion", "interaction_type": "inhibitor", "strength": "strong"}
  ],
  "reasoning_path": ["enzyme_interaction_reference row id: ..."]
}
```

## `POST /recommend`
Full pipeline: genotype + medications → dosing recommendation.

**Request:**
```json
{
  "gene": "CYP2D6",
  "genotype_input": "*1/*4",
  "target_drug": "codeine",
  "active_medications": ["bupropion", "codeine"],
  "self_reported_ancestry": "South Asian"
}
```

**Response (200):**
```json
{
  "genetic_phenotype": "intermediate",
  "effective_phenotype": "poor",
  "recommendation": "Avoid codeine; consider alternative analgesic per CPIC guideline.",
  "interaction_warnings": ["..."],
  "ancestry_coverage": {
    "self_reported_ancestry": "South Asian",
    "status": "sparse",
    "detail": ["Reference allele frequency data for this diplotype is sparse for the selected ancestry group. Interpret with caution."]
  },
  "reasoning_path": [
    "diplotype call: star_allele_reference row id ...",
    "phenoconversion: enzyme_interaction_reference row id ...",
    "guideline: cpic_guideline row id ...",
    "ancestry flag: ancestry_allele_frequency row id: N — sparse (source_class=ancestry_frequency_literature)"
  ],
  "fhir_resource": { "resourceType": "MedicationRequest", "...": "..." }
}
```

Contract rules (per `DATA_MODEL_ADDENDUM.md` §6.2):

- The response shape is **additive**: there is no top-level `confidence` field on `/recommend` (`confidence` exists on `/diplotype` only). Ancestry coverage status lives inside `ancestry_coverage.status`.
- `ancestry_coverage` is **omitted entirely** when `self_reported_ancestry` is not supplied.
- `self_reported_ancestry` is used exclusively for the evidence-coverage disclosure (PRIVACY.md): it never alters `genetic_phenotype`, `effective_phenotype`, activity scores, `recommendation`, `evidence_level`, or any other field, and the disclosure never hard-blocks. `ancestry_coverage` is a **separate disclosure category** from `interaction_warnings` — the two must not be merged.
- `self_reported_ancestry` must be in the §6.3 input whitelist (`DATA_MODEL_ADDENDUM.md`); anything else is rejected server-side with `invalid_input`.

### Ancestry evidence-coverage statuses

These are **data-availability disclosures only** — not clinical conclusions about the patient or the genotype. They describe whether matching published population-frequency reference data exist for the constituent allele(s) and the resolved ancestry label; they never change dosing or recommendations, and no ancestry group is asserted to be biologically equivalent to another.

| Status | Definition (DATA_MODEL_ADDENDUM.md §6.4–§6.5) | Sanctioned user-facing wording (`ancestry_coverage.detail`) |
|---|---|---|
| `covered` | A seed row exists for every constituent allele × resolved ancestry group and every row has `is_data_sparse=false` | `Reference allele frequency data for this ancestry group are available for all alleles in this diplotype.` |
| `sparse` | Every constituent allele has a row, and at least one row has `is_data_sparse=true` | `Reference allele frequency data for this diplotype is sparse for the selected ancestry group. Interpret with caution.` |
| `no_data` | No seed row exists for at least one constituent allele × resolved ancestry group | `No matching ancestry-frequency reference data are available for this allele/ancestry combination, so ancestry-based evidence coverage cannot be assessed for this result.` |

The `sparse` wording is the pre-existing sanctioned string. The `covered` and `no_data` wordings above are the sanctioned canonical strings. `detail` is an array (§6.2) and carries the sanctioned status wording above.

## Error Handling (applies to all endpoints)

- All 4xx/5xx responses return a generic, non-leaking error body: `{"error": "invalid_input", "message": "..."}`. No stack traces, no internal paths, no database error text ever returned to the client.
- Unsupported gene/drug combinations return an explicit `unsupported_combination` response — never a fabricated guess.
- All request bodies are validated against strict Pydantic schemas before any business logic runs. Gene names and drug names are validated against a whitelist derived from the reference tables, not accepted as arbitrary strings.
