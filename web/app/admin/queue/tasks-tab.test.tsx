// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { BASE_PATH } from '@/lib/base-path'
import { TaskRow, type QueueTask } from './tasks-tab'

vi.mock('sonner', () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }),
}))

const task: QueueTask = {
  id: '41',
  kind: 'ingest_source',
  payload: null,
  status: 'done',
  attempts: 1,
  progress: null,
  error: null,
  created_at: '2026-12-13T10:00:00Z',
  started_at: '2026-12-13T10:05:00Z',
  finished_at: '2026-12-13T10:06:00Z',
}

const history = {
  nodes: [
    {
      id: 1,
      at: '2026-12-13T10:00:00Z',
      event: 'enqueued',
      worker: null,
      attempt: 0,
      detail: { dedupe_key: 'ingest:acme:1' },
    },
    {
      id: 2,
      at: '2026-12-13T10:01:00Z',
      event: 'claimed',
      worker: 'worker-a',
      attempt: 1,
      detail: null,
    },
    {
      id: 3,
      at: '2026-12-13T10:04:00Z',
      event: 'released',
      worker: 'worker-a',
      attempt: 0,
      detail: null,
    },
    {
      id: 4,
      at: '2026-12-13T10:06:00Z',
      event: 'failed',
      worker: 'worker-b',
      attempt: 1,
      detail: { error: 'board answered 500' },
    },
  ],
  page_info: { end_cursor: 'c', has_next_page: false },
  total_count: 4,
}

const nothingBelow = {
  nodes: [],
  page_info: { end_cursor: null, has_next_page: false },
  total_count: 0,
  statuses: {},
  status: null,
}

const below = {
  nodes: [
    {
      id: 42,
      kind: 'run_filter_chunk',
      status: 'running',
      attempts: 1,
      worker: 'worker-c',
      progress: { done: 3, total: 10 },
      error: null,
      created_at: '2026-12-13T10:00:00Z',
      finished_at: null,
      last_step: {
        id: 9,
        at: '2026-12-13T10:02:00Z',
        event: 'claimed',
        worker: 'worker-c',
        attempt: 1,
        detail: null,
      },
    },
    {
      id: 43,
      kind: 'run_filter_chunk',
      status: 'failed',
      attempts: 1,
      worker: null,
      progress: null,
      error: 'model answered 500',
      created_at: '2026-12-13T10:00:00Z',
      finished_at: '2026-12-13T10:03:00Z',
      last_step: null,
    },
  ],
  page_info: { end_cursor: 'c', has_next_page: false },
  total_count: 2,
  statuses: { running: 1, failed: 1, pending: 3 },
  status: 'running',
}

type Answer = { status: number; body: unknown }

/** A fetch that answers each task route with what the test gave it, and
 *  records every call. */
function api(answers: { events?: Answer; children?: Answer; post?: Answer }) {
  const fetchMock = vi.fn<
    (url: string, init?: RequestInit) => Promise<unknown>
  >((url) => {
    const path = new URL(url, 'http://x').pathname
    const answer = path.endsWith('/events')
      ? (answers.events ?? { status: 200, body: history })
      : path.endsWith('/children')
        ? (answers.children ?? { status: 200, body: nothingBelow })
        : (answers.post ?? { status: 500, body: null })
    return Promise.resolve({
      ok: answer.status < 400,
      status: answer.status,
      json: async () => answer.body,
    })
  })
  vi.stubGlobal('fetch', fetchMock)
  const calls = (suffix: string) =>
    fetchMock.mock.calls.filter(([url]) =>
      new URL(url, 'http://x').pathname.endsWith(suffix),
    )
  return { calls }
}

describe('an open task', () => {
  const dom = domTest()
  const render = (t: QueueTask) =>
    dom.render(
      <table>
        <tbody>
          <TaskRow
            t={t}
            open
            onToggleOpen={() => {}}
            selected={false}
            onToggleSelect={() => {}}
            userNames={new Map()}
          />
        </tbody>
      </table>,
    )

  it('lists every step it took, which the row itself overwrote', async () => {
    const { calls } = api({})
    await render(task)
    expect(new URL(calls('/events')[0][0], 'http://x').pathname).toBe(
      `${BASE_PATH}/admin/api/tasks/41/events`,
    )
    const steps = Array.from(document.querySelectorAll('ol li')).map(
      (li) => li.textContent,
    )
    expect(steps).toHaveLength(4)
    expect(steps[0]).toContain('key ingest:acme:1')
    expect(steps[2]).toContain('released')
    expect(steps[2]).toContain('worker-a')
    expect(steps[3]).toContain('board answered 500')
    // Nothing is below it, so it says nothing about a tree, and a done
    // task offers no retry.
    expect(dom.text()).not.toContain('Below it')
    expect(dom.text()).not.toContain('Retry')
  })

  it('shows the tasks below it, their status as one, and cancels them together', async () => {
    const { calls } = api({
      children: { status: 200, body: below },
      post: { status: 200, body: { cancelled: [41, 42] } },
    })
    await render({ ...task, status: 'waiting' })
    const text = dom.text()
    expect(text).toContain('Below it')
    expect(text).toContain('1 running · 1 failed · 3 pending')
    const rows = Array.from(document.querySelectorAll('ul li')).map(
      (li) => li.textContent,
    )
    expect(rows[0]).toContain('#42')
    expect(rows[0]).toContain('claimed')
    expect(rows[0]).toContain('3/10')
    expect(rows[1]).toContain('model answered 500')

    await dom.click('Cancel with everything below it')
    expect(calls('/cancel-tree')).toHaveLength(0)
    await dom.click('Cancel it and every live task below it?')
    const [url, init] = calls('/cancel-tree')[0]
    expect(new URL(url, 'http://x').pathname).toBe(
      `${BASE_PATH}/admin/api/tasks/41/cancel-tree`,
    )
    expect(init?.method).toBe('POST')
    // Read again, so the tree shows what the cancel did.
    expect(calls('/children')).toHaveLength(2)
  })

  it('says when the tasks below it could not be read', async () => {
    api({
      children: {
        status: 502,
        body: { error: { code: 'X', message: 'the API timed out' } },
      },
    })
    await render(task)
    expect(dom.text()).toContain(
      'Could not read the tasks below this one: the API timed out',
    )
  })

  it('retries an ended task as a new one and rereads its history', async () => {
    const { calls } = api({
      post: { status: 201, body: { task_id: 52, retry_of: 41 } },
    })
    await render({ ...task, status: 'failed', retryable: true })
    expect(calls('/events')).toHaveLength(1)

    await dom.click('Retry as a new task')
    const [url, init] = calls('/retry')[0]
    expect(new URL(url, 'http://x').pathname).toBe(
      `${BASE_PATH}/admin/api/tasks/41/retry`,
    )
    expect(init?.method).toBe('POST')
    expect(dom.text()).toContain('Retried as #52')
    // The retry is a step of this task that its row does not show.
    expect(calls('/events')).toHaveLength(2)
  })

  it('keeps a refused retry on screen in the words of the API', async () => {
    api({
      post: {
        status: 409,
        body: {
          error: { code: 'ALREADY_RETRIED', message: 'it was retried already' },
        },
      },
    })
    await render({ ...task, status: 'cancelled', retryable: true })
    await dom.click('Retry as a new task')
    expect(dom.text()).toContain('Not retried: it was retried already')
  })

  it('offers no retry for a task below a parent', async () => {
    api({})
    await render({
      ...task,
      status: 'failed',
      retryable: false,
      payload: { parent_id: 40 },
    })
    expect(dom.text()).not.toContain('Retry')
  })
})
