import { describeBatch, modelEfforts } from './model-info'
import { describe, expect, it } from 'vitest'

describe('model capability presentation', () => {
  it('does not confuse a vendor discount with an implemented transport', () => {
    expect(
      describeBatch({
        vendor_batch_supported: true,
        batch_available: false,
        batch_discount: 0.5,
        batch_unavailable_reason: 'Transport not implemented',
      }),
    ).toEqual({
      label: 'batch not connected',
      detail: 'Transport not implemented. Vendor discount: 50%.',
    })
  })
  it('does not infer no batch endpoint from a missing discount', () => {
    expect(describeBatch({ batch_discount: null }).label).toBe(
      'batch unverified',
    )
  })
  it('uses the actual model discount, not a global half-price assumption', () => {
    expect(
      describeBatch({
        vendor_batch_supported: true,
        batch_available: true,
        batch_discount: 0.8,
      }).label,
    ).toBe('batch 20% off')
  })
  it('keeps an explicitly empty effort set empty', () => {
    expect(modelEfforts([], ['low', 'high'])).toEqual([])
    expect(modelEfforts(undefined, ['low', 'high'])).toEqual(['low', 'high'])
  })
})
