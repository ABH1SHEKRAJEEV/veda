/**
 * Shift direction for the cascade visualization.
 *
 * Separated from the component so the helper can be unit-tested and so the
 * component module exports components only (React Fast Refresh requirement).
 *
 * This is a mechanical comparison of the two sourced phenotype values the API
 * returned (genetic vs effective). It is NOT a risk score, and no clinical rule
 * is invented here (engineering rule 1).
 */
import type { EffectiveState } from '../types/api'

export type ShiftDirection = 'unchanged' | 'reduced' | 'increased' | 'indeterminate'

/** Canonical order of the sourced phenotype vocabulary, for direction only. */
export const PHENOTYPE_ORDER = ['poor', 'intermediate', 'normal', 'rapid', 'ultrarapid'] as const

export const SHIFT_LABELS: Record<ShiftDirection, string> = {
  unchanged: 'No phenotype shift',
  reduced: 'Reduced activity (shift toward lower metabolism)',
  increased: 'Increased activity (shift toward higher metabolism)',
  indeterminate: 'Shift not resolved',
}

export function shiftDirection(
  geneticPhenotype: string | null,
  effectivePhenotype: string | null,
  effectiveState: EffectiveState | null,
): ShiftDirection {
  // A non-'resolved' state means there is no definite effective phenotype to
  // compare against — never present the genetic value as the effective one.
  if (effectiveState !== null && effectiveState !== 'resolved') return 'indeterminate'
  if (!geneticPhenotype || !effectivePhenotype) return 'unchanged'
  const from = PHENOTYPE_ORDER.indexOf(geneticPhenotype as (typeof PHENOTYPE_ORDER)[number])
  const to = PHENOTYPE_ORDER.indexOf(effectivePhenotype as (typeof PHENOTYPE_ORDER)[number])
  // An unbanded value is not ordered — do not imply a direction for it.
  if (from === -1 || to === -1) return 'indeterminate'
  if (to === from) return 'unchanged'
  return to < from ? 'reduced' : 'increased'
}
