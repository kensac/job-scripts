// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { domTest } from '@/tests/dom'
import type { AdminSpend } from '../lib/api'
import { SpendView } from './spend-view'

const data: AdminSpend = {
  window: { days: 7, from: null, to: null },
  totals: {
    cost_usd: 1,
    calls: 2,
    unpriced_calls: 0,
    prompt_tokens: 10,
    completion_tokens: 10,
    cached_tokens: 2,
    reasoning_tokens: 1,
    cache_write_tokens: 7,
    cache_write_unknown_calls: 2,
    first_call: null,
    last_call: null,
  },
  batching: {
    batched_calls: 0,
    sync_calls: 2,
    batched_cost_usd: 0,
    sync_cost_usd: 1,
    batchable_sync_calls: 2,
    unrealized_savings_usd: 0,
    basis: 'verdict_metadata_hypothesis',
    note: 'a hypothesis',
  },
  by_check_type: [
    {
      check_type: 'custom',
      calls: 2,
      cost_usd: 1,
      prompt_tokens: 10,
      completion_tokens: 10,
      reasoning_tokens: 1,
      cached_tokens: 2,
      batched_calls: 0,
      joint_call_rows: 0,
      cache_write_tokens: 7,
      cache_write_unknown_calls: 2,
    },
  ],
  by_model: [],
  by_day: [],
  waste: {
    failed_calls: 0,
    failed_cost_usd: 0,
    superseded_verdicts: 0,
    superseded_cost_usd: 0,
  },
  interactive_contexts: [],
  by_purpose: [],
  by_reach: [],
  by_source_reach: [],
  spend_cap: {
    enabled: false,
    spent_usd: 0,
    reserved_usd: 0,
    cap_usd: 0,
    headroom_usd: null,
    used_fraction: null,
    projected_usd: null,
    projected_exceeds: false,
    scope: '',
    excludes: '',
    shared_key_possible: false,
    shared_key_note: '',
  },
  // The view never reads the old verdict-log copy.
  verdict_diagnostics: {} as AdminSpend['verdict_diagnostics'],
  ledger: {
    source: 'api_usage',
    basis: 'recorded_estimate',
    timezone: 'UTC',
    window_days: 30,
    spend_total_usd: 1,
    verdict_total_usd: 1,
    note: 'recorded estimates',
    totals: {
      calls: 2,
      ledger_rows: 2,
      priced_calls: 2,
      unpriced_calls: 0,
      unknown_model_calls: 0,
      cost_usd: 1,
      prompt_tokens: 10,
      completion_tokens: 10,
      total_tokens: 20,
      cached_tokens: 2,
      cache_write_tokens: 7,
      cache_write_unknown_calls: 1,
      batched_calls: 0,
      models: 1,
      first_call: null,
      last_call: null,
    },
    by_purpose: [],
    by_model: [],
    by_day: [],
  },
}

const dom = domTest()

it('does not confuse missing recorded costs with missing published prices', async () => {
  await dom.render(
    <SpendView
      data={{ ...data, totals: { ...data.totals, unpriced_calls: 1 } }}
    />,
  )
  expect(dom.text()).toContain('1 verdict records have no recorded cost')
  expect(dom.text()).not.toContain('with no published price')
})

it('keeps ledger and verdict cache-write coverage separate', async () => {
  await dom.render(<SpendView data={data} />)
  expect(dom.text()).toContain('1 ledger records have no cache-write')
  expect(dom.text()).toContain('2 verdict records have no')
})

it('prices verdicts per thousand over the priced ones only', async () => {
  await dom.render(
    <SpendView
      data={{
        ...data,
        totals: {
          ...data.totals,
          cost_usd: 0.05,
          calls: 1001,
          unpriced_calls: 1,
        },
      }}
    />,
  )
  expect(dom.text()).toContain('Cost per 1,000 verdicts$0.0500')
})
