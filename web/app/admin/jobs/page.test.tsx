// @vitest-environment jsdom
import { act } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import JobsPage from './page'

const navigation = vi.hoisted(() => ({ query: '' }))
vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(navigation.query),
  usePathname: () => '/admin/jobs',
  useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('../ui/live', () => ({ useAdminLive: () => ({ live: false }) }))
vi.mock('../ui/views', () => ({ ViewBar: () => null }))
vi.mock('../components/job-drawer', () => ({ JobDrawer: () => null }))

describe('admin job filters', () => {
  const dom = domTest()
  beforeEach(() => {
    navigation.query = ''
  })
  const result = (data: unknown, ok = true) =>
    Promise.resolve({ ok, status: ok ? 200 : 503, json: async () => data })

  it('restores every deep-linked filter and sort before requesting jobs', async () => {
    navigation.query =
      'verdict=passed&config=personal&sources=Stripe,Ramp&q=engineer&sort=company,total_tokens&dir=asc,desc'
    const fetcher = vi.fn((url: string) => {
      if (url.includes('admin-sources')) return result({ names: [] })
      if (url.endsWith('/options')) return result({ contexts: [] })
      return result({
        nodes: [],
        page_info: { end_cursor: null, has_next_page: false },
        total_count: 0,
      })
    })
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<JobsPage />)
    const request = fetcher.mock.calls.find(([url]) =>
      url.includes('/api/jobs?'),
    )![0]
    const params = new URL(request, 'http://localhost').searchParams
    expect(Object.fromEntries(params)).toMatchObject({
      verdict: 'passed',
      config: 'personal',
      sources: 'Stripe,Ramp',
      q: 'engineer',
      sort: 'company,total_tokens',
      dir: 'asc,desc',
    })
    expect(dom.text()).toContain('Source: Stripe')
    expect(dom.text()).toContain('Pipeline: personal')
  })

  it('reports failed option loading, preserves selected filters, and retries', async () => {
    navigation.query = 'source=Stripe'
    let failed = true
    const fetcher = vi.fn((url: string) => {
      if (url.includes('admin-sources'))
        return result({ names: ['Ramp'] }, !failed)
      if (url.endsWith('/options')) return result({ contexts: [] })
      return result({
        nodes: [],
        page_info: { end_cursor: null, has_next_page: false },
        total_count: 0,
      })
    })
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<JobsPage />)
    expect(dom.text()).toContain('Could not load sources')
    expect(dom.text()).toContain('Source: Stripe')
    failed = false
    await dom.click('Retry filters')
    expect(dom.text()).not.toContain('Could not load sources')
    expect(dom.text()).toContain('Source: Stripe')
    const remove = document.querySelector<HTMLButtonElement>(
      '[aria-label="Remove filter: Source: Stripe"]',
    )!
    await act(async () => remove.click())
    const requests = fetcher.mock.calls.filter(([url]) =>
      url.includes('/api/jobs?'),
    )
    expect(
      new URL(requests.at(-1)![0], 'http://localhost').searchParams.has(
        'sources',
      ),
    ).toBe(false)
  })
})
