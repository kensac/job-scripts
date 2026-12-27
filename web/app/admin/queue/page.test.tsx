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
type OnEvent = (event: unknown) => void
const feed = vi.hoisted(() => ({ onEvent: undefined as OnEvent | undefined }))
vi.mock('@/hooks/useLiveFeed', () => ({
  useLiveFeed: (...args: [string, { onEvent: OnEvent }]) => {
    feed.onEvent = args[1].onEvent
    return { data: null, state: 'idle', gaps: 0 }
  },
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

describe('queue live events', () => {
  const dom = domTest()
  const task = {
    attempts: 1,
    progress: null,
    error: null,
    created_at: null,
    started_at: null,
    finished_at: null,
  }
  // What api.events.task_event sends: no worker.
  const event = (fields: Record<string, unknown>) => ({
    type: 'task',
    task: { ...task, status: 'running', source: null, ...fields },
  })

  const rows = () => document.querySelector('tbody')?.textContent ?? ''
  const open = async (query: string) => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            nodes: [
              {
                ...task,
                id: '501',
                kind: 'ingest',
                worker: 'host-a',
                status: 'pending',
                payload: { user_id: 7 },
              },
            ],
            page_info: { end_cursor: null, has_next_page: false },
            summary,
            names: [],
          }),
        }),
      ),
    )
    navigation.query = query
    await dom.render(<QueuePage />)
    expect(rows()).toContain('501')
  }
  // Events landing before the page renders again, as a burst does.
  const receive = (...events: Array<Record<string, unknown>>) =>
    act(async () => events.forEach((fields) => feed.onEvent?.(event(fields))))

  it('applies every event of a burst', async () => {
    await open('')
    await receive(
      { id: '502', kind: 'ingest', user_id: 7 },
      { id: '503', kind: 'ingest', user_id: 7 },
    )
    expect(rows()).toContain('502')
    expect(rows()).toContain('503')
  })

  it('leaves out a task of a person the user filter excludes', async () => {
    await open('user=7')
    await receive({ id: '502', kind: 'ingest', user_id: 9 })
    expect(rows()).not.toContain('502')
    await receive({ id: '503', kind: 'ingest', user_id: 7 })
    expect(rows()).toContain('503')
  })

  it('keeps the worker of a loaded task, and its row under a worker filter', async () => {
    await open('worker=host-a')
    await receive({ id: '501', kind: 'ingest', user_id: 7 })
    expect(rows()).toContain('501')
    expect(rows()).toContain('running')
    expect(rows()).toContain('host-a')
  })
})
