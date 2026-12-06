// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { domTest } from '@/tests/dom'
import type { LedgerRow, SpendCap } from '../lib/api/spend'
import { SpendPanel } from './spend-panel'

const row: LedgerRow = {
  calls: 0,
  ledger_rows: 0,
  priced_calls: 0,
  unpriced_calls: 0,
  unknown_model_calls: 0,
  cost_usd: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
  total_tokens: 0,
  cached_tokens: 0,
  cache_write_tokens: 0,
  cache_write_unknown_calls: 0,
  batched_calls: 0,
  models: 0,
  first_call: null,
  last_call: null,
}

// The shape GET /admin/overview serves under spend.spend_cap (job-scripts
// src/api/budget/cap.py SpendCap).
function spend(cap: Partial<SpendCap>) {
  return {
    days: 7,
    computed_at: new Date().toISOString(),
    totals: row,
    by_day: [],
    spend_cap: {
      enabled: true,
      spent_usd: 12,
      reserved_usd: 0,
      cap_usd: 20,
      headroom_usd: 8,
      used_fraction: 0.6,
      projected_usd: null,
      projected_exceeds: false,
      scope: '',
      excludes: '',
      shared_key_possible: false,
      shared_key_note: '',
      ...cap,
    },
  }
}

describe('the spend panel', () => {
  const dom = domTest()

  it('shows what running batches hold apart from what was spent', async () => {
    await dom.render(
      <SpendPanel spend={spend({ reserved_usd: 9 })} failed={false} />,
    )
    expect(dom.text()).toContain('$12.00 spent and $9.00 held of $20.00')
    expect(dom.text()).toContain('Batches still running hold $9.00')
  })

  it('fills the meter with what is spent and what is held together', async () => {
    await dom.render(
      <SpendPanel spend={spend({ reserved_usd: 9 })} failed={false} />,
    )
    const meter = document.querySelector('[role="meter"]')
    expect(meter?.getAttribute('aria-valuenow')).toBe('21')
  })

  it('says nothing of held spend when no batch holds any', async () => {
    await dom.render(<SpendPanel spend={spend({})} failed={false} />)
    expect(dom.text()).toContain('$12.00 of $20.00')
    expect(dom.text()).not.toContain('held')
  })
})
