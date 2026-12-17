/**
 * UI option lists — DERIVED INPUT VOCABULARY, NOT CLINICAL OUTPUT.
 *
 * UI_SPEC.md requires every clinical input to be a constrained dropdown with no
 * free text. The API exposes no metadata endpoint, so these lists are
 * transcribed from the committed, sourced reference data:
 *
 *   genes / diplotypes        <- supabase/seed-data/star_alleles.csv
 *   target drugs / indications <- supabase/seed-data/cpic_guidelines.csv
 *   perpetrator medications    <- supabase/seed-data/enzyme_interactions.csv
 *   ancestry input vocabulary  <- supabase/seed-data/DATA_MODEL_ADDENDUM.md §6.3
 *
 * Two rules govern this module:
 *
 *  1. The SERVER IS AUTHORITATIVE (engineering rule 8). These lists only shape
 *     the dropdown; the API re-validates every value against the reference
 *     tables and rejects anything outside them. A stale list here can only
 *     produce a rejected request — never a wrong clinical result.
 *  2. NOTHING CLINICAL IS INVENTED (engineering rule 1). No phenotype,
 *     recommendation, interaction strength or activity score is derived here;
 *     the interaction strength shown beside a medication is copied verbatim
 *     from the seed row so the UI can disclose a `BLOCKED-CONFLICTING` row
 *     before the API hard-blocks on it.
 *
 * MAINTENANCE: if any seed CSV changes, this file must be regenerated in the
 * same change. `src/tests/referenceOptions.test.ts` asserts the structural
 * invariants (non-empty, unique, every gene has diplotypes and a target drug),
 * which catches a partial edit but not a seed addition.
 */

export interface ReferenceOption {
  /** Value sent to the API. */
  readonly value: string
  /** Display label. */
  readonly label: string
}

export interface MedicationOption extends ReferenceOption {
  /** Verbatim `strength` from enzyme_interactions.csv, including BLOCKED-CONFLICTING. */
  readonly strength: string
  /** Verbatim `interaction_type` from enzyme_interactions.csv. */
  readonly interactionType: string
}

/** `strength` value the engine refuses to score (G12; audit finding C). */
export const BLOCKED_CONFLICTING_STRENGTH = 'BLOCKED-CONFLICTING'

/** Genes present in star_alleles.csv (mirrors `known_genes()`). */
export const GENES: readonly ReferenceOption[] = [
  { value: 'CYP2D6', label: 'CYP2D6' },
  { value: 'CYP2C19', label: 'CYP2C19' },
  { value: 'CYP2C9', label: 'CYP2C9' },
]

/** Diplotypes present in star_alleles.csv, per gene. */
export const DIPLOTYPES_BY_GENE: Readonly<Record<string, readonly ReferenceOption[]>> = {
  CYP2D6: [
    '*1/*1',
    '*1/*2',
    '*1/*10',
    '*1/*41',
    '*1/*9',
    '*10/*41x3',
    '*2x2/*10',
    '*4/*10',
    '*4/*41',
    '*10/*10',
    '*10/*41',
    '*41/*41',
    '*1/*5',
    '*3/*4',
    '*4/*4',
    '*5/*5',
    '*5/*6',
    '*1/*1xN',
    '*1/*2xN',
    '*1/*22',
  ].map((value) => ({ value, label: value })),
  CYP2C19: [
    '*17/*17',
    '*1/*17',
    '*1/*1',
    '*1/*2',
    '*1/*3',
    '*2/*17',
    '*3/*17',
    '*2/*2',
    '*2/*3',
    '*3/*3',
  ].map((value) => ({ value, label: value })),
  CYP2C9: ['*1/*1', '*1/*2', '*1/*3', '*2/*2', '*2/*3', '*3/*3'].map((value) => ({
    value,
    label: value,
  })),
}

/**
 * Target drugs with a sourced guideline row, per gene (cpic_guidelines.csv).
 *
 * CYP2C9 is absent by design: its only seeded guideline is the two-gene
 * warfarin table, which DATA_MODEL_ADDENDUM.md §5 requires to be built as a
 * separate module. Offering nothing is the honest state — offering warfarin
 * through the single-gene pipeline would fabricate a result.
 */
export const TARGET_DRUGS_BY_GENE: Readonly<Record<string, readonly ReferenceOption[]>> = {
  CYP2D6: [{ value: 'codeine', label: 'codeine' }],
  CYP2C19: [{ value: 'clopidogrel', label: 'clopidogrel' }],
  CYP2C9: [],
}

/**
 * Indication branches per gene/drug (cpic_guidelines.csv `indication` column).
 *
 * A non-empty list means the API returns 422 `indication_required` unless one
 * of these values is supplied — it never defaults to a branch.
 */
