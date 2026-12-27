// @vitest-environment jsdom
import { act } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import AdminSourcesPage from './page'

const navigation = vi.hoisted(() => ({ query: '' }))
vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(navigation.query),
  usePathname: () => '/admin/sources',
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}))
type OnEvent = (event: unknown) => void
const feed = vi.hoisted(() => ({ onEvent: undefined as OnEvent | undefined }))
vi.mock('@/hooks/useLiveFeed', () => ({
  useLiveFeed: (...args: [string, { onEvent: OnEvent }]) => {
    feed.onEvent = args[1].onEvent
    return { data: null, state: 'live', gaps: 0 }
  },
}))
vi.mock('../ui/views', () => ({ ViewBar: () => null }))
vi.mock('./requests-tab', () => ({ RequestsTab: () => null }))
vi.mock('./pulls-tab', () => ({ PullsTab: () => null }))
vi.mock('../components/source-analytics', () => ({
  SourceAnalyticsTab: () => null,
}))

describe('admin sources ledger read', () => {
  const dom = domTest()
  beforeEach(() => {
    navigation.query = ''
  })
  // What a pull answers with: the task started for each board.
  const pulls = [
    { source: 'acme', task_id: 1 },
    { source: 'globex', task_id: 2 },
  ]
  const fetcher = vi.fn((url: string) =>
    Promise.resolve({
      ok: true,
      status: 200,
      json: async () =>
        url.includes('admin-sources')
          ? { sources: [], adminShape: true, groups: [], tasks: pulls }
          : { requests: [], requests_total: 0 },
    }),
  )
  const ledgerReads = () =>
    fetcher.mock.calls.filter(([url]) => url.includes('admin-sources')).length

  it.each(['requests', 'pulls', 'analytics'])(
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

  it('moves a pull bar for every event of a burst', async () => {
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<AdminSourcesPage />)
    await dom.click('Pull all now')
    const pullEvent = (id: number, status: string) => ({
      type: 'task',
      task: { id, kind: 'ingest_source', status, progress: null, error: null },
    })
    // Both land before the page renders again.
    await act(async () => {
      feed.onEvent?.(pullEvent(1, 'done'))
      feed.onEvent?.(pullEvent(2, 'failed'))
    })
    expect(dom.text()).toContain('acmedone')
    expect(dom.text()).toContain('globexfailed')
  })
})
