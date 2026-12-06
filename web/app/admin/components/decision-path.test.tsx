// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { DecisionPath } from './decision-path'
import type { PostingPath } from '../lib/decision-path'

vi.mock('next/navigation', () => ({ usePathname: () => '/admin' }))

const path: PostingPath = {
  job_id: 1,
  url: 'https://example.com/1',
  title: 'Store Associate',
  source: 'wd_shop',
  steps: [
    {
      stage: 'verification',
      outcome: 'passed',
      label: 'Open',
      detail:
        'no closure signals; copied from a twin posting (https://example.com/0)',
      basis: 'recorded',
      at: '2026-10-08T12:00:00Z',
      check: 'closed',
      prompt_hash: null,
      filter_id: null,
    },
  ],
  consumers: [
    {
      kind: 'managed_board',
      id: 2,
      name: 'Tech New Grad',
      owner: null,
      included: false,
      summary: 'Not read: boards and filters do not keep these',
      steps: [
        {
          stage: 'volume',
          outcome: 'skipped',
          label: 'Not read: boards and filters do not keep these',
          detail: 'wd_shop: 0 of 812 postings kept in 90 days',
          basis: 'evaluated_now',
          at: null,
          check: null,
          prompt_hash: null,
          filter_id: null,
        },
      ],
    },
    {
      kind: 'filter',
      id: 10,
      name: 'pay bar',
      owner: null,
      included: true,
      summary: 'On it',
      steps: [
        {
          stage: 'verdict',
          outcome: 'passed',
          label: 'Kept',
          detail: 'judged by its own run',
          basis: 'recorded',
          at: null,
          check: 'custom',
          prompt_hash: 'abc',
          filter_id: 10,
        },
      ],
    },
  ],
}

describe('decision path', () => {
  const dom = domTest()

  it('shows every stage with its outcome, origin and whether it was recorded', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(path)))
    await dom.render(<DecisionPath endpoint="/path" />)
    const text = dom.text()
    expect(text).toContain('copied from a twin posting (https://example.com/0)')
    expect(text).toContain('Tech New Grad')
    expect(text).toContain('wd_shop: 0 of 812 postings kept in 90 days')
    expect(text).toContain('checked now')
    expect(text).toContain('recorded')
    expect(text).toContain('On it')
  })

  it('hands each step and its board or filter to the actions renderer', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(path)))
    const actions = vi.fn((step, consumer) =>
      step.filter_id !== null ? (
        <button>{`why ${consumer?.name}`}</button>
      ) : null,
    )
    await dom.render(<DecisionPath endpoint="/path" actions={actions} />)
    expect(dom.text()).toContain('why pay bar')
    expect(actions).toHaveBeenCalledWith(path.steps[0], null, path)
  })

  it('shows a fresher reason in place of the recorded one', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(path)))
    await dom.render(
      <DecisionPath
        endpoint="/path"
        override={(step) =>
          step.check === 'closed' ? 'the page says hiring' : undefined
        }
      />,
    )
    expect(dom.text()).toContain('the page says hiring')
    expect(dom.text()).not.toContain('copied from a twin posting')
  })

  it('offers a retry when the path cannot be read', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 500 }))
      .mockResolvedValueOnce(Response.json(path))
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<DecisionPath endpoint="/path" />)
    expect(dom.text()).toContain('Could not load how this posting got here')
    await dom.click('Retry')
    expect(dom.text()).toContain('Tech New Grad')
  })
})
