/**
 * Phenoconversion (Step 5) — genetic phenotype → effective phenotype.
 *
 * The whole point of this panel is that the two values can never be confused:
 * they sit side by side under explicit headers, with their own activity scores
 * and an explicit provenance line naming which stage produced each one.
 *
 * It also always answers "why?" — either naming the medication(s) that moved the
 * score, or stating plainly that nothing moved it and why (Prompt 9 §6).
 */
import type {
  ContributingEdge,
  EffectiveState,
  EvidenceSource,
  RecommendationAction,
} from '../types/api'
import { phenotypeTerm } from '../types/domain'
import { explainPhenoconversion } from '../state/phenoconversionExplanation'
import type { CascadeQueryState } from '../state/cascadeGraph'
import { CascadeGraph } from './CascadeGraph'
import { StepHeading } from './StepHeading'

export interface PhenoconversionPanelProps {
  readonly gene: string
  readonly geneticPhenotype: string | null
  readonly effectivePhenotype: string | null
  readonly effectiveState: EffectiveState | null
  readonly geneticActivityScore: number | null
  readonly effectiveActivityScore: number | null
  readonly edges: readonly ContributingEdge[]
  readonly warnings: readonly string[]
  /** Structured interaction provenance from the API — what the graph draws. */
  readonly evidenceSources: readonly EvidenceSource[]
  readonly activeMedications: readonly string[]
  readonly recommendationAction: RecommendationAction | null
  readonly queryState: CascadeQueryState
  readonly targetDrug: string | null
  /** Presentation only: forwards the in-flight flag to the cascade placeholder. */
  readonly loading?: boolean
}

function formatGeneticScore(score: number | null): string {
  return score === null ? 'undefined (range or not applicable)' : String(score)
}

function formatEffectiveScore(score: number | null): string {
  return score === null ? 'undefined (not resolved)' : String(score)
}

export function PhenoconversionPanel({
  gene,
  geneticPhenotype,
  effectivePhenotype,
  effectiveState,
  geneticActivityScore,
  effectiveActivityScore,
  edges,
  warnings,
  evidenceSources,
  activeMedications,
  recommendationAction,
  queryState,
  targetDrug,
  loading = false,
}: PhenoconversionPanelProps) {
  const explanation = explainPhenoconversion({
    gene,
    geneticPhenotype,
    effectivePhenotype,
    effectiveState,
    edges,
    warnings,
    activeMedicationCount: activeMedications.length,
  })

  const geneticTerm = geneticPhenotype ? phenotypeTerm(geneticPhenotype) : null
  const effectiveTerm = effectivePhenotype ? phenotypeTerm(effectivePhenotype) : null

  return (
    <section className="panel" aria-labelledby="phenoconversion-heading">
      <StepHeading step={5} id="phenoconversion-heading">
        Phenoconversion — effective phenotype
      </StepHeading>

      <div className="compare" data-testid="phenotype-comparison">
        <div className="compare__col">
          <h3>Genetic (genotype only)</h3>
          <p data-testid="compare-genetic-phenotype">
            {geneticTerm ? geneticTerm.label : 'not resolved'}
          </p>
          <p className="muted">Activity score: {formatGeneticScore(geneticActivityScore)}</p>
          <p className="muted">Source: the diplotype call. No medications applied.</p>
        </div>

        <div className="compare__col">
          <h3>Effective (medication-adjusted)</h3>
          <p data-testid="compare-effective-phenotype">
            {effectiveTerm ? effectiveTerm.label : 'not resolved'}
          </p>
          <p className="muted">Activity score: {formatEffectiveScore(effectiveActivityScore)}</p>
          <p className="muted">
            Source: the phenoconversion engine, over the active medication list.
            {activeMedications.length > 0
              ? ` ${activeMedications.length} active medication(s) supplied.`
              : ' No active medications supplied.'}
          </p>
        </div>
      </div>

      <p className="badges">
        <span className="badge" data-testid="phenoconversion-change-badge">
          {explanation.adjusted ? 'Changed by medications' : 'Not changed by medications'}
        </span>
        <span className="badge" data-testid="phenoconversion-state-badge">
          Phenoconversion state: {effectiveState ?? 'not available'}
        </span>
      </p>

      <div className="notice" role="status" data-testid="phenoconversion-explanation">
        <p data-testid="phenoconversion-headline">{explanation.headline}</p>
        {explanation.details.length > 0 ? (
          <ul data-testid="phenoconversion-details">
            {explanation.details.map((detail) => (
              <li key={detail}>{detail}</li>
            ))}
          </ul>
        ) : null}
      </div>

      <CascadeGraph
        gene={gene}
        geneticPhenotype={geneticPhenotype}
        effectivePhenotype={effectivePhenotype}
        effectiveState={effectiveState}
        geneticActivityScore={geneticActivityScore}
        effectiveActivityScore={effectiveActivityScore}
        edges={edges}
        evidenceSources={evidenceSources}
        activeMedications={activeMedications}
        recommendationAction={recommendationAction}
        queryState={queryState}
        warnings={warnings}
        targetDrug={targetDrug}
        loading={loading}
      />
    </section>
  )
}
