import { describe, expect, it } from 'vitest'
import {
  appliedStatus,
  notForMeStatus,
  payLabel,
  shareLabel,
  topShareLabel,
} from './rank'

describe('topShareLabel', () => {
  it('states the share of the pool above the posting, one decimal', () => {
    expect(topShareLabel(0.95)).toBe('top 5.0%')
    expect(topShareLabel(0.876)).toBe('top 12.4%')
  })

  it('never says top 0%', () => {
    expect(topShareLabel(1)).toBe('top 0.1%')
    expect(topShareLabel(0.9999)).toBe('top 0.1%')
  })
})

describe('shareLabel', () => {
  it('drops a decimal that carries nothing', () => {
    expect(shareLabel(0.1)).toBe('10%')
    expect(shareLabel(0.425)).toBe('42.5%')
  })
})

describe('payLabel', () => {
  it('is empty without pay, and yearly in dollars when unstated', () => {
    expect(payLabel(null)).toBe('')
    expect(
      payLabel({ min: 120000, max: 150000, period: 'year', currency: null }),
    ).toBe('$120k–$150k/yr')
    expect(
      payLabel({ min: null, max: null, period: 'once', currency: 'USD' }),
    ).toBe('')
  })
})

describe('appliedStatus', () => {
  it('is the first status the board serves, and nothing without a list', () => {
    expect(appliedStatus(['Application Submitted', 'Follow-up'])).toBe(
      'Application Submitted',
    )
    expect(appliedStatus(null)).toBeNull()
    expect(appliedStatus([])).toBeNull()
  })
})

describe('notForMeStatus', () => {
  it('is the served Not For Me status, and nothing when it is not served', () => {
    expect(
      notForMeStatus([
        'Application Submitted',
        'No Longer Interested',
        'Not For Me',
      ]),
    ).toBe('Not For Me')
    expect(
      notForMeStatus(['Application Submitted', 'No Longer Interested']),
    ).toBeNull()
    expect(notForMeStatus(null)).toBeNull()
  })
})
