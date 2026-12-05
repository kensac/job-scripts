import { describe, expect, it } from 'vitest'
import { paramsToState, stateToParams } from '../../saved-views'
import {
  columnFilterLabel,
  listValues,
  placeLabel,
  readColumnFilters,
  withPicks,
} from './column-filters'

describe('column filter state', () => {
  it('preserves punctuation and whitespace through account-backed saved views', () => {
    const rules = [
      { field: 'company', operator: 'equals', value: 'Acme, Inc,  LLC' },
    ]
    const params = { column_filters: JSON.stringify(rules) }
    expect(
      readColumnFilters(stateToParams(paramsToState(params)).column_filters),
    ).toEqual(rules)
  })
  it('rejects malformed saved conditions instead of broadening the board', () => {
    expect(() => readColumnFilters('not json')).toThrow()
    expect(() =>
      readColumnFilters([{ field: 'company', operator: 'equals', value: 2 }]),
    ).toThrow()
  })
  it('labels empty conditions without inventing a value', () => {
    expect(
      columnFilterLabel({ field: 'notes', operator: 'is_empty' }, [
        { key: 'notes', label: 'Notes', kind: 'text', operators: ['is_empty'] },
      ]),
    ).toBe('Notes is empty')
  })
})

describe('picked conditions', () => {
  it('reads place picks as a person names them', () => {
    expect(placeLabel('remote')).toBe('Remote')
    expect(placeLabel('US')).toBe('United States')
    expect(placeLabel('US/CA')).toBe('CA, United States')
    expect(placeLabel('US/CA/San Francisco')).toBe('San Francisco, CA')
    expect(placeLabel('GB//London')).toBe('London, United Kingdom')
    expect(placeLabel('US/NY/A/B')).toBe('A/B, NY')
  })
  it('keeps one list condition per field and operator, dropped when empty', () => {
    const typed = { field: 'title', operator: 'contains', value: 'engineer' }
    let rules = withPicks([typed], 'place', 'any_of', ['US/CA', 'remote'])
    rules = withPicks(rules, 'place', 'none_of', ['GB'])
    rules = withPicks(rules, 'place', 'any_of', ['US'])
    expect(rules).toEqual([
      typed,
      { field: 'place', operator: 'none_of', value: '["GB"]' },
      { field: 'place', operator: 'any_of', value: '["US"]' },
    ])
    expect(listValues(rules[2])).toEqual(['US'])
    expect(withPicks(rules, 'place', 'none_of', [])).toHaveLength(2)
  })
  it('labels a pick condition by its picks, not its JSON', () => {
    expect(
      columnFilterLabel(
        { field: 'place', operator: 'none_of', value: '["US/CA","remote"]' },
        [],
      ),
    ).toBe('Not in CA, United States or Remote')
    expect(
      columnFilterLabel(
        { field: 'company', operator: 'any_of', value: '["Acme","Globex"]' },
        [
          {
            key: 'company',
            label: 'Company',
            kind: 'text',
            operators: ['any_of'],
          },
        ],
      ),
    ).toBe('Company is any of Acme or Globex')
  })
})
