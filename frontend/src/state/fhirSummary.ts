/**
 * FHIR bundle summary — a read-only description of what the API actually
 * returned (Prompt 12 §7: consumers must be able to see what is in the bundle).
 *
 * This module COMPUTES NOTHING CLINICAL. It reads the structures the backend
 * emitted (`fhir_formatter.py`) and reports them, so the UI can show the real
 * resource instead of a client-side reconstruction of one. Where a value is
 * absent from the bundle, the summary reports `null` and the UI says "not
 * present in the bundle" — it never fills the gap.
 *
 * Component lookup is by the `code.text` label the formatter writes. Those
 * labels are part of the emitted FHIR output, so a mismatch is a real contract
 * change and is surfaced as "not present" rather than guessed at.
 */
import type { FhirBundle, FhirBundleEntry } from '../types/api'

/** The verbatim component labels the backend emits (fhir_formatter.py). */
export const FHIR_COMPONENT = {
  geneticPhenotype: 'Genetic phenotype (genotype only)',
  ambiguityFlag: 'Ambiguous diplotype call',
  ambiguityType: 'Ambiguity type',
  candidateDiplotypes: 'Candidate diplotypes (clinical review required)',
  candidatePhenotypes: 'Candidate phenotypes (clinical review required)',
  preservedGeneticPhenotype: 'Genetic phenotype (preserved separately)',
  phenoconversionState: 'Phenoconversion state',
  phenoconversionApplied: 'Phenoconversion applied',
} as const

export interface FhirResourceKind {
  readonly resourceType: string
  readonly count: number
}

export interface FhirBundleSummary {
  /** True when the bundle is structurally usable by this viewer. */
  readonly available: boolean
  readonly bundleId: string | null
  readonly bundleType: string | null
  readonly entries: number
  readonly resourceKinds: readonly FhirResourceKind[]
  readonly diplotype: string | null
  readonly geneticPhenotype: string | null
  readonly effectivePhenotype: string | null
  /** Present-and-absent, not a guessed phenotype. */
  readonly effectivePhenotypeAbsentReason: string | null
  readonly preliminary: boolean
  readonly doNotPerform: boolean
  readonly hasDosageInstruction: boolean
  readonly dosageText: string | null
  readonly notes: number
  readonly reason: string | null
}

type Component = { code?: { text?: string }; [key: string]: unknown }

function resources(bundle: FhirBundle, resourceType: string): FhirBundleEntry['resource'][] {
  return bundle.entry
    .filter((entry) => entry.resource?.resourceType === resourceType)
    .map((entry) => entry.resource)
}

function componentValue(
  resource: Record<string, unknown> | undefined,
  label: string,
): unknown {
  const components = (resource?.component ?? []) as Component[]
  for (const component of components) {
    if (component?.code?.text !== label) continue
    for (const key of ['valueString', 'valueDecimal', 'valueBoolean', 'valueInteger']) {
      if (key in component) return component[key]
    }
  }
  return undefined
}

function asText(value: unknown): string | null {
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return null
}

/** The genetic-layer Observation: every Observation that is not the effective one. */
function geneticObservation(bundle: FhirBundle) {
  const observations = resources(bundle, 'Observation') as Record<string, unknown>[]
  return observations.find(
    (observation) =>
      !String((observation.code as { text?: string } | undefined)?.text ?? '')
        .toLowerCase()
        .includes('effective'),
  )
}

function effectiveObservation(bundle: FhirBundle) {
  const observations = resources(bundle, 'Observation') as Record<string, unknown>[]
  return observations.find((observation) =>
    String((observation.code as { text?: string } | undefined)?.text ?? '')
      .toLowerCase()
      .includes('effective'),
  )
}

function medicationRequest(bundle: FhirBundle) {
  return resources(bundle, 'MedicationRequest')[0] as Record<string, unknown> | undefined
}

/**
 * Describe a `fhir_resource` of unknown shape.
 *
 * `raw` is typed `unknown` on purpose: the client only knows it parsed as JSON,
 * and a mis-shaped value must be reported as unusable rather than coerced into
 * something that looks like a valid clinical resource.
 */
export function summariseFhirBundle(raw: unknown): FhirBundleSummary {
  const empty: FhirBundleSummary = {
    available: false,
    bundleId: null,
    bundleType: null,
    entries: 0,
    resourceKinds: [],
    diplotype: null,
    geneticPhenotype: null,
    effectivePhenotype: null,
    effectivePhenotypeAbsentReason: null,
    preliminary: false,
    doNotPerform: false,
    hasDosageInstruction: false,
    dosageText: null,
    notes: 0,
    reason: null,
  }

  if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) {
    return { ...empty, reason: 'the value returned was not a JSON object' }
  }

  const candidate = raw as Partial<FhirBundle>
  if (candidate.resourceType !== 'Bundle') {
    return {
      ...empty,
      reason: `expected a Bundle, received ${String(candidate.resourceType)}`,
    }
  }
  if (!Array.isArray(candidate.entry) || candidate.entry.length === 0) {
    return { ...empty, reason: 'the bundle carries no entries' }
  }

  const bundle = candidate as FhirBundle
  const counts = new Map<string, number>()
  for (const entry of bundle.entry) {
    const kind = entry?.resource?.resourceType ?? 'unknown'
    counts.set(kind, (counts.get(kind) ?? 0) + 1)
  }

  const genetic = geneticObservation(bundle)
  const effective = effectiveObservation(bundle)
  const request = medicationRequest(bundle)

  const absentReason = effective?.dataAbsentReason as
    | { text?: string; coding?: { code?: string }[] }
    | undefined

  const dosageInstructions = (request?.dosageInstruction ?? []) as { text?: string }[]
  const requestNotes = (request?.note ?? []) as unknown[]
  const geneticNotes = (genetic?.note ?? []) as unknown[]

  return {
    available: true,
    bundleId: typeof bundle.id === 'string' ? bundle.id : null,
    bundleType: typeof bundle.type === 'string' ? bundle.type : null,
    entries: bundle.entry.length,
    resourceKinds: [...counts.entries()].map(([resourceType, count]) => ({
      resourceType,
      count,
    })),
    diplotype: asText(genetic?.valueString),
    geneticPhenotype: asText(componentValue(genetic, FHIR_COMPONENT.geneticPhenotype)),
    // A phenotype is only reported when the bundle actually asserts one.
    effectivePhenotype: asText(effective?.valueString),
    effectivePhenotypeAbsentReason: absentReason
      ? asText(absentReason.text) ?? asText(absentReason.coding?.[0]?.code)
      : null,
    preliminary: genetic?.status === 'preliminary',
    doNotPerform: request?.doNotPerform === true,
    hasDosageInstruction: dosageInstructions.length > 0,
    dosageText: asText(dosageInstructions[0]?.text),
    notes: requestNotes.length + geneticNotes.length,
    reason: null,
  }
}
