// @vitest-environment jsdom
import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import QueuePage from './page'
import { BASE_PATH } from '@/lib/base-path'

const navigation = vi.hoisted(() => ({
  query: '',
  push: vi.fn(),
  replace: vi.fn(),
}))
// One params object per query, as Next gives: a fresh one each render would
// re-run every effect keyed on it, forever.
const params = new Map<string, URLSearchParams>()
vi.mock('next/navigation', () => ({
  useSearchParams: () => {
    if (!params.has(navigation.query)) {
      params.set(navigation.query, new URLSearchParams(navigation.query))
    }
    return params.get(navigation.query)
  },
  usePathname: () => '/admin/queue',
  useRouter: () => ({ push: navigation.push, replace: navigation.replace }),
}))
vi.mock('@/hooks/useCentrifugo', () => ({
  useCentrifugoSubscription: () => ({ data: null, state: 'idle', gaps: 0 }),
}))
vi.mock('../ui/views', () => ({ ViewBar: () => null }))

const summary = [
  { kind: 'ingest', status: 'failed', count: 3 },
  { kind: 'ingest', status: 'done', count: 9 },
]

/** Where the page asked to go last: each call builds a whole URL. */
const lastUrl = () => {
  const calls = [
    ...navigation.replace.mock.calls,
    ...navigation.push.mock.calls,
  ]
  const order = [
    ...navigation.replace.mock.invocationCallOrder,
    ...navigation.push.mock.invocationCallOrder,
  ]
  return calls[order.indexOf(Math.max(...order))][0] as string
}

describe('queue summary drill-down', () => {
  const dom = domTest()
  const clickTitle = async (title: string) => {
    const button = document.querySelector<HTMLButtonElement>(
      `button[title="${title}"]`,
    )
    if (!button) throw new Error(`Missing button: ${title}`)
    await act(async () => button.click())
  }

  it('opens the tasks tab filtered to the clicked kind and status', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            nodes: [],
            page_info: { end_cursor: null, has_next_page: false },
            summary,
            names: [],
          }),
        }),
      ),
    )
    navigation.query = 'tab=summary'
    await dom.render(<QueuePage />)
    await clickTitle('Show Failed ingest tasks')
    const url = new URL(lastUrl(), 'http://x')
    expect(url.searchParams.get('kind')).toBe('ingest')
    expect(url.searchParams.get('status')).toBe('failed')
    expect(url.searchParams.get('tab')).toBeNull()
  })

  it('a status total clears the kind filter', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            nodes: [],
            page_info: { end_cursor: null, has_next_page: false },
            summary,
            names: [],
          }),
        }),
      ),
    )
    navigation.query = 'kind=ingest'
    await dom.render(<QueuePage />)
    await clickTitle('Show Failed tasks')
    const url = new URL(lastUrl(), 'http://x')
    expect(url.searchParams.get('kind')).toBeNull()
    expect(url.searchParams.get('status')).toBe('failed')
  })

  it('opens on unfinished and failed tasks, and status=all asks for every status', async () => {
    const fetchMock = vi.fn<(url: string) => Promise<unknown>>(() =>
      Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ rows: [], summary, names: [] }),
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const taskStatus = () => {
      const call = fetchMock.mock.calls
        .map(([u]) => String(u))
        .filter((u) => u.startsWith(`${BASE_PATH}/admin/api/tasks?`))
        .at(-1)
      return new URL(call!, 'http://x').searchParams.get('status')
    }

    navigation.query = ''
    await dom.render(<QueuePage />)
    expect(taskStatus()).toBe('pending,waiting,running,awaiting_batch,failed')

    navigation.query = 'status=all'
    await dom.render(<QueuePage />)
    expect(taskStatus()).toBeNull()
  })
})