export const INDICATIONS_BY_GENE_DRUG: Readonly<Record<string, readonly ReferenceOption[]>> = {
  'CYP2D6|codeine': [{ value: 'analgesia', label: 'analgesia' }],
  // The three indication families CPIC 2022 actually publishes for
  // clopidogrel: Table 2's "ACS and/or PCI" and "non-ACS, non-PCI
  // cardiovascular" columns, and Table 3's neurovascular indications. The
  // former "other cardiovascular" option was sourced to a non-CPIC (UK
  // CERSI) guideline and has been removed: offering it would select an
  // indication the CPIC seed table does not carry.
  'CYP2C19|clopidogrel': [
    { value: 'ACS/PCI', label: 'ACS/PCI' },
    { value: 'non-ACS/non-PCI', label: 'non-ACS/non-PCI' },
    { value: 'neurovascular/stroke/TIA', label: 'neurovascular/stroke/TIA' },
  ],
}

/**
 * Gene/drug pairs for which the API REQUIRES `indication`.
 *
 * Mirrors the backend's `indication_required()` rule exactly: it is true when a
 * pair's sourced guideline rows carry more than one distinct non-empty
 * indication. A single-indication pair (CYP2D6 + codeine, all rows 'analgesia')
 * keeps the field optional. The server enforces this; the UI mirrors it only so
 * the form can require the field for usability.
 */
const INDICATION_REQUIRED_PAIRS: readonly string[] = ['CYP2C19|clopidogrel']

export function isIndicationRequired(gene: string, drug: string): boolean {
  return INDICATION_REQUIRED_PAIRS.includes(`${gene}|${drug}`)
}

/**
 * Perpetrator medications per gene (enzyme_interactions.csv).
 *
 * The target drug is NOT a perpetrator and must never appear here — including
 * it makes `/phenoconvert` and `/recommend` reject the request with 400
 * `invalid_input` (API_SPEC.md).
 */
export const PERPETRATOR_MEDICATIONS_BY_GENE: Readonly<
  Record<string, readonly MedicationOption[]>
> = {
  CYP2D6: [
    { value: 'bupropion', label: 'bupropion', strength: 'strong', interactionType: 'inhibitor' },
    { value: 'fluoxetine', label: 'fluoxetine', strength: 'strong', interactionType: 'inhibitor' },
    { value: 'paroxetine', label: 'paroxetine', strength: 'strong', interactionType: 'inhibitor' },
    { value: 'quinidine', label: 'quinidine', strength: 'strong', interactionType: 'inhibitor' },
    {
      value: 'terbinafine',
      label: 'terbinafine',
      strength: BLOCKED_CONFLICTING_STRENGTH,
      interactionType: 'inhibitor',
    },
    { value: 'duloxetine', label: 'duloxetine', strength: 'moderate', interactionType: 'inhibitor' },
    { value: 'sertraline', label: 'sertraline', strength: 'moderate', interactionType: 'inhibitor' },
    { value: 'amiodarone', label: 'amiodarone', strength: 'weak', interactionType: 'inhibitor' },
    { value: 'cimetidine', label: 'cimetidine', strength: 'weak', interactionType: 'inhibitor' },
  ],
  CYP2C19: [
    { value: 'fluvoxamine', label: 'fluvoxamine', strength: 'strong', interactionType: 'inhibitor' },
    { value: 'omeprazole', label: 'omeprazole', strength: 'strong', interactionType: 'inhibitor' },
    { value: 'esomeprazole', label: 'esomeprazole', strength: 'strong', interactionType: 'inhibitor' },
  ],
  CYP2C9: [],
}

/**
 * Canonical ancestry INPUT vocabulary (DATA_MODEL_ADDENDUM.md §6.3).
 *
 * Used exclusively for the evidence-coverage disclosure; it never alters
 * phenotype, activity score or recommendation text (PRIVACY.md).
 */
export const ANCESTRY_OPTIONS: readonly ReferenceOption[] = [
  'European',
  'Ashkenazi Jewish',
  'East Asian',
  'Sub-Saharan African',
  'African',
  'South Asian',
  'Southeast Asian',
  'East/Southeast Asian',
  'Native Oceanian',
  'Near Eastern',
].map((value) => ({ value, label: value }))

// ---------------------------------------------------------------------------
// Lookup helpers used by the panels
// ---------------------------------------------------------------------------

export function diplotypeOptions(gene: string): readonly ReferenceOption[] {
  return DIPLOTYPES_BY_GENE[gene] ?? []
}

export function targetDrugOptions(gene: string): readonly ReferenceOption[] {
  return TARGET_DRUGS_BY_GENE[gene] ?? []
}

export function indicationOptions(gene: string, drug: string): readonly ReferenceOption[] {
  return INDICATIONS_BY_GENE_DRUG[`${gene}|${drug}`] ?? []
}

export function medicationOptions(gene: string): readonly MedicationOption[] {
  return PERPETRATOR_MEDICATIONS_BY_GENE[gene] ?? []
}

export function isBlockedConflicting(medication: MedicationOption): boolean {
  return medication.strength === BLOCKED_CONFLICTING_STRENGTH
}
