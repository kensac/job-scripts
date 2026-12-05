// @vitest-environment jsdom
import { beforeEach, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import LocationsPage from './page'

const navigation = vi.hoisted(() => ({ query: '' }))
vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(navigation.query),
  usePathname: () => '/admin/locations',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}))
vi.mock('../ui/views', () => ({ ViewBar: () => null }))

const dom = domTest()

function page(nodes: unknown[]) {
  return Response.json({
    nodes,
    page_info: { end_cursor: null, has_next_page: false },
    total_count: nodes.length,
    total_all: 185472,
    unplaced_count: 1347,
    unplaced_open_postings: 5040,
  })
}

const hybrid = {
  text: 'Hybrid',
  country: null,
  region: null,
  city: null,
  remote: false,
  places: [],
  model: 'gpt-5-nano',
  classified_at: '2026-09-05T05:37:41Z',
  open_postings: 1808,
}

beforeEach(() => {
  navigation.query = ''
})

it('opens on the unplaced worklist and sizes it in strings and postings', async () => {
  const fetcher = vi.fn<(url: string) => Promise<Response>>(async () =>
    page([hybrid]),
  )
  vi.stubGlobal('fetch', fetcher)
  await dom.render(<LocationsPage />)
  const url = new URL(String(fetcher.mock.calls[0]![0]), 'http://x')
  expect(url.searchParams.get('unplaced')).toBe('true')
  expect(dom.text()).toContain('1,347 strings match no location criterion')
  expect(dom.text()).toContain('5,040 open postings')
  expect(dom.text()).toContain('1,808')
  expect(dom.text()).toContain('could not place')
})

it('reads every string on the second view', async () => {
  navigation.query = 'view=all'
  const fetcher = vi.fn<(url: string) => Promise<Response>>(async () =>
    page([]),
  )
  vi.stubGlobal('fetch', fetcher)
  await dom.render(<LocationsPage />)
  const url = new URL(String(fetcher.mock.calls[0]![0]), 'http://x')
  expect(url.searchParams.has('unplaced')).toBe(false)
})
