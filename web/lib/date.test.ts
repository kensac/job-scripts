import { afterEach, describe, expect, it } from 'vitest'
import { formatDate } from './date'

const originalTz = process.env.TZ

describe('formatDate', () => {
  afterEach(() => {
    process.env.TZ = originalTz
  })

  it('keeps the calendar day of a date-only string west of UTC', () => {
    process.env.TZ = 'America/New_York'
    expect(formatDate('2025-07-27')).toBe('Jul 27, 2025')
    expect(formatDate('2025-07-01', 'monthYear')).toBe('Jul 2025')
  })
})
