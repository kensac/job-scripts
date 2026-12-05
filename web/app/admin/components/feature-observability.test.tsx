// @vitest-environment jsdom
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { ConfigHistory } from './config-history'
import { GateReportView, ReviewGateReport } from './review-gate-report'
import type { GateReport } from '../lib/review-decisions'
import { BASE_PATH } from '@/lib/base-path'

vi.mock('next/navigation', () => ({ usePathname: () => '/admin' }))

const report: GateReport = {
  generated_at: '2026-09-17T12:00:00Z',
  window_start: '2026-09-10T12:00:00Z',
  window_end: '2026-09-17T12:00:00Z',
  days: 7,
  population: 'Review decisions, not provider calls.',
  coverage: 'Earlier task-only history is unavailable.',
  first_recorded_at: null,
  filters: {},
  filterable: [],
  rows: [
    {
      stage: 'title',
      mode: 'shadow',
      action: 'review',
      decisions: 3,
      distinct_jobs: 2,
      recorded_outcomes: 2,
      unpriced_outcomes: 1,
      without_recorded_outcome: 1,
      known_cost_usd: 0.04,
      actual_cost_usd: null,
      agreed_reject: 1,
      false_reject: 1,
      unresolved: 0,
    },
  ],
  avoided_cost: {
    estimated_avoided_cost_usd: null,
    estimated_decisions: 0,
    unestimated_decisions: 7,
    reference_outcomes: 0,
    basis: 'Not billed savings or a controlled counterfactual.',
  },
  actual_cost_basis:
    'Stored costs of linked outcomes, not the provider invoice.',
}

describe('feature observability surfaces', () => {
  const dom = domTest()
  const scroll = Object.getOwnPropertyDescriptor(
    HTMLElement.prototype,
    'scrollIntoView',
  )
  beforeAll(() =>
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
      configurable: true,
      value: vi.fn(),
    }),
  )
  afterAll(() => {
    if (scroll)
      Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', scroll)
    else Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
  })

  it('keeps unknown avoided cost and partial paid cost distinct from zero savings', async () => {
    await dom.render(<GateReportView data={report} />)
    expect(dom.text()).toContain('Estimated avoided review cost: Unavailable')
    expect(dom.text()).toContain('$0.0400 known; 1 unpriced')
    expect(dom.text()).toContain('Incomplete')
    expect(dom.text()).toContain('1 keep conflicts')
    expect(dom.text()).toContain('7 without an estimate')
    expect(dom.text()).not.toContain('$0.00 saved')
  })

  it('reports failed reporting rather than an empty or zero-cost funnel', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(null, { status: 500 })),
    )
    await dom.render(<ReviewGateReport days={7} revision={0} />)
    expect(dom.text()).toContain('reporting is unavailable')
    expect(dom.text()).not.toContain('No durable review decisions')
  })

  it('uses stable personal filter scope', async () => {
    const fetcher = vi.fn(async (url: string) =>
      Response.json(
        url.includes('filter-scopes')
          ? {
              scopes: [
                {
                  kind: 'personal_filter',
                  id: 4,
                  name: 'My filter',
                  user_id: 2,
                  prompt_hash: 'current',
                  active: true,
                  revision: null,
                },
              ],
              filters: {},
              filterable: ['user'],
            }
          : { ...report, filters: { user: ['2'], filter_id: ['4'] } },
      ),
    )
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<ReviewGateReport days={7} revision={0} />)
    await dom.click('All boards and filters')
    await dom.click('My filter (user 2)')
    expect(fetcher).toHaveBeenCalledWith(
      `${BASE_PATH}/admin/api/review-gates/report?days=7&user=2&filter_id=4`,
      expect.anything(),
    )
  })

  it('distinguishes an absent old setting from an explicit null and loads older history', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({
          items: [
            {
              id: 10,
              key: 'example',
              old_value: null,
              old_value_present: false,
              new_value: false,
              actor_user_id: 3,
              created_at: '2026-09-17T12:00:00Z',
            },
          ],
          next_before_id: 10,
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          items: [
            {
              id: 9,
              key: 'example',
              old_value: null,
              old_value_present: true,
              new_value: true,
              actor_user_id: 3,
              created_at: '2026-09-17T11:00:00Z',
            },
          ],
          next_before_id: null,
        }),
      )
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<ConfigHistory revision={0} />)
    expect(dom.text()).toContain('No stored value')
    expect(dom.text()).toContain('User 3')
    await dom.click('Older changes')
    expect(fetcher.mock.calls[1][0]).toContain('before_id=10')
    expect(dom.text()).not.toContain('No stored value')
    expect(dom.text()).toContain('null')
  })
})
