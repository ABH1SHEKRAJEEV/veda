/**
 * VEDA API contract types.
 *
 * One source of truth for the wire format, transcribed from the backend
 * Pydantic schemas — this file adds NO clinical semantics of its own
 * (engineering rule 1):
 *
 *   /diplotype     -> backend/app/schemas/diplotype.py
 *   /phenoconvert  -> backend/app/schemas/phenoconvert.py
 *   /recommend     -> backend/app/schemas/recommend.py
 *   errors         -> backend/app/schemas/errors.py + API_SPEC.md
 *
 * Types are *inferred from Zod schemas* rather than hand-written twice, so the
 * runtime response check and the compile-time type cannot drift apart.
 *
 * Response objects use `.passthrough()`: the API contract (API_SPEC.md,
 * DATA_MODEL_ADDENDUM.md §6.2) is explicitly additive, so an unknown field must
 * never make a valid clinical response fail to parse. Requests use `.strict()`
 * to mirror the server's `extra="forbid"` — a misspelled clinical field is
 * rejected, never silently dropped.
 */
import { z } from 'zod'

// ---------------------------------------------------------------------------
// Shared vocabulary
// ---------------------------------------------------------------------------

/** Phenotype categories present in the reference vocabulary (star_alleles.csv). */
export const MetabolizerPhenotypeSchema = z.enum([
  'poor',
  'intermediate',
  'normal',
  'rapid',
  'ultrarapid',
  'indeterminate',
])
export type MetabolizerPhenotype = z.infer<typeof MetabolizerPhenotypeSchema>

/**
 * Typed phenoconversion state (phenoconversion_engine.EFFECTIVE_STATES).
 *
 * `resolved` is the ONLY state from which a dosing action may be composed.
 */
export const EffectiveStateSchema = z.enum([
  'resolved',
  'insufficient_data',
  'indeterminate_genotype',
])
export type EffectiveState = z.infer<typeof EffectiveStateSchema>

/** Whether VEDA is actually recommending a dose (API_SPEC.md `recommendation_action`). */
export const RecommendationActionSchema = z.enum([
  'recommendation_provided',
  'no_recommendation',
  'present_candidates_for_clinical_review',
])
export type RecommendationAction = z.infer<typeof RecommendationActionSchema>

/** Ancestry evidence-coverage status (DATA_MODEL_ADDENDUM.md §6.5). */
export const AncestryCoverageStatusSchema = z.enum(['covered', 'sparse', 'no_data'])
export type AncestryCoverageStatus = z.infer<typeof AncestryCoverageStatusSchema>

/** Ambiguity classification (DATA_MODEL_ADDENDUM.md §1). */
export const AmbiguityTypeSchema = z.enum(['indeterminate', 'candidate_set'])
export type AmbiguityType = z.infer<typeof AmbiguityTypeSchema>

/** `/diplotype` confidence value. `confidence` exists on `/diplotype` only. */
export type Confidence = string

// ---------------------------------------------------------------------------
// Shared response fragments
// ---------------------------------------------------------------------------

/** One medication that actually moved the activity score (engine `to_dict()`). */
export const ContributingEdgeSchema = z
  .object({
    drug: z.string(),
    interaction_type: z.string(),
    strength: z.string(),
  })
  .passthrough()
export type ContributingEdge = z.infer<typeof ContributingEdgeSchema>

/** Generic non-leaking error body: `{"error": "...", "message": "..."}`. */
export const GenericErrorResponseSchema = z
  .object({
    error: z.string(),
    message: z.string(),
  })
  .passthrough()
export type GenericErrorResponse = z.infer<typeof GenericErrorResponseSchema>

/** Additive, disclosure-only ancestry evidence coverage (§6.2). */
export const AncestryCoverageSchema = z
  .object({
    self_reported_ancestry: z.string(),
    status: AncestryCoverageStatusSchema,
    detail: z.array(z.string()),
  })
  .passthrough()
export type AncestryCoverage = z.infer<typeof AncestryCoverageSchema>

/** Structured ambiguity object embedded in a 200 `/recommend` response (§1). */
export const AmbiguityObjectSchema = z
  .object({
    ambiguity_type: AmbiguityTypeSchema,
    candidate_diplotypes: z.array(z.string()),
    candidate_phenotypes: z.array(z.string()),
    recommendation_action: RecommendationActionSchema,
  })
  .passthrough()
export type AmbiguityObject = z.infer<typeof AmbiguityObjectSchema>

