import { afterEach, describe, expect, it } from 'vitest'
import { formatDate, formatPostedDate } from './date'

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

describe('formatPostedDate', () => {
  afterEach(() => {
    process.env.TZ = originalTz
  })

  it("shows a posting moment on the viewer's day", () => {
    process.env.TZ = 'America/New_York'
    expect(formatPostedDate('2026-12-15T03:03:52+00:00')).toBe('Dec 14, 2026')
    process.env.TZ = 'Asia/Kolkata'
    expect(formatPostedDate('2026-12-15T03:03:52+00:00')).toBe('Dec 15, 2026')
  })

  it('keeps a day the board gave as that day everywhere', () => {
    process.env.TZ = 'America/New_York'
    expect(formatPostedDate('2026-12-15T00:00:00+00:00')).toBe('Dec 15, 2026')
    expect(formatPostedDate('2026-12-15')).toBe('Dec 15, 2026')
    process.env.TZ = 'Asia/Kolkata'
    expect(formatPostedDate('2026-12-15T00:00:00Z')).toBe('Dec 15, 2026')
  })

  it('returns text it cannot read unchanged', () => {
    expect(formatPostedDate('soon')).toBe('soon')
  })
})
