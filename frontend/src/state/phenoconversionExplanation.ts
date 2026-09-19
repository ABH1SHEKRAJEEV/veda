/**
 * Why the effective phenotype differs from — or matches — the genetic one.
 *
 * Every branch here restates something the API returned. The module invents no
 * clinical rule (AGENTS.md Rule #1); it only decides which API-provided fact
 * explains the current pair of values, so the UI never has to say "no difference
 * shown" and leave the clinician wondering whether the medications were ignored
 * (Prompt 9 §6).
 *
 *   adjusted               contributing_edges is non-empty → medications moved the score
 *   unresolved             effective_state !== 'resolved' → no definite effective phenotype
 *   no_medications         nothing selected, so equality is definitional
 *   no_adjustment_disclosed medications selected, no edge, but the API disclosed why
 *                          (weak inhibitor = disclosure-only, or no sourced row for the gene)
 *   no_adjustment          medications selected, no edge and no disclosure returned
 *   not_available          no effective phenotype exists for this result at all
 */
import type { ContributingEdge, EffectiveState } from '../types/api'

export type PhenoconversionExplanationKind =
  | 'not_available'
  | 'unresolved'
  | 'adjusted'
  | 'no_medications'
  | 'no_adjustment_disclosed'
  | 'no_adjustment'

export interface PhenoconversionExplanation {
  readonly kind: PhenoconversionExplanationKind
  readonly headline: string
  /** API-provided strings (interaction warnings / edges), never generated prose. */
  readonly details: readonly string[]
  /** True only when at least one medication actually changed the activity score. */
  readonly adjusted: boolean
}

export interface ExplanationInput {
  readonly gene: string
  readonly geneticPhenotype: string | null
  readonly effectivePhenotype: string | null
  readonly effectiveState: EffectiveState | null
  readonly edges: readonly ContributingEdge[]
  readonly warnings: readonly string[]
  readonly activeMedicationCount: number
}

export function explainPhenoconversion(input: ExplanationInput): PhenoconversionExplanation {
  const { gene, effectivePhenotype, effectiveState, edges, warnings } = input

  if (effectiveState === null || effectivePhenotype === null) {
    return {
      kind: 'not_available',
      headline: 'No effective phenotype is available for this result.',
      details: [],
      adjusted: false,
    }
  }

  if (effectiveState !== 'resolved') {
    return {
      kind: 'unresolved',
      headline:
        `An interaction affecting ${gene} was identified, but its effect cannot be resolved with ` +
        'the sourced reference rules. No definite effective phenotype is reported — the value ' +
        'shown is the "not resolved" term, not the unadjusted genetic phenotype.',
      details: warnings,
      adjusted: false,
    }
  }

  if (edges.length > 0) {
    const noun = edges.length === 1 ? 'interaction' : 'interactions'
    return {
      kind: 'adjusted',
      headline: `${edges.length} active medication ${noun} changed the ${gene} activity score selected below the genetic band.`,
      details: edges.map(
        (edge) => `${edge.drug} — ${edge.strength} ${edge.interaction_type} of ${gene}`,
      ),
      adjusted: true,
    }
  }

  if (input.activeMedicationCount === 0) {
    return {
      kind: 'no_medications',
      headline:
        'No active medications are selected, so no medication adjustment is possible. The ' +
        'effective phenotype equals the genetic phenotype by definition — this is not the system ' +
        'ignoring medication input.',
      details: [],
      adjusted: false,
    }
  }

  if (warnings.length > 0) {
    return {
      kind: 'no_adjustment_disclosed',
      headline:
        `No selected medication changed the ${gene} activity score. The API disclosed the ` +
        'reason(s) this medication list produced no adjustment:',
      details: warnings,
      adjusted: false,
    }
  }

  return {
    kind: 'no_adjustment',
    headline: `No selected medication changed the ${gene} activity score.`,
    details: ['The API returned no interaction disclosures for this medication list.'],
    adjusted: false,
  }
}
