import { describe, expect, it } from 'vitest'
import { oneHeaderSort } from './column-layout'

describe('oneHeaderSort', () => {
  it('keeps the first sort key and clears the rest', () => {
    const out = oneHeaderSort([
      { colId: 'company', sort: null },
      { colId: 'date_applied', sort: 'asc', sortIndex: 1 },
      { colId: 'added_at', sort: 'desc', sortIndex: 0 },
    ])
    expect(out.map((c) => c.sort)).toEqual([null, null, 'desc'])
  })

  it('leaves a layout with one sort untouched', () => {
    const state = [{ colId: 'added_at', sort: 'desc' }, { colId: 'company' }]
    expect(oneHeaderSort(state)).toEqual(state)
  })
})
