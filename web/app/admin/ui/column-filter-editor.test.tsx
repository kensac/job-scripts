// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { ColumnFilterEditor } from './column-filter-editor'

vi.mock('next/navigation', () => ({ usePathname: () => '/' }))

describe('board filter editor', () => {
  const dom = domTest()
  it('does not offer an ambiguous cross-currency pay comparison', async () => {
    const onApply = vi.fn()
    await dom.render(
      <ColumnFilterEditor
        scope="board"
        fields={[
          {
            key: 'comp_max',
            label: 'Posted pay maximum',
            kind: 'number',
            operators: ['gte'],
          },
        ]}
        value={[{ field: 'comp_max', operator: 'gte', value: '150000' }]}
        onApply={onApply}
      />,
    )
    expect(document.body.textContent).toContain('Amounts are not converted')
    const apply = Array.from(document.querySelectorAll('button')).find(
      (button) => button.textContent === 'Apply conditions',
    )!
    expect(apply.disabled).toBe(true)
    expect(onApply).not.toHaveBeenCalled()
  })
  it('shows a picked condition by its picks, without a raw JSON box', async () => {
    await dom.render(
      <ColumnFilterEditor
        scope="board"
        fields={[
          {
            key: 'place',
            label: 'Location',
            kind: 'place',
            operators: ['any_of', 'none_of'],
          },
        ]}
        value={[{ field: 'place', operator: 'any_of', value: '["US/CA"]' }]}
        onApply={vi.fn()}
      />,
    )
    expect(document.body.textContent).toContain('In CA, United States')
    expect(document.querySelector('input')).toBeNull()
  })
})
