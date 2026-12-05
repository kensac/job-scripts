import { describe, expect, it } from 'vitest'
import { loadPhase } from './load-phase'

describe('loadPhase', () => {
  // The regression this exists for. Both pages asked "is data null?" first,
  // so a failed fetch with no data resolved to loading and shimmered
  // forever, and the error branch below the early return was unreachable.
  it('reports a failure that produced no data as an error, not loading', () => {
    expect(loadPhase({ failed: true, data: null })).toBe('error')
    expect(loadPhase({ failed: true, data: undefined })).toBe('error')
  })

  it('reports a failed refresh over stale data as an error', () => {
    expect(loadPhase({ failed: true, data: { rows: [1] } })).toBe('error')
  })

  // The other half: a failure must never reach an empty state, because
  // "you have no filters" and "we could not load your filters" are opposite
  // claims and one of them invites the user to rebuild what they have.
  it('never reports a failure as empty, even when the data looks empty', () => {
    expect(loadPhase({ failed: true, data: [], isEmpty: true })).toBe('error')
  })

  it('reports loading only while nothing has arrived and nothing failed', () => {
    expect(loadPhase({ failed: false, data: null })).toBe('loading')
  })

  it('separates a genuine empty result from a loaded one', () => {
    expect(loadPhase({ failed: false, data: [], isEmpty: true })).toBe('empty')
    expect(loadPhase({ failed: false, data: [1], isEmpty: false })).toBe(
      'loaded',
    )
  })

  it('treats an absent isEmpty as loaded rather than guessing', () => {
    expect(loadPhase({ failed: false, data: {} })).toBe('loaded')
  })
})
