// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { getUsage } from '@/lib/jobs/tracker/client'
import type { UsageInfo } from '@/lib/jobs/tracker/types'
import { UsageLimits, UsageSpend, useUsage } from './usage-section'

function UsageSection() {
  const usage = useUsage()
  return (
    <>
      <UsageLimits {...usage} />
      <UsageSpend usage={usage.usage} />
    </>
  )
}

vi.mock('@/lib/jobs/tracker/client', () => ({
  getUsage: vi.fn(),
}))

const baseUsage: UsageInfo = {
  owner_key: true,
  has_byo_key: false,
  weekly_token_budget: null,
  spent_this_week: 0,
  key_source: 'owner',
  owner_key_models: [],
  limits: { enabled_filters: 1, max_age_days: 30 },
  spend_by_day: [],
  spend_by_purpose: [],
}

const dom = domTest()

it('shows the known cache-write subtotal beside mixed unknown records', async () => {
  vi.mocked(getUsage).mockResolvedValue({
    ...baseUsage,
    spend_by_purpose: [
      {
        purpose: 'filter',
        model: 'gpt-5.6-luna',
        tokens: 100,
        calls: 2,
        cost_usd: 0.01,
        cached_tokens: 4,
        cache_write_tokens: 7,
        cache_write_unknown_calls: 1,
        unpriced_calls: 0,
      },
    ],
  })

  await dom.render(<UsageSection />)
  expect(dom.text()).toContain('7 tokens')
  expect(dom.text()).toContain('1 records unknown')
  expect(dom.text()).toContain(
    'historical premium-model costs may be understated',
  )
})

it('keeps cache-write coverage visibly absent when no record knows it', async () => {
  vi.mocked(getUsage).mockResolvedValue({
    ...baseUsage,
    spend_by_purpose: [
      {
        purpose: 'filter',
        model: 'gpt-5.6-luna',
        tokens: 100,
        calls: 1,
        cost_usd: 0.01,
        cached_tokens: 0,
        cache_write_tokens: null,
        cache_write_unknown_calls: 1,
        unpriced_calls: 0,
      },
    ],
  })

  await dom.render(<UsageSection />)
  expect(dom.text()).toContain('1 unknown')
  expect(dom.text()).toContain(
    'historical premium-model costs may be understated',
  )
})

it('says a failed read failed, once, with a retry', async () => {
  vi.mocked(getUsage).mockRejectedValue(new Error('down'))
  await dom.render(<UsageSection />)
  expect(dom.text()).toContain('Could not load your usage.')
  expect(dom.text()).toContain('Try again')
})
