// @vitest-environment jsdom
import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import InboxPage from './page'
import { listResolveQueue } from '@/lib/jobs/tracker/client'

const params = new URLSearchParams()
vi.mock('next/navigation', () => ({
  usePathname: () => '/inbox',
  useSearchParams: () => params,
  useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/app/admin/ui/views', () => ({ ViewBar: () => null }))
vi.mock('@/lib/jobs/tracker/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/jobs/tracker/client')>()),
  listResolveQueue: vi.fn(),
  listResolveHistory: vi.fn(),
  resolveItem: vi.fn(),
}))

const dom = domTest()
it('retries the failed offset without discarding or duplicating the loaded decisions', async () => {
  const item = (id: string) => ({
    id,
    kind: 'action_item',
    rank: 1,
    rank_reason: '',
    choices: [],
    action: { id: 1, kind: 'reply', due_at: null, settles_on: [] },
  })
  vi.mocked(listResolveQueue)
    .mockResolvedValueOnce({
      items: [item('first')],
      total: 2,
      by_rank: {},
      by_kind: {},
    })
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({
      items: [item('second')],
      total: 2,
      by_rank: {},
      by_kind: {},
    })
  await dom.render(<InboxPage />)
  await dom.click('Load more')
  expect(document.querySelectorAll('tbody tr')).toHaveLength(1)
  expect(document.querySelector('[role=alert]')?.textContent).toContain(
    'offline',
  )
  await dom.click('Retry')
  expect(listResolveQueue).toHaveBeenCalledTimes(3)
  expect(
    vi.mocked(listResolveQueue).mock.calls.map(([p]) => p?.offset),
  ).toEqual([0, 1, 1])
  expect(document.querySelectorAll('tbody tr')).toHaveLength(2)
})

it('reads the next page from the rows still loaded after an answer removes one', async () => {
  const item = (id: string) => ({
    id,
    kind: 'action_item',
    rank: 1,
    rank_reason: '',
    choices: [{ choice: 'done', label: 'Done', eligible: true }],
    action: { id: 1, kind: 'reply', due_at: null, settles_on: [] },
  })
  const { resolveItem } = await import('@/lib/jobs/tracker/client')
  vi.mocked(resolveItem).mockResolvedValue({ board_updated: null } as never)
  vi.mocked(listResolveQueue).mockReset()
  vi.mocked(listResolveQueue)
    .mockResolvedValueOnce({
      items: [item('a'), item('b')],
      total: 3,
      by_rank: {},
      by_kind: {},
    })
    // the count re-read after the answer
    .mockResolvedValueOnce({ items: [], total: 2, by_rank: {}, by_kind: {} })
    .mockResolvedValueOnce({
      items: [item('c')],
      total: 2,
      by_rank: {},
      by_kind: {},
    })
  await dom.render(<InboxPage />)
  const done = Array.from(document.querySelectorAll('button')).find(
    (b) => b.textContent?.trim() === 'Done',
  )
  expect(done).toBeDefined()
  await act(async () => done?.click())
  expect(document.querySelectorAll('tbody tr')).toHaveLength(1)
  await dom.click('Load more')
  const offsets = vi.mocked(listResolveQueue).mock.calls.map(([p]) => p?.offset)
  expect(offsets.at(-1)).toBe(1)
  expect(document.querySelectorAll('tbody tr')).toHaveLength(2)
})
