import type { ComponentProps } from 'react'

import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { PhenoconversionPanel } from '../components/PhenoconversionPanel'

const BUPROPION_EDGE = { drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' }

/** The sourced guideline row the API returns for the evaluated drug. */
const GUIDELINE_ROW = {
  kind: 'cpic_guideline',
  row_id: '4',
  source_class: 'cpic_guideline',
  citation: 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype',
  fields: { gene: 'CYP2D6', drug: 'codeine', phenotype: 'poor' },
}

/**
 * `targetDrug` is pulled out of the spread because the prop is a required
 * `string | null`: spreading a `Partial` would widen it to `| undefined`, which
 * the prop type deliberately does not accept. Omitting it means "no target
 * drug", so the default is an explicit `null`.
 */
function renderPanel(overrides: Partial<ComponentProps<typeof PhenoconversionPanel>> = {}) {
  const { targetDrug = null, ...rest } = overrides
  return render(
    <PhenoconversionPanel
      targetDrug={targetDrug}
      gene="CYP2D6"
      geneticPhenotype="normal"
      effectivePhenotype="poor"
      effectiveState="resolved"
      geneticActivityScore={2}
      effectiveActivityScore={0}
      edges={[BUPROPION_EDGE]}
      warnings={[]}
      evidenceSources={[]}
      activeMedications={['bupropion']}
      recommendationAction="recommendation_provided"
      queryState="resolved"
      {...rest}
    />,
  )
}

describe('PhenoconversionPanel — genetic and effective are never confusable', () => {
  it('shows both phenotypes side by side under explicit headers', () => {
    renderPanel()

    expect(screen.getByText('Genetic (genotype only)')).toBeInTheDocument()
    expect(screen.getByText('Effective (medication-adjusted)')).toBeInTheDocument()
    expect(screen.getByTestId('compare-genetic-phenotype')).toHaveTextContent('Normal metabolizer')
    expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('Poor metabolizer')
  })

  it('shows each value with its own activity score and provenance line', () => {
    renderPanel()
    expect(screen.getByText('Activity score: 2')).toBeInTheDocument()
    expect(screen.getByText('Activity score: 0')).toBeInTheDocument()
    expect(screen.getByText(/Source: the diplotype call. No medications applied./)).toBeInTheDocument()
    expect(screen.getByText(/Source: the phenoconversion engine/)).toBeInTheDocument()
  })

  it('carries the step number in its heading', () => {
    renderPanel()
    expect(
      screen.getByRole('heading', { name: /Step 5.*Phenoconversion/i }),
    ).toBeInTheDocument()
  })
})

describe('PhenoconversionPanel — explains every outcome in text', () => {
  it('says the score was changed by medications and names them', () => {
    renderPanel()

    expect(screen.getByTestId('phenoconversion-change-badge')).toHaveTextContent(
      'Changed by medications',
    )
    expect(screen.getByTestId('phenoconversion-headline')).toHaveTextContent(
      '1 active medication interaction changed the CYP2D6 activity score',
    )
    expect(screen.getByTestId('phenoconversion-details')).toHaveTextContent(
      'bupropion — strong inhibitor of CYP2D6',
    )
  })

  it('states plainly that nothing moved the score when there are no medications', () => {
    renderPanel({
      geneticPhenotype: 'normal',
      effectivePhenotype: 'normal',
      geneticActivityScore: 2,
      effectiveActivityScore: 2,
      edges: [],
      activeMedications: [],
    })

    expect(screen.getByTestId('phenoconversion-change-badge')).toHaveTextContent(
      'Not changed by medications',
    )
    expect(screen.getByTestId('phenoconversion-headline')).toHaveTextContent(
      'no medication adjustment is possible',
    )
  })

  it('discloses a weak-inhibitor no-op instead of implying the medication was ignored', () => {
    renderPanel({
      geneticPhenotype: 'poor',
      effectivePhenotype: 'poor',
      geneticActivityScore: 0,
      effectiveActivityScore: 0,
      edges: [],
      warnings: ['amiodarone is a weak CYP2D6 inhibitor — disclosed only, no phenotype shift.'],
      activeMedications: ['amiodarone'],
    })

    expect(screen.getByTestId('phenoconversion-details')).toHaveTextContent(
      'amiodarone is a weak CYP2D6 inhibitor',
    )
  })

  it('refuses to present a definite effective phenotype when the state is unresolved', () => {
    renderPanel({
      effectivePhenotype: 'indeterminate',
      effectiveState: 'insufficient_data',
      effectiveActivityScore: null,
      edges: [],
      warnings: ['interaction could not be resolved'],
    })

    expect(screen.getByTestId('phenoconversion-headline')).toHaveTextContent(
      'No definite effective phenotype is reported',
    )
    expect(screen.getByTestId('phenoconversion-change-badge')).toHaveTextContent(
      'Not changed by medications',
    )
    // Queried by test id: the cascade's node-provenance table carries the same
    // sentence for the effective-phenotype node, so a text query is ambiguous.
    expect(screen.getByTestId('phenoconversion-state-badge')).toHaveTextContent(
      'Phenoconversion state: insufficient_data',
    )
  })

  it('shows "not resolved" rather than the genetic value when no effective phenotype exists', () => {
    renderPanel({
      effectivePhenotype: null,
      effectiveState: null,
      effectiveActivityScore: null,
      edges: [],
      activeMedications: [],
      queryState: 'pending',
    })

    expect(screen.getByTestId('compare-effective-phenotype')).toHaveTextContent('not resolved')
    expect(screen.getByTestId('phenoconversion-headline')).toHaveTextContent(
      'No effective phenotype is available',
    )
  })
})

describe('PhenoconversionPanel — forwards the evaluated drug to the cascade', () => {
  it('draws the target-drug lane without making the target drug a medication', () => {
    renderPanel({ targetDrug: 'codeine', evidenceSources: [GUIDELINE_ROW] })

    expect(screen.getByTestId('cascade-node-target-drug')).toBeInTheDocument()
    expect(screen.getByTestId('cascade-relationships')).toHaveTextContent('CPIC guideline')
    expect(screen.queryByTestId('cascade-node-medication:codeine')).not.toBeInTheDocument()
  })

  it('draws no target-drug lane when no evaluated drug is on screen yet', () => {
    renderPanel({ targetDrug: null, evidenceSources: [GUIDELINE_ROW] })

    expect(screen.queryByTestId('cascade-node-target-drug')).not.toBeInTheDocument()
  })
})

describe('PhenoconversionPanel — includes the cascade visualization accessibly', () => {
  it('renders the graph plus a text equivalent', () => {
    renderPanel()
    // A labelled group, not `img`: the medication nodes are real buttons and an
    // `img` role would hide them from assistive technology.
    expect(screen.getByTestId('cascade-svg')).toHaveAttribute('role', 'group')
    expect(screen.getByTestId('cascade-svg')).toHaveAccessibleName(/bupropion|strong|interaction/i)
    expect(screen.getByTestId('cascade-text')).toHaveTextContent('bupropion — strong inhibitor of CYP2D6')
  })
})