/**
 * FHIR R4 output (`API_SPEC.md` `fhir_resource` contract amendment).
 *
 * A `Bundle` of type `collection` whose entries are, in order: an anonymous
 * placeholder `Patient`, the diplotype `Observation` (genetic phenotype), the
 * effective-phenotype `Observation`, and the `MedicationRequest` carrying the
 * recommendation consequence.
 *
 * Only the fields this UI actually reads are modelled; `.passthrough()` keeps
 * every other R4 element intact so the raw view can display the real resource
 * rather than a client-side reconstruction of it.
 */
export const FhirBundleEntrySchema = z
  .object({
    fullUrl: z.string(),
    resource: z
      .object({
        resourceType: z.string(),
        id: z.string(),
      })
      .passthrough(),
  })
  .passthrough()
export type FhirBundleEntry = z.infer<typeof FhirBundleEntrySchema>

export const FhirBundleSchema = z
  .object({
    resourceType: z.literal('Bundle'),
    type: z.string(),
    id: z.string(),
    entry: z.array(FhirBundleEntrySchema),
  })
  .passthrough()
export type FhirBundle = z.infer<typeof FhirBundleSchema>

/** One structured provenance entry (addendum §4: source_class travels with the citation). */
export const EvidenceSourceSchema = z
  .object({
    kind: z.string(),
    row_id: z.string(),
    source_class: z.string().nullable(),
    citation: z.string(),
    fields: z.record(z.union([z.string(), z.number(), z.null()])),
  })
  .passthrough()
export type EvidenceSource = z.infer<typeof EvidenceSourceSchema>

// ---------------------------------------------------------------------------
// POST /diplotype
// ---------------------------------------------------------------------------

export const DiplotypeRequestSchema = z
  .object({
    gene: z.string().min(1),
    genotype_input: z.string().min(1),
  })
  .strict()
export type DiplotypeRequest = z.infer<typeof DiplotypeRequestSchema>

/** 200 — unambiguous resolution. */
export const DiplotypeResponseSchema = z
  .object({
    gene: z.string(),
    diplotype: z.string(),
    /** Derived purely from genotype; never medication-adjusted (engineering rule 4). */
    genetic_phenotype: z.string(),
    confidence: z.string(),
    is_ambiguous: z.boolean(),
    ambiguous_alternatives: z.array(z.string()),
    reasoning_path: z.array(z.string()),
  })
  .passthrough()
export type DiplotypeResponse = z.infer<typeof DiplotypeResponseSchema>

/** 422 — structured ambiguity body (never a confident single answer). */
export const AmbiguousDiplotypeResponseSchema = z
  .object({
    gene: z.string(),
    is_ambiguous: z.literal(true),
    ambiguous_alternatives: z.array(z.string()),
    message: z.string(),
    ambiguity_type: AmbiguityTypeSchema.nullable().optional(),
    candidate_diplotypes: z.array(z.string()).optional(),
    candidate_phenotypes: z.array(z.string()).optional(),
    recommendation_action: RecommendationActionSchema.nullable().optional(),
  })
  .passthrough()
export type AmbiguousDiplotypeResponse = z.infer<typeof AmbiguousDiplotypeResponseSchema>

/** 404 — no sourced star-allele reference row. */
export const UnsupportedDiplotypeResponseSchema = z
  .object({
    gene: z.string(),
    genotype_input: z.string(),
    error: z.literal('unsupported_combination'),
    message: z.string(),
  })
  .passthrough()
export type UnsupportedDiplotypeResponse = z.infer<typeof UnsupportedDiplotypeResponseSchema>

// ---------------------------------------------------------------------------
// POST /phenoconvert
// ---------------------------------------------------------------------------

export const PhenoconvertRequestSchema = z
  .object({
    gene: z.string().min(1),
    genetic_phenotype: z.string().min(1),
    active_medications: z.array(z.string().min(1)).default([]),
    genetic_activity_score: z.number().nullable().optional(),
  })
  .strict()
export type PhenoconvertRequest = z.infer<typeof PhenoconvertRequestSchema>

export const PhenoconvertResponseSchema = z
  .object({
    gene: z.string(),
    /** Echoed unchanged — never the medication-adjusted value (engineering rule 4). */
    genetic_phenotype: z.string(),
    /** Medication-adjusted. Carries the canonical 'indeterminate' term when `effective_state !== 'resolved'`. */
    effective_phenotype: z.string(),
    effective_state: EffectiveStateSchema,
    genetic_activity_score: z.number().nullable(),
    effective_activity_score: z.number().nullable(),
    phenoconversion_applied: z.boolean(),
    contributing_edges: z.array(ContributingEdgeSchema),
    interaction_warnings: z.array(z.string()),
    unresolved_reasons: z.array(z.string()),
    reasoning_path: z.array(z.string()),
  })
  .passthrough()
