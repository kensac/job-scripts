// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import ManagedBoardsPage from './page'

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => '/admin/managed-boards',
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}))
vi.mock('./board-drawer', () => ({ BoardDrawer: () => null }))

const dom = domTest()

const board = (over: Record<string, unknown>) => ({
  id: 1,
  slug: 'finance-new-grad',
  name: 'Finance New Grad',
  description: 'Entry-level finance roles.',
  published: true,
  jobs_on_board: 320,
  open_feedback: 2,
  week_cost_usd: 0.093915,
  latest_run: {
    id: 9,
    status: 'done',
    progress: null,
    error: null,
    snapshot_revision: 3,
    requested_model: 'claude-haiku-5-5',
    reserved_tokens: 0,
    created_at: '2026-11-29T07:00:00Z',
    started_at: '2026-11-29T07:00:05Z',
    finished_at: '2026-11-29T07:03:40Z',
  },
  ...over,
})

it('shows what an operator scans boards for, and links open feedback', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () =>
      Response.json({
        boards: [
          board({}),
          board({
            id: 2,
            slug: 'finance-senior',
            name: 'Finance Senior',
            published: false,
            open_feedback: 0,
            week_cost_usd: 0,
            latest_run: null,
          }),
        ],
      }),
    ),
  )
  await dom.render(<ManagedBoardsPage />)
  expect(dom.text()).toContain('1 of 2 public')
  expect(dom.text()).toContain('320')
  expect(dom.text()).toContain('never run')
  const feedback = document.querySelector(
    'a[href="/admin/list-feedback?list=finance-new-grad"]',
  )
  expect(feedback?.textContent).toBe('2')
})
