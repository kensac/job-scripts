// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { BASE_PATH } from '@/lib/base-path'
import { TaskRow, type QueueTask } from './tasks-tab'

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

describe('an open task', () => {
  const dom = domTest()

  it('lists every step it took, which the row itself overwrote', async () => {
    const fetchMock = vi.fn<(url: string) => Promise<unknown>>(() =>
      Promise.resolve({ ok: true, status: 200, json: async () => history }),
    )
    vi.stubGlobal('fetch', fetchMock)
    await dom.render(
      <table>
        <tbody>
          <TaskRow
            t={task}
            chunks={[]}
            open
            onToggleOpen={() => {}}
            selected={false}
            onToggleSelect={() => {}}
            userNames={new Map()}
          />
        </tbody>
      </table>,
    )
    const asked = new URL(String(fetchMock.mock.calls[0][0]), 'http://x')
    expect(asked.pathname).toBe(`${BASE_PATH}/admin/api/tasks/41/events`)
    const steps = Array.from(document.querySelectorAll('ol li')).map(
      (li) => li.textContent,
    )
    expect(steps).toHaveLength(4)
    expect(steps[0]).toContain('key ingest:acme:1')
    expect(steps[2]).toContain('released')
    expect(steps[2]).toContain('worker-a')
    expect(steps[3]).toContain('board answered 500')
  })
})
