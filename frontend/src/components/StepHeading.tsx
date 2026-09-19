/**
 * Numbered step heading — the interface's information hierarchy primitive.
 *
 * The clinical chain is fixed and the numbering makes it explicit, so the
 * clinician can always tell which stage of the reasoning a panel belongs to:
 *
 *   1 patient / genotype input   4 active medications
 *   2 genetic result             5 phenoconversion → effective phenotype
 *   3 prescription context       6 recommendation, evidence & uncertainty
 *
 * The step label is NOT `aria-hidden`: it is part of the heading text, so a
 * screen-reader user hears the same ordering a sighted user sees.
 */
import type { ReactNode } from 'react'

export interface StepHeadingProps {
  readonly step: number
  readonly id: string
  readonly children: ReactNode
}

export function StepHeading({ step, id, children }: StepHeadingProps) {
  return (
    <h2 id={id} className="step-heading">
      <span className="step-heading__step">Step {step}</span>
      <span className="step-heading__title">{children}</span>
    </h2>
  )
}
