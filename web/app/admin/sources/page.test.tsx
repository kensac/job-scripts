// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import AdminSourcesPage from './page'

const navigation = vi.hoisted(() => ({ query: '' }))
vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(navigation.query),
  usePathname: () => '/admin/sources',
  useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('../ui/live', () => ({ useAdminLive: () => ({ live: false }) }))
vi.mock('../ui/views', () => ({ ViewBar: () => null }))
vi.mock('./requests-tab', () => ({ RequestsTab: () => null }))
vi.mock('./pulls-tab', () => ({ PullsTab: () => null }))
vi.mock('./hosts-tab', () => ({ HostsTab: () => null }))
vi.mock('../components/source-analytics', () => ({
  SourceAnalyticsTab: () => null,
}))

describe('admin sources ledger read', () => {
  const dom = domTest()
  beforeEach(() => {
    navigation.query = ''
  })
  const fetcher = vi.fn((url: string) =>
    Promise.resolve({
      ok: true,
      status: 200,
      json: async () =>
        url.includes('admin-sources')
          ? { sources: [], adminShape: true, groups: [] }
          : { requests: [], requests_total: 0 },
    }),
  )
  const ledgerReads = () =>
    fetcher.mock.calls.filter(([url]) => url.includes('admin-sources')).length

  it.each(['requests', 'pulls', 'hosts', 'analytics'])(
    'does not read the ledger under the %s tab',
    async (tab) => {
      fetcher.mockClear()
      vi.stubGlobal('fetch', fetcher)
      navigation.query = `tab=${tab}`
      await dom.render(<AdminSourcesPage />)
      expect(ledgerReads()).toBe(0)
    },
  )

  it('reads the ledger once under the Sources tab', async () => {
    fetcher.mockClear()
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<AdminSourcesPage />)
    expect(ledgerReads()).toBe(1)
  })
})
