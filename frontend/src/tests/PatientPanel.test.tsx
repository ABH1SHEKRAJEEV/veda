import type { ComponentProps } from 'react'

import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { PatientPanel } from '../components/PatientPanel'

function renderPanel(overrides: Partial<ComponentProps<typeof PatientPanel>> = {}) {
  const props = {
    gene: '',
    genotypeInput: '',
    ancestry: '',
    onGeneChange: vi.fn(),
    onGenotypeChange: vi.fn(),
    onAncestryChange: vi.fn(),
    ...overrides,
  }
  const utils = render(<PatientPanel {...props} />)
  return { ...utils, props }
}

describe('PatientPanel — constrained clinical input (UI_SPEC.md §1)', () => {
  it('offers gene / diplotype / ancestry as dropdowns and no free-text field at all', () => {
    renderPanel()

    expect(screen.getByLabelText('Gene').tagName).toBe('SELECT')
    expect(screen.getByLabelText('Diplotype').tagName).toBe('SELECT')
    expect(screen.getByLabelText(/Self-reported ancestry/).tagName).toBe('SELECT')
    // No free-text input exists anywhere in the input panel.
    expect(document.querySelectorAll('input')).toHaveLength(0)
  })

  it('collects no patient identifiers (PRIVACY.md minimal collection)', () => {
    renderPanel({ gene: 'CYP2D6' })
    const labels = Array.from(document.querySelectorAll('label')).map((node) => node.textContent)
    expect(labels.join(' ')).not.toMatch(/name|record|mrn|birth|dob|email|address/i)
  })

  it('is labelled as synthetic test input and never presents itself as a real patient', () => {
    renderPanel()
    expect(screen.getByText(/Synthetic test input only/i)).toBeInTheDocument()
    expect(screen.getByText(/collects no patient identifiers/i)).toBeInTheDocument()
  })

  it('disables the diplotype dropdown until a gene is selected', () => {
    renderPanel()
    expect(screen.getByLabelText('Diplotype')).toBeDisabled()
  })

  it('constrains the diplotype list to the selected gene', async () => {
    const user = userEvent.setup()
    const { rerender, props } = renderPanel({ gene: 'CYP2D6' })

    const options = screen.getAllByRole('option').map((option) => option.textContent)
    expect(options).toContain('*1/*22') // CYP2D6 row
    expect(options).not.toContain('*17/*17') // CYP2C19-only row

    rerender(<PatientPanel {...props} gene="CYP2C19" />)
    const cyp2c19Options = screen.getAllByRole('option').map((option) => option.textContent)
    expect(cyp2c19Options).toContain('*17/*17')
    expect(cyp2c19Options).not.toContain('*1/*22')

    // Selection goes through the change handler, never through free text.
    await user.selectOptions(screen.getByLabelText('Diplotype'), '*1/*2')
    expect(props.onGenotypeChange).toHaveBeenCalledWith('*1/*2')
  })

  it('reports when a gene has no supported diplotype rather than inventing one', () => {
    renderPanel({ gene: 'CYP2C9X' })
    expect(screen.getByText(/No diplotype in the star-allele reference table/)).toBeInTheDocument()
  })

  it('states that ancestry is disclosure-only', () => {
    renderPanel()
    expect(
      screen.getByText(/never changes the phenotype, the activity score or the recommendation/i),
    ).toBeInTheDocument()
  })

  it('shows step 1 in its heading so the clinical stage is unambiguous', () => {
    renderPanel()
    expect(screen.getByRole('heading', { name: /Step 1.*Patient & genotype input/i })).toBeInTheDocument()
  })
})
