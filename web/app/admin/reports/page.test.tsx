// @vitest-environment jsdom
import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import ReportsPage from './page'
import { BASE_PATH } from '@/lib/base-path'

const replace = vi.fn()
const params = new URLSearchParams()

vi.mock('next/navigation', () => ({
  usePathname: () => '/admin/reports',
  useSearchParams: () => params,
  useRouter: () => ({ replace }),
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('../components/job-drawer', () => ({ JobDrawer: () => null }))

const dom = domTest()

const serveReports = () =>
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string | URL, init?: RequestInit) => {
      if (init?.method === 'POST') return Response.json({})
      if (String(input).includes(`${BASE_PATH}/admin/api/reports?`)) {
        return Response.json({
          nodes: [
            {
              id: 7,
              status: 'open',
              kind: 'stale',
              message: 'This listing is stale.',
              corrections: null,
              job_id: 'job-7',
              url: null,
              company: 'Example Co',
              title: 'Role',
              reporter_email: 'person@example.com',
              created_at: '2026-09-23T12:00:00Z',
            },
          ],
          page_info: { end_cursor: null, has_next_page: false },
          report_kinds: [{ kind: 'stale', label: 'Posting is stale' }],
          can_close_posting: false,
          filterable: [],
        })
      }
      throw new Error(`Unexpected request: ${String(input)}`)
    }),
  )

it('opens a report from the keyboard without letting row actions open it', async () => {
  serveReports()
  await dom.render(<ReportsPage />)
  const row = document.querySelector('tbody tr[tabindex="0"]')
  expect(row).not.toBeNull()

  await act(async () => {
    row?.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }),
    )
  })
  expect(replace).toHaveBeenCalledWith('/admin/reports?id=7', {
    scroll: false,
  })

  replace.mockClear()
  const resolve = Array.from(document.querySelectorAll('button')).find(
    (button) => button.textContent?.trim() === 'Resolve',
  )
  expect(resolve).not.toBeUndefined()
  await act(async () => resolve?.click())
  expect(replace).not.toHaveBeenCalled()
})

it('drops the link to a report once resolving it takes it off the tab', async () => {
  serveReports()
  params.set('id', '7')
  try {
    await dom.render(<ReportsPage />)
    replace.mockClear()
    const resolve = Array.from(document.querySelectorAll('button'))
      .filter((button) => button.textContent?.trim() === 'Resolve')
      .at(-1)
    expect(resolve).not.toBeUndefined()
    await act(async () => {
      resolve?.click()
      await vi.waitFor(() =>
        expect(replace).toHaveBeenCalledWith('/admin/reports', {
          scroll: false,
        }),
      )
    })
    expect(document.querySelector('tbody tr[tabindex="0"]')).toBeNull()
  } finally {
    params.delete('id')
  }
})
