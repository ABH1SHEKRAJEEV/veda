import type { ComponentProps } from 'react'

import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { MedicationList } from '../components/MedicationList'

function renderList(overrides: Partial<ComponentProps<typeof MedicationList>> = {}) {
  const props = {
    gene: 'CYP2D6',
    selected: [] as readonly string[],
    recomputing: false,
    onAdd: vi.fn(),
    onRemove: vi.fn(),
    onClear: vi.fn(),
    ...overrides,
  }
  const utils = render(<MedicationList {...props} />)
  return { ...utils, props }
}

describe('MedicationList — constrained editing', () => {
  it('offers only supported medications, never free text', async () => {
    const user = userEvent.setup()
    const { props } = renderList()

    expect(document.querySelectorAll('input')).toHaveLength(0)
    await user.selectOptions(screen.getByLabelText('Add medication'), 'bupropion')
    expect(props.onAdd).toHaveBeenCalledWith('bupropion')
  })

  it('excludes already-selected medications from the add list', () => {
    renderList({ selected: ['bupropion'] })
    const options = screen.getAllByRole('option').map((option) => option.textContent ?? '')
    expect(options.some((option) => option.startsWith('bupropion'))).toBe(false)
    expect(options.some((option) => option.startsWith('duloxetine'))).toBe(true)
  })

  it('never lists the target drug as a perpetrator', () => {
    renderList()
    const options = screen.getAllByRole('option').map((option) => option.textContent ?? '')
    expect(options.some((option) => option.startsWith('codeine'))).toBe(false)
  })

  it('disables editing until a gene with supported interactions is selected', () => {
    const empty = renderList({ gene: '' })
    expect(screen.getByLabelText('Add medication')).toBeDisabled()
    empty.unmount()

    renderList({ gene: 'CYP2C9' })
    expect(screen.getByLabelText('Add medication')).toBeDisabled()
  })
})

describe('MedicationList — remove and clear', () => {
  it('removes a medication by name-accessible button', async () => {
    const user = userEvent.setup()
    const { props } = renderList({ selected: ['bupropion', 'amiodarone'] })

    await user.click(screen.getByRole('button', { name: 'Remove bupropion' }))
    expect(props.onRemove).toHaveBeenCalledWith('bupropion')
  })

  it('clears the whole list', async () => {
    const user = userEvent.setup()
    const { props } = renderList({ selected: ['bupropion', 'duloxetine'] })

    await user.click(screen.getByTestId('clear-medications'))
    expect(props.onClear).toHaveBeenCalledTimes(1)
    expect(props.onRemove).not.toHaveBeenCalled()
  })

  it('disables Clear all when nothing is selected', () => {
    renderList({ selected: [] })
    expect(screen.getByTestId('clear-medications')).toBeDisabled()
  })

  it('states the consequence of an empty list rather than staying silent', () => {
    renderList({ selected: [] })
    expect(screen.getByTestId('no-medications')).toHaveTextContent(
      'effective phenotype will equal the genetic phenotype',
    )
  })
})

describe('MedicationList — recalculation is visible', () => {
  it('shows an explicit recalculation status while the API recomputes', () => {
    renderList({ selected: ['bupropion'], recomputing: true })
    expect(screen.getByTestId('recompute-status')).toHaveTextContent('Recalculating…')
  })

  it('shows an up-to-date status otherwise', () => {
    renderList({ selected: ['bupropion'], recomputing: false })
    expect(screen.getByTestId('recompute-status')).toHaveTextContent('Up to date')
  })

  it('tells the user that add/remove triggers a full recompute', () => {
    renderList()
    expect(
      screen.getByText(/immediately recomputes the cascade and the recommendation/i),
    ).toBeInTheDocument()
  })
})

describe('MedicationList — unsupported medication handling', () => {
  it('flags a BLOCKED-CONFLICTING interaction with the reason, not just a colour', () => {
    renderList({ selected: ['terbinafine'] })

    const flag = screen.getByTestId('blocked-terbinafine')
    expect(flag).toHaveTextContent('Source conflict')
    expect(flag).toHaveTextContent('409 conflicting_source_data')
  })

  it('flags a selection that is not in this gene\u2019s supported list', () => {
    renderList({ gene: 'CYP2D6', selected: ['fluvoxamine'] })
    expect(screen.getByTestId('unsupported-fluvoxamine')).toHaveTextContent(
      'Not in the supported list for this gene',
    )
  })
})
