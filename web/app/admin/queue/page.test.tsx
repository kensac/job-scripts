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
const feed = vi.hoisted(() => ({ data: null as unknown }))
vi.mock('@/hooks/useLiveFeed', () => ({
  useLiveFeed: () => ({ data: feed.data, state: 'idle', gaps: 0 }),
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

describe('queue live task events', () => {
  const dom = domTest()
  // What the API's task event carries: no worker (api.events).
  const taskEvent = (id: number, userId: number | null) => ({
    type: 'task',
    task: {
      id,
      kind: 'ingest',
      status: 'running',
      attempts: 1,
      progress: { done: 3, total: 17 },
      error: null,
      source: null,
      user_id: userId,
      created_at: '2026-12-13T10:00:00Z',
      started_at: '2026-12-13T10:05:00Z',
      finished_at: null,
    },
  })
  const loaded = {
    id: 41,
    kind: 'ingest',
    worker: 'worker-a',
    payload: { user_id: 7 },
    status: 'running',
    attempts: 1,
    progress: null,
    error: null,
    created_at: '2026-12-13T10:00:00Z',
    started_at: '2026-12-13T10:05:00Z',
    finished_at: null,
  }
  const deliver = async (query: string, event: unknown) => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            nodes: [loaded],
            page_info: { end_cursor: null, has_next_page: false },
            summary,
            names: [],
          }),
        }),
      ),
    )
    feed.data = null
    navigation.query = query
    await dom.render(<QueuePage />)
    feed.data = event
    await dom.render(<QueuePage />)
    feed.data = null
  }
  const row = (id: number) =>
    document.querySelector(`input[aria-label="Select task ${id}"]`)
  const workerCells = () =>
    Array.from(document.querySelectorAll('td')).filter(
      (td) => td.textContent === 'worker-a',
    )

  it('keeps a loaded row and its worker under a worker filter', async () => {
    await deliver('worker=worker-a', taskEvent(41, 7))
    expect(row(41)).not.toBeNull()
    expect(workerCells()).toHaveLength(1)
    expect(dom.text()).toContain('3/17')
  })

  it('lists only the selected users under a user filter', async () => {
    await deliver('user=7', taskEvent(42, 8))
    expect(row(42)).toBeNull()
    await deliver('user=7', taskEvent(43, 7))
    expect(row(43)).not.toBeNull()
  })
})