export type PhenoconvertResponse = z.infer<typeof PhenoconvertResponseSchema>

/** 404 — unknown gene for a phenotype-based endpoint. */
export const UnsupportedGeneResponseSchema = z
  .object({
    gene: z.string(),
    error: z.literal('unsupported_combination'),
    message: z.string(),
  })
  .passthrough()
export type UnsupportedGeneResponse = z.infer<typeof UnsupportedGeneResponseSchema>

// ---------------------------------------------------------------------------
// POST /recommend
// ---------------------------------------------------------------------------

export const RecommendRequestSchema = z
  .object({
    gene: z.string().min(1),
    genotype_input: z.string().min(1),
    target_drug: z.string().min(1),
    active_medications: z.array(z.string().min(1)).default([]),
    /** Required for pairs with indication-specific CPIC branches (e.g. CYP2C19 + clopidogrel). */
    indication: z.string().min(1).nullable().optional(),
    /** Used ONLY for the evidence-coverage disclosure — never alters clinical fields (PRIVACY.md). */
    self_reported_ancestry: z.string().min(1).nullable().optional(),
  })
  .strict()
export type RecommendRequest = z.infer<typeof RecommendRequestSchema>

/** 200 — full pipeline result. */
export const RecommendationResponseSchema = z
  .object({
    gene: z.string(),
    target_drug: z.string(),
    diplotype: z.string(),
    genetic_phenotype: z.string(),
    genetic_activity_score: z.number().nullable(),
    effective_phenotype: z.string(),
    effective_activity_score: z.number().nullable(),
    phenoconversion_applied: z.boolean(),
    effective_state: EffectiveStateSchema,
    contributing_edges: z.array(ContributingEdgeSchema),
    interaction_warnings: z.array(z.string()),
    /** Verbatim sourced guideline text. Only a dose when `recommendation_action === 'recommendation_provided'`. */
    recommendation: z.string(),
    evidence_level: z.string(),
    recommendation_action: RecommendationActionSchema,
    is_ambiguous: z.boolean(),
    ambiguity: AmbiguityObjectSchema.nullable().optional(),
    evidence_sources: z.array(EvidenceSourceSchema),
    reasoning_path: z.array(z.string()),
    /** Omitted entirely when `self_reported_ancestry` was not supplied (§6.2). */
    ancestry_coverage: AncestryCoverageSchema.optional(),
    /**
     * FHIR R4 Bundle. Optional in the type because the contract is additive and
     * an older backend would not carry it — the UI must then say so rather than
     * invent a resource (see `FhirToggle`).
     */
    fhir_resource: FhirBundleSchema.optional(),
  })
  .passthrough()
export type RecommendationResponse = z.infer<typeof RecommendationResponseSchema>

/** 422 — hard-blocked ambiguity. Never carries a dosing recommendation. */
export const AmbiguousRecommendationResponseSchema = z
  .object({
    gene: z.string(),
    target_drug: z.string(),
    is_ambiguous: z.literal(true),
    ambiguity_type: AmbiguityTypeSchema,
    candidate_diplotypes: z.array(z.string()),
    candidate_phenotypes: z.array(z.string()),
    recommendation_action: RecommendationActionSchema,
    genetic_phenotype: z.string().nullable().optional(),
    effective_phenotype: z.string().nullable().optional(),
    recommendation: z.null().optional(),
    evidence_level: z.string().nullable().optional(),
    message: z.string(),
  })
  .passthrough()
export type AmbiguousRecommendationResponse = z.infer<
  typeof AmbiguousRecommendationResponseSchema
>

/** 404 — no sourced guideline row for gene/drug/phenotype. */
export const UnsupportedRecommendationResponseSchema = z
  .object({
    gene: z.string(),
    target_drug: z.string(),
    genotype_input: z.string(),
    error: z.literal('unsupported_combination'),
    message: z.string(),
  })
  .passthrough()
export type UnsupportedRecommendationResponse = z.infer<
  typeof UnsupportedRecommendationResponseSchema
>

// ---------------------------------------------------------------------------
// Error taxonomy (API_SPEC.md status-code taxonomy)
// ---------------------------------------------------------------------------

/** Error codes the generic `{error, message}` body can carry. */
export type ApiErrorCode =
  | 'invalid_input'
  | 'indication_required'
  | 'insufficient_data'
  | 'unsupported_combination'
  | 'conflicting_source_data'
  | 'internal_error'
  | (string & {})
