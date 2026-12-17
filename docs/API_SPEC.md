# API_SPEC.md — VEDA

Base URL: `/api/v1`

## `POST /diplotype`
Resolve genotype to star-allele diplotype and base (genetic) phenotype.

> Every request/response example in this document is **executed verbatim** by
> `backend/tests/test_api_contract.py::TestDocumentedExamplesAreExecutable`.
> Examples must use values that exist in the reference tables
> (`supabase/seed-data/star_alleles.csv`, `cpic_guidelines.csv`,
> `enzyme_interactions.csv`) — a genotype that is not a sourced reference row
> returns 404 `unsupported_combination`, it does not resolve.

**Request:**
```json
{
  "gene": "CYP2D6",
  "genotype_input": "*4/*10"
}
```

**Response (200):**
```json
{
  "gene": "CYP2D6",
  "diplotype": "*4/*10",
  "genetic_phenotype": "intermediate",
  "confidence": "high",
  "is_ambiguous": false,
  "ambiguous_alternatives": [],
  "reasoning_path": ["star_allele_reference seed data: gene=CYP2D6, diplotype=*4/*10, source=..."]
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

`active_medications` carries **perpetrator** medications only — the drug being
asked about (`target_drug` on `/recommend`) is not a perpetrator and is not in
the enzyme-interaction reference, so including it is rejected with 400
`invalid_input`. `genetic_activity_score` is required for any CYP2D6 phenotype
other than `poor` (the moderate-inhibitor rule multiplies the base score; only
the strong-inhibitor rule is base-independent).

**Request:**
```json
{
  "gene": "CYP2D6",
  "genetic_phenotype": "normal",
  "genetic_activity_score": 1.25,
  "active_medications": ["duloxetine"]
}
```

**Response (200):**
```json
{
  "gene": "CYP2D6",
  "genetic_phenotype": "normal",
  "effective_phenotype": "intermediate",
  "effective_state": "resolved",
  "genetic_activity_score": 1.25,
  "effective_activity_score": 0.625,
  "phenoconversion_applied": true,
  "contributing_edges": [
    {"drug": "duloxetine", "interaction_type": "inhibitor", "strength": "moderate"}
  ],
  "interaction_warnings": [],
  "unresolved_reasons": [],
  "reasoning_path": ["enzyme_interaction_reference row id: ..."]
}
```

## `POST /recommend`
Full pipeline: genotype + medications → dosing recommendation.

**Request:**
```json
{
  "gene": "CYP2D6",
  "genotype_input": "*1/*1",
  "target_drug": "codeine",
  "active_medications": ["bupropion"],
  "self_reported_ancestry": "South Asian"
}
```

**Response (200):**
```json
{
  "genetic_phenotype": "normal",
  "effective_phenotype": "poor",
  "recommendation": "Avoid codeine use because of possibility of diminished analgesia. If opioid use is warranted, consider a non-tramadol option.",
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
  "fhir_resource": { "resourceType": "Bundle", "type": "collection", "entry": ["..."] }
}
```

### `fhir_resource` (FHIR R4 output)

**Contract amendment.** The abbreviated example above originally showed a bare
`MedicationRequest`. The delivered output is a **FHIR R4 (4.0.1) `Bundle` of type
`collection`**, because that is the smallest structure that preserves the
clinical meaning the interoperability layer is required to carry
(`ARCHITECTURE.md`: "FHIR Formatter → Structured MedicationRequest/Observation
JSON"; the genetic and medication-adjusted genetic and medication-adjusted phenotype must stay
distinct at every layer, including this one).

| Bundle entry | Resource | Carries |
|---|---|---|
| 1 | `Patient` | An **anonymous placeholder**. VEDA collects no identifiers (`PRIVACY.md`), but R4 requires `MedicationRequest.subject` (1..1). It has no `identifier`, `name`, `telecom`, `address` or `birthDate`, and its Narrative states it is a synthetic placeholder. A production integration must replace it. |
| 2 | `Observation` | The **diplotype call**: `valueString` = diplotype, plus components for the **genetic** phenotype, the ambiguity flag and (when numeric) the genetic activity score. `status` is `final` for a clean call and `preliminary` when a candidate set is flagged. |
| 3 | `Observation` | The **medication-adjusted effective phenotype**, `derivedFrom` entry 2, with the genic phenotype repeated as its own component so the two are never merged. When `effective_state != "resolved"` it carries **no** `value[x]` and sets `dataAbsentReason` — an unresolved state is never serialized as a settled phenotype. |
| 4 | `MedicationRequest` | The recommendation consequence. `status=draft`, `intent=proposal`, `supportingInformation`/`reasonReference` → entry 3. |

Dosing boundary: when `recommendation_action = "no_recommendation"` the
MedicationRequest is emitted with the standard R4 `doNotPerform = true` and **no**
`dosageInstruction`; the sourced text travels as a note. A declination can
therefore never be read as a dose.

Provenance and uncertainty are carried as `note` annotations (verbatim sourced
citations, the row's own `evidence_level`, the candidate set when flagged, and
all interaction/ancestry disclosures). VEDA's reference data contains no
LOINC/SNOMED/RxNorm codes, so **no coding is fabricated**: clinical concepts
travel as `text` (which FHIR permits) and only HL7's own required value sets are
coded. Resource ids are `uuid5` values derived from the clinical content, so
identical input yields a byte-identical bundle.

Structural validation of the emitted bundle is implemented in
`backend/app/services/fhir_validation.py` (no third-party FHIR library is in the
approved stack; the HL7 official validator CLI is not available in this
environment). It checks the R4 subset VEDA can actually violate: resource and
cardinality rules, HL7 value sets, `value[x]` exclusivity, no `null`s, reference
resolution inside the bundle, and no credential-shaped content. It is **not** a
substitute for the official validator.

**This is a demonstrative FHIR-shaped output, not a live EHR integration**
(`PRD.md` non-goals). No hospital system has been connected.

### `recommendation_action` (additive `/recommend` field)

Declares whether VEDA is actually recommending a dose. It is derived from the
sourced guideline row that was selected, so it never contradicts the
`recommendation` text or `evidence_level` sitting beside it:

| Value | Meaning |
|---|---|
| `recommendation_provided` | A sourced CPIC row supplies dosing guidance; `recommendation` carries it and `evidence_level` is its evidence classification. |
| `no_recommendation` | No dosing guidance is being given. Either the selected row's own sourced `evidence_level` is `No recommendation` (the row declines to recommend — `recommendation` still carries that row's text verbatim), or a hard block withheld it entirely (ambiguous / indeterminate / unresolved interaction), in which case `recommendation` is absent and the response is a 422. |
| `present_candidates_for_clinical_review` | The diplotype carried a resolvable candidate set. The candidate set travels in `ambiguity`, and the recommendation is only composed when every candidate converges on the selected band. |

Consumers rendering or gating on dosing guidance must treat `no_recommendation`
as "do not present a dose", and must not infer dosing intent from
`evidence_level` or prose alone.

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

- All 4xx/5xx responses return a generic, non-leaking body: `{"error": "...", "message": "..."}`. No stack traces, no internal paths, no database error text, no environment values and no exception representations are ever returned to the client. Unexpected failures return `500 {"error": "internal_error"}` and are logged server-side only.
- All request bodies are validated against strict Pydantic schemas before any business logic runs. Gene names and drug names are validated against whitelists derived from the reference tables, not accepted as arbitrary strings.
- Request schemas **reject unrecognised fields** (`extra="forbid"`). A misspelled clinical field is a validation error, never a silently-ignored one — for example `"active_medication"` (singular) must not be accepted as an empty medication list.

### Status-code taxonomy

The status code states *why* the request could not be answered. The same input
class always yields the same code on every endpoint.

| Status | `error` | Meaning |
|---|---|---|
| `422` | `invalid_input` | **Structurally wrong request**: missing, `null`, wrong-typed, empty/whitespace-only field, or a field the schema does not define. |
| `400` | `invalid_input` | **Well-formed request, value outside the reference vocabulary**: phenotype category, medication name, ancestry label, or a CYP2D6 phenoconversion request with no `genetic_activity_score`. |
| `404` | `unsupported_combination` | **Recognised request, no sourced reference row exists**: unknown gene, diplotype absent from the star-allele table, or a gene/drug pair with no guideline row. Never a fabricated or approximated answer. |
| `409` | `conflicting_source_data` | **The reference data itself is disputed**: a `BLOCKED-CONFLICTING` interaction row (G12), or divergent duplicate guideline rows for one branch. No phenotype or recommendation is computed. |
| `422` | `indication_required` | **`/recommend` only**: the gene-drug pair has indication-specific CPIC branches and `indication` was not supplied. Never defaults to a branch. |
| `422` | `insufficient_data` | **`/recommend` only**: an active medication interacts with the queried gene but the effect cannot be resolved with the sourced rules, so no definite effective phenotype exists. |
| `422` | *(structured, no `error` key)* | **Ambiguity**: the endpoint-specific ambiguity body (candidate set / `ambiguous_alternatives`). Never carries a dosing recommendation. |

An unknown gene is a `404 unsupported_combination` on `/diplotype`,
`/recommend` and `/phenoconvert` alike, because there is no sourced resource to
answer about. A *value* outside the vocabulary (`active_medications` entry,
phenotype, ancestry) remains a `400 invalid_input`: the resource exists, the
parameter is wrong.
