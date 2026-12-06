import { describe, expect, it } from 'vitest'
import { postingState } from './posting-state'

describe('postingState', () => {
  it('asserts closure only from the check that observed the posting', () => {
    expect(postingState({ active: false, closed_verdict: 'closed' })).toBe(
      'closed',
    )
    // The feed disagreeing does not matter: the check looked, the feed did not.
    expect(postingState({ active: true, closed_verdict: 'closed' })).toBe(
      'closed',
    )
  })

  it('says nothing about a posting the check found open', () => {
    // The 114-row case: the feed called these dead and it was wrong.
    expect(postingState({ active: false, closed_verdict: 'open' })).toBeNull()
    expect(postingState({ active: true, closed_verdict: 'open' })).toBeNull()
  })

  it('falls back to listing state only when nobody has checked', () => {
    expect(postingState({ active: false, closed_verdict: null })).toBe(
      'unlisted',
    )
    // Absent means the API predates the field, which is also "nobody looked".
    expect(postingState({ active: false })).toBe('unlisted')
  })

  it('reports nothing when the board still lists an unchecked posting', () => {
    expect(postingState({ active: true, closed_verdict: null })).toBeNull()
    expect(postingState({ active: true })).toBeNull()
    // No signal at all is not a signal.
    expect(postingState({})).toBeNull()
  })
})
