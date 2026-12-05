// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { domTest } from '@/tests/dom'
import type { ProviderBalances } from '../lib/api'
import { ProviderBalancesView } from './provider-balances'

const spend = {
  yesterday_usd: 1,
  last_7_days_usd: 7,
  last_30_days_usd: 30,
  month_to_date_usd: 11,
  daily_rate_usd: 1,
  item_basis: 'model',
  by_item: [{ item: 'claude-haiku-5-5', amount_usd: 30 }],
  daily: [],
}

// The shape GET /admin/spend/balance serves (job-scripts
// src/api/routers/spend.py ProviderBalances).
const data: ProviderBalances = {
  alert_usd: 5,
  alert_days: 7,
  providers: [
    {
      provider: 'openai',
      status: 'unavailable',
      reason: 'REQUEST_FAILED',
      scope: 'organization',
      fetched_at: '2026-11-12T10:00:00+00:00',
      spend: null,
      limit: null,
      headrooms: [],
    },
    {
      provider: 'anthropic',
      status: 'available',
      reason: null,
      scope: 'organization',
      fetched_at: '2026-11-12T10:00:00+00:00',
      spend,
      limit: null,
      headrooms: [
        {
          basis: 'prepaid',
          label: 'anthropic prepaid credit (derived)',
          derivation: 'configured_prepaid_minus_reported_spend',
          amount_usd: 189,
          spent_usd: 11,
          granted_usd: 200,
          granted_on: '2026-11-01',
          limit_usd: null,
          runway_days: 189,
          ends_on: '2026-11-17',
          unavailable: null,
          alert: {
            severity: 'warning',
            message:
              'anthropic prepaid credit (derived) is $189.00 and expires on 2026-11-17, in 5 days; what is not spent by then is lost.',
          },
        },
      ],
    },
  ],
}

const dom = domTest()

it('labels a balance derived and says from what', async () => {
  await dom.render(<ProviderBalancesView data={data} />)
  expect(dom.text()).toContain('Prepaid credit left (derived)$189.00')
  expect(dom.text()).toContain('entered by an admin on the config page')
  expect(dom.text()).toContain('expires on 2026-11-17')
  expect(dom.text()).toContain('claude-haiku-5-5')
})

it('shows an unreadable provider as unknown, never zero', async () => {
  await dom.render(<ProviderBalancesView data={data} />)
  expect(dom.text()).toContain('This is not a zero')
  expect(dom.text()).not.toContain('Yesterday$0.00')
})

it('names an underivable balance unknown', async () => {
  const anthropic = data.providers[1]
  await dom.render(
    <ProviderBalancesView
      data={{
        ...data,
        providers: [
          {
            ...anthropic,
            headrooms: [
              {
                ...anthropic.headrooms[0],
                amount_usd: null,
                alert: null,
                unavailable: 'GRANT_OUTSIDE_WINDOW',
              },
            ],
          },
        ],
      }}
    />,
  )
  expect(dom.text()).toContain('(derived)unknown')
})
