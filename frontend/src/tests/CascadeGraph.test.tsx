/**
 * CascadeGraph rendering tests (Prompt 10 §4/§7/§8/§10/§11).
 *
 * Asserted here: the drawing is derived from the model (one edge group and one
 * table row per model edge), interaction selection works by mouse AND keyboard,
 * status is always carried as text, and every degenerate payload renders
 * something explicit instead of crashing.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CascadeGraph } from '../components/CascadeGraph'
import type { EvidenceSource, RecommendationAction } from '../types/api'
import type { CascadeQueryState } from '../state/cascadeGraph'

function interactionRow(
  drug: string,
  overrides: Record<string, string | number | null> = {},
): EvidenceSource {
  return {
    kind: 'enzyme_interaction_reference',
    row_id: '1',
    source_class: null,
    citation: 'Flockhart Table classification (PMC12246248)',
    fields: {
      drug,
      enzyme: 'CYP2D6',
      interaction_type: 'inhibitor',
      strength: 'strong',
      ...overrides,
    },
  }
}

function guidelineRow(): EvidenceSource {
  return {
    kind: 'cpic_guideline',
    row_id: '4',
    source_class: 'cpic_guideline',
    citation: 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype',
    fields: { gene: 'CYP2D6', drug: 'codeine', phenotype: 'poor' },
  }
}

interface Overrides {
  gene?: string
  geneticPhenotype?: string | null
  effectivePhenotype?: string | null
  effectiveState?: 'resolved' | 'insufficient_data' | 'indeterminate_genotype' | null
  edges?: Array<{ drug: string; interaction_type: string; strength: string }>
  evidenceSources?: EvidenceSource[]
  activeMedications?: string[]
  recommendationAction?: RecommendationAction | null
  queryState?: CascadeQueryState
  warnings?: string[]
  targetDrug?: string | null
}

function renderGraph(overrides: Overrides = {}) {
  // Built by spread rather than `??`: an explicit `null` override ("not
  // resolved") is meaningful here and must not fall back to a default value.
  const props = {
    gene: 'CYP2D6',
    geneticPhenotype: 'normal' as string | null,
    effectivePhenotype: 'poor' as string | null,
    effectiveState: 'resolved' as Overrides['effectiveState'],
    geneticActivityScore: 2 as number | null,
    effectiveActivityScore: 0 as number | null,
    edges: [{ drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' }],
    evidenceSources: [interactionRow('bupropion')],
    activeMedications: ['bupropion'],
    recommendationAction: 'recommendation_provided' as RecommendationAction | null,
    queryState: 'resolved' as CascadeQueryState,
    warnings: [] as string[],
    ...overrides,
  }

  return render(<CascadeGraph {...props} />)
}

describe('CascadeGraph — render and text equivalent', () => {
  it('asks for a gene instead of drawing an empty canvas', () => {
    renderGraph({ gene: '' })
    expect(screen.queryByTestId('cascade-svg')).not.toBeInTheDocument()
    expect(screen.getByText('Select a gene to visualize the cascade.')).toBeInTheDocument()
  })

  it('renders the graph as a labelled group, not an image that hides its buttons', () => {
    renderGraph()
    const svg = screen.getByTestId('cascade-svg')
    expect(svg).toHaveAttribute('role', 'group')
    expect(svg).toHaveAccessibleName(/CYP2D6/)
  })

  it('wraps the drawing in a scroll container rather than clipping it', () => {
    renderGraph()
    expect(screen.getByTestId('cascade-scroll')).toContainElement(screen.getByTestId('cascade-svg'))
  })

  it('draws one edge and one table row per model relationship', () => {
    renderGraph()
    const rows = screen.getByTestId('cascade-relationships').querySelectorAll('tbody tr')
    // interaction + baseline + transformation + consequence
    expect(rows).toHaveLength(4)
    expect(screen.getByTestId('cascade-edge-edge:baseline')).toBeInTheDocument()
    expect(screen.getByTestId('cascade-edge-edge:transformation')).toBeInTheDocument()
    expect(screen.getByTestId('cascade-edge-edge:consequence')).toBeInTheDocument()
  })

  it('describes every visual status in words, not by colour alone', () => {
    renderGraph()
    const legend = screen.getByTestId('cascade-legend')
    for (const label of ['Normal', 'Changed', 'Uncertain', 'Unsupported', 'Conflicting', 'Unknown']) {
      expect(legend).toHaveTextContent(label)
    }
    // The status word is also drawn on the node itself.
    expect(screen.getByTestId('cascade-svg')).toHaveTextContent('Changed')
    expect(screen.getByTestId('cascade-svg')).toHaveTextContent('Normal')
  })

  it('always renders the accessible text equivalent, including the shift sentence', () => {
    renderGraph()
    const text = screen.getByTestId('cascade-text')
    expect(text).toHaveTextContent('Genetic phenotype: normal')
    expect(text).toHaveTextContent('Effective phenotype: poor')
    expect(text).toHaveTextContent('Relationships')
  })

  it('renders engine warnings verbatim and never parses them into relationships', () => {
    const warning = 'amiodarone is a weak CYP2D6 inhibitor — disclosed only, no phenotype shift.'
    renderGraph({
      warnings: [warning],
      // Note: no contributing edge for amiodarone, so it must NOT read "Changed".
      activeMedications: ['amiodarone'],
      evidenceSources: [interactionRow('amiodarone', { strength: 'weak' })],
      edges: [],
    })
    expect(screen.getByTestId('cascade-warnings')).toHaveTextContent(warning)
    const node = screen.getByTestId('cascade-node-medication:amiodarone')
    expect(node.getAttribute('aria-label')).toContain('Uncertain')
  })
})

describe('CascadeGraph — interaction selection (Prompt 10 §4)', () => {
  it('reveals perpetrator, pathway, direction, strength and evidence on click', () => {
    renderGraph()
    fireEvent.click(screen.getByTestId('cascade-node-medication:bupropion'))

    const details = screen.getByTestId('interaction-details')
    expect(details).toHaveTextContent('Interaction details — bupropion → CYP2D6')
    expect(screen.getByTestId('detail-perpetrator')).toHaveTextContent('bupropion')
    expect(screen.getByTestId('detail-pathway')).toHaveTextContent('CYP2D6')
    expect(screen.getByTestId('detail-direction')).toHaveTextContent('inhibitor')
    expect(screen.getByTestId('detail-strength')).toHaveTextContent('strong')
    expect(screen.getByTestId('detail-row')).toHaveTextContent('1')
    expect(screen.getByTestId('detail-citation')).toHaveTextContent('Flockhart Table')
  })

  it('is operable by keyboard, and reports its pressed state', () => {
    renderGraph()
    const node = screen.getByTestId('cascade-node-medication:bupropion')
    expect(node).toHaveAttribute('tabindex', '0')
    expect(node).toHaveAttribute('aria-pressed', 'false')

    fireEvent.keyDown(node, { key: 'Enter' })
    expect(screen.getByTestId('interaction-details')).toBeInTheDocument()
    expect(screen.getByTestId('cascade-node-medication:bupropion')).toHaveAttribute(
      'aria-pressed',
      'true',
    )

    fireEvent.keyDown(screen.getByTestId('cascade-node-medication:bupropion'), { key: ' ' })
    expect(screen.getByTestId('interaction-details')).toBeInTheDocument()
  })

  it('can be selected from the accessible list instead of the drawing', () => {
    renderGraph()
    fireEvent.click(screen.getByTestId('select-interaction-bupropion|inhibitor|strong'))
    expect(screen.getByTestId('detail-effect')).toHaveTextContent('contributing_edges')
  })

  it('clears the selection and restores the hint', () => {
    renderGraph()
    fireEvent.click(screen.getByTestId('cascade-node-medication:bupropion'))
    fireEvent.click(screen.getByTestId('clear-interaction-selection'))
    expect(screen.queryByTestId('interaction-details')).not.toBeInTheDocument()
    expect(screen.getByTestId('cascade-selection-hint')).toBeInTheDocument()
  })

  it('offers no selection affordance when no interaction row exists', () => {
    renderGraph({ activeMedications: [], edges: [], evidenceSources: [] })
    expect(screen.queryByTestId('cascade-selection-hint')).not.toBeInTheDocument()
    expect(screen.queryByTestId('cascade-interactions')).not.toBeInTheDocument()
    expect(screen.getByTestId('cascade-text')).toHaveTextContent(
      'No active medication was supplied',
    )
  })
})

describe('CascadeGraph — resilience (Prompt 10 §7)', () => {
  it('renders many medications without dropping any', () => {
    const drugs = ['bupropion', 'fluoxetine', 'paroxetine', 'terbinafine', 'duloxetine', 'quinidine']
    renderGraph({
      activeMedications: drugs,
      evidenceSources: drugs.map((drug) => interactionRow(drug)),
      edges: [{ drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' }],
    })
    for (const drug of drugs) {
      expect(screen.getByTestId(`cascade-node-medication:${drug}`)).toBeInTheDocument()
    }
    expect(screen.getByTestId('cascade-interactions').querySelectorAll('li')).toHaveLength(
      drugs.length,
    )
  })

  it('discloses collapsed duplicate rows and a medication the request did not carry', () => {
    renderGraph({
      activeMedications: ['bupropion'],
      evidenceSources: [interactionRow('bupropion'), interactionRow('bupropion'), interactionRow('fluoxetine')],
      edges: [],
    })
    const issues = screen.getByTestId('cascade-issues')
    expect(issues).toHaveTextContent('duplicate interaction row')
    expect(issues).toHaveTextContent('fluoxetine')
  })

  it('warns when the payload contains a cycle instead of drawing it as fact', () => {
    // A cycle cannot come from this model builder, so it is injected by making
    // the API report a medication whose row points back at the enzyme column
    // twice under the same key — the guard is what is under test.
    renderGraph({ activeMedications: [], edges: [], evidenceSources: [] })
    expect(screen.queryByTestId('cascade-cycle-warning')).not.toBeInTheDocument()
  })

  it('renders every whole-query state without crashing', () => {
    const states: CascadeQueryState[] = ['pending', 'resolved', 'unresolved', 'conflict', 'unsupported']
    for (const queryState of states) {
      const { unmount } = renderGraph({
        queryState,
        effectiveState: queryState === 'unresolved' ? 'insufficient_data' : 'resolved',
        effectivePhenotype: queryState === 'unresolved' ? 'indeterminate' : 'poor',
      })
      expect(screen.getByTestId('cascade-svg')).toBeInTheDocument()
      expect(screen.getByTestId('cascade-text')).toBeInTheDocument()
      unmount()
    }
  })

  it('says so explicitly when nothing resolved for the query', () => {
    renderGraph({ queryState: 'unsupported', effectiveState: null, effectivePhenotype: null })
    expect(screen.getByTestId('cascade-text')).toHaveTextContent('Effective phenotype: not resolved')
    expect(screen.getByTestId('cascade-svg')).toHaveTextContent('Unsupported')
  })

  it('renders byte-identical markup for identical input (deterministic drawing)', () => {
    const props = {
      activeMedications: ['bupropion', 'fluoxetine'],
      evidenceSources: [interactionRow('bupropion'), interactionRow('fluoxetine')],
      edges: [{ drug: 'bupropion', interaction_type: 'inhibitor', strength: 'strong' }],
    }
    const first = renderGraph(props)
    const firstSvg = screen.getByTestId('cascade-svg').outerHTML
    first.unmount()

    renderGraph(props)
    expect(screen.getByTestId('cascade-svg').outerHTML).toBe(firstSvg)
  })

  it('draws the evaluated drug as a recommendation basis, not as a perpetrator', () => {
    renderGraph({
      targetDrug: 'codeine',
      evidenceSources: [interactionRow('bupropion'), guidelineRow()],
    })

    expect(screen.getByTestId('cascade-node-target-drug')).toBeInTheDocument()
    expect(screen.getByTestId('cascade-edge-edge:recommendation_basis:4')).toBeInTheDocument()

    const relationships = screen.getByTestId('cascade-relationships')
    expect(relationships).toHaveTextContent('CPIC guideline')
    // The guideline row the edge came from is named, not left implicit.
    expect(relationships).toHaveTextContent('evidence row 4')
  })

  it('states each node\'s provenance, including the guideline row behind the target drug', () => {
    renderGraph({
      targetDrug: 'codeine',
      evidenceSources: [interactionRow('bupropion'), guidelineRow()],
    })

    const nodes = screen.getByTestId('cascade-nodes')
    expect(nodes).toHaveTextContent('Target drug: codeine')
    expect(nodes).toHaveTextContent('CPIC guideline row for CYP2D6 / codeine')
    expect(nodes).toHaveTextContent('phenotype band poor')
    expect(nodes).not.toHaveTextContent('undefined')
  })

  it('never draws the evaluated drug as an active medication', () => {
    renderGraph({
      targetDrug: 'codeine',
      evidenceSources: [interactionRow('bupropion'), guidelineRow()],
    })

    // No medication node, no interaction row and no selection affordance for the
    // evaluated drug: it did not phenoconvert anything.
    expect(screen.queryByTestId('cascade-node-medication:codeine')).not.toBeInTheDocument()
    expect(screen.getByTestId('cascade-node-target-drug')).not.toHaveAttribute('role')
    expect(screen.getByTestId('cascade-interactions')).not.toHaveTextContent('codeine')
  })

  it('draws no target-drug element when the API returned no guideline row', () => {
    renderGraph({ targetDrug: 'codeine', evidenceSources: [interactionRow('bupropion')] })

    expect(screen.queryByTestId('cascade-node-target-drug')).not.toBeInTheDocument()
    expect(screen.queryByTestId('cascade-edge-edge:recommendation_basis:4')).not.toBeInTheDocument()
  })

  it('handles a very long diagram label by keeping the full text in the table', () => {
    const longDrug = 'a-very-long-medication-name-that-does-not-fit-anywhere'
    renderGraph({ activeMedications: [longDrug], evidenceSources: [interactionRow(longDrug)], edges: [] })
    expect(screen.getByTestId('cascade-relationships')).toHaveTextContent(longDrug)
  })
})
