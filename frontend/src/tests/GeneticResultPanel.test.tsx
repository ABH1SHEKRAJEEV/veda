import type { ComponentProps } from 'react'

import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { GeneticResultPanel } from '../components/GeneticResultPanel'
import type { GeneticLayer } from '../state/workflowState'
import { confidenceTerm } from '../types/domain'

const RESOLVED: GeneticLayer = {
  status: 'resolved',
  diplotype: '*1/*2',
  geneticPhenotype: 'normal',
  confidence: 'high',
  reasoningPath: ['star_allele_reference row id 2 — CYP2D6 *1/*2 (CPIC 2021)'],
}

const AMBIGUOUS: GeneticLayer = {
  status: 'ambiguous',
  ambiguity: {
    ambiguityType: 'candidate_set',
    candidateDiplotypes: ['*1/*2', '*1/*4'],
    candidatePhenotypes: ['normal', 'intermediate'],
    recommendationAction: 'present_candidates_for_clinical_review',
    ambiguousAlternatives: ['*1/*2', '*1/*4'],
    message: 'Diplotype phase could not be resolved.',
  },
}

function renderPanel(overrides: Partial<ComponentProps<typeof GeneticResultPanel>> = {}) {
  return render(
    <GeneticResultPanel
      gene="CYP2D6"
      genotypeInput="*1/*2"
      genetic={RESOLVED}
      status="recommendation_available"
      {...overrides}
    />,
  )
}

describe('GeneticResultPanel — resolved call', () => {
  it('shows the genotype input, diplotype, genetic phenotype and confidence', () => {
    renderPanel()

    expect(screen.getByTestId('genotype-input')).toHaveTextContent('CYP2D6 · *1/*2')
    expect(screen.getByTestId('diplotype')).toHaveTextContent('*1/*2')
    expect(screen.getByTestId('genetic-result-phenotype')).toHaveTextContent(
      'Normal metabolizer (NM)',
    )
    expect(screen.getByTestId('genetic-confidence-badge')).toHaveTextContent('High confidence')
  })

  it('labels the phenotype as genotype-only so it cannot be read as the adjusted value', () => {
    renderPanel()
    expect(screen.getByText(/No medication has been applied to this value/i)).toBeInTheDocument()
  })

  it('lists the reference rows the call cited', () => {
    renderPanel()
    expect(screen.getByTestId('genetic-evidence')).toHaveTextContent('star_allele_reference row id 2')
  })

  it('does not silently drop a missing reasoning path', () => {
    renderPanel({ genetic: { ...RESOLVED, reasoningPath: [] } as GeneticLayer })
    expect(screen.getByRole('alert')).toHaveTextContent('no evidence rows')
  })

  // A resolved call must not have an unrecognised confidence value relabelled as
  // ambiguity: Step 6 renders the same value as "Unrecognised confidence value",
  // and asserting an ambiguity here would state something the API never claimed.
  it('reports an unrecognised confidence value as unrecognised, not as ambiguity', () => {
    renderPanel({ genetic: { ...RESOLVED, confidence: 'low' } as GeneticLayer })

    const badge = screen.getByTestId('genetic-confidence-badge')
    expect(badge).toHaveTextContent('Unrecognised confidence value: low')
    expect(badge).not.toHaveTextContent('Ambiguous diplotype')
    // The step-6 badge for this same value says the same thing.
    expect(confidenceTerm('low').label).toBe('Unrecognised confidence value: low')
  })

  it('reports a missing confidence value as not reported, not as ambiguity', () => {
    renderPanel({ genetic: { ...RESOLVED, confidence: '' } as GeneticLayer })

    const badge = screen.getByTestId('genetic-confidence-badge')
    expect(badge).toHaveTextContent('Confidence not reported')
    expect(badge).not.toHaveTextContent('Ambiguous diplotype')
  })

  it('keeps reading "High confidence" for the documented high value', () => {
    renderPanel({ genetic: { ...RESOLVED, confidence: 'high' } as GeneticLayer })
    expect(screen.getByTestId('genetic-confidence-badge')).toHaveTextContent('High confidence')
  })
})

describe('GeneticResultPanel — ambiguous call', () => {
  it('asserts no definitive phenotype and lists the candidate alternatives', () => {
    renderPanel({ genetic: AMBIGUOUS })

    const block = screen.getByTestId('genetic-ambiguous')
    expect(block).toHaveTextContent('no definitive phenotype is asserted')
    expect(block).toHaveTextContent('remains unresolved')
    expect(screen.getByTestId('candidate-diplotypes')).toHaveTextContent('*1/*2, *1/*4')
    expect(block).toHaveTextContent('normal, intermediate')
    expect(screen.getByTestId('genetic-confidence-badge')).toHaveTextContent('Ambiguous diplotype')
  })

  it('does not render a genetic phenotype when the call is ambiguous', () => {
    renderPanel({ genetic: AMBIGUOUS })
    expect(screen.queryByTestId('genetic-result-phenotype')).not.toBeInTheDocument()
    expect(screen.getByTestId('diplotype')).toHaveTextContent('—')
  })
})

describe('GeneticResultPanel — no result yet / failures', () => {
  it('explains that no genotype has been selected yet', () => {
    renderPanel({ genetic: null, status: 'idle', gene: '', genotypeInput: '' })
    expect(screen.getByTestId('genetic-pending')).toHaveTextContent('No genotype has been selected')
  })

  it('explains what is still required for an incomplete selection', () => {
    renderPanel({ genetic: null, status: 'empty', genotypeInput: '' })
    expect(screen.getByTestId('genetic-pending')).toHaveTextContent(
      'Select a gene and a diplotype',
    )
  })

  it('does not present an unsupported diplotype as if it resolved', () => {
    renderPanel({
      genetic: { status: 'unsupported', message: 'No sourced star-allele row exists.' },
    })
    expect(screen.getByTestId('genetic-unsupported')).toHaveTextContent('No sourced star-allele row')
    expect(screen.queryByTestId('genetic-result-phenotype')).not.toBeInTheDocument()
  })
})
