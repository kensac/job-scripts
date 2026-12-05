import { describe, expect, it } from 'vitest'
import { errorMessage, fmtDateTime } from './format'

describe('fmtDateTime', () => {
  it('leaves the year out for this year', () => {
    const now = new Date()
    expect(fmtDateTime(now.toISOString())).not.toContain(
      String(now.getFullYear()),
    )
  })

  it('shows the year for an earlier year', () => {
    expect(fmtDateTime('2020-07-06T12:00:00Z')).toContain('2020')
  })
})

describe('errorMessage', () => {
  it('reads both error shapes the routes send', () => {
    expect(errorMessage({ error: 'id and action required' })).toBe(
      'id and action required',
    )
    expect(
      errorMessage({ error: { code: 'INVALID_VALUE', message: 'too big' } }),
    ).toBe('too big')
  })

  it('has nothing for a body without a sentence', () => {
    expect(errorMessage(null)).toBeUndefined()
    expect(errorMessage({ error: { code: 'NOT_DEPLOYED' } })).toBeUndefined()
  })
})
