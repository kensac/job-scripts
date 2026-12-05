// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { domTest } from '@/tests/dom'
import ListFeedbackPage from './page'
import { BASE_PATH } from '@/lib/base-path'

const replace = vi.fn()
let params = new URLSearchParams()

vi.mock('next/navigation', () => ({
  usePathname: () => '/admin/list-feedback',
  useSearchParams: () => params,
  useRouter: () => ({ replace }),
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const dom = domTest()

function note(id: number, contact: string | null = null) {
  return {
    id,
    job_list_slug: 'early-career',
    job_list_name: 'Early career',
    message: `note ${id}`,
    contact,
    status: 'open',
    resolution_note: null,
    created_at: '2026-11-25T00:00:00Z',
    resolved_at: null,
  }
}

/** The sentinel is always on screen: the condition under which a failed
 *  later page used to refire itself without end. */
class AlwaysVisible {
  constructor(private cb: IntersectionObserverCallback) {}
  observe() {
    this.cb(
      [{ isIntersecting: true } as IntersectionObserverEntry],
      this as unknown as IntersectionObserver,
    )
  }
  disconnect() {}
  unobserve() {}
}

beforeEach(() => {
  params = new URLSearchParams()
  vi.stubGlobal('IntersectionObserver', AlwaysVisible)
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

const buttons = (label: string) =>
  Array.from(document.querySelectorAll('button')).filter(
    (b) => b.textContent?.trim() === label,
  )

it('pauses on a failed later page until Retry asks for it again', async () => {
  const pageTwo = vi.fn()
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string | URL) => {
      const url = String(input)
      if (!url.includes('after='))
        return Response.json({
          nodes: [note(1)],
          page_info: { end_cursor: 'c1', has_next_page: true },
        })
      if (url.includes('after=c1')) {
        pageTwo()
        return new Response('{}', { status: 500 })
      }
      throw new Error(`Unexpected request: ${url}`)
    }),
  )

  await dom.render(<ListFeedbackPage />)
  await act(async () => {
    await new Promise((r) => setTimeout(r, 20))
  })

  expect(pageTwo).toHaveBeenCalledTimes(1)
  expect(document.body.textContent).toContain('Could not load more notes.')
  expect(document.body.textContent).toContain('note 1')

  await act(async () => buttons('Retry')[0]?.click())
  await act(async () => {
    await new Promise((r) => setTimeout(r, 20))
  })
  expect(pageTwo).toHaveBeenCalledTimes(2)
})

it("shows the API's reason when a note was already answered, and reloads", async () => {
  params = new URLSearchParams('id=3')
  let lists = 0
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string | URL, init?: RequestInit) => {
      const url = String(input)
      if (init?.method === 'POST')
        return Response.json(
          {
            error: {
              code: 'ALREADY_ANSWERED',
              message: 'this note is already resolved',
            },
          },
          { status: 409 },
        )
      if (url.includes(`${BASE_PATH}/admin/api/job-list-feedback?`)) {
        lists++
        return Response.json({
          nodes: [note(3)],
          page_info: { end_cursor: null, has_next_page: false },
        })
      }
      throw new Error(`Unexpected request: ${url}`)
    }),
  )

  await dom.render(<ListFeedbackPage />)
  await act(async () => {
    await new Promise((r) => setTimeout(r, 10))
  })
  expect(lists).toBe(1)

  await act(async () => buttons('Resolve')[0]?.click())
  await act(async () => {
    await new Promise((r) => setTimeout(r, 10))
  })
  expect(toast.error).toHaveBeenCalledWith('this note is already resolved')
  expect(lists).toBe(2)
})

it('encodes the visitor address into the reply link', async () => {
  params = new URLSearchParams('id=4')
  vi.stubGlobal(
    'fetch',
    vi.fn(async () =>
      Response.json({
        nodes: [note(4, 'me@x.co?subject=Refund&body=hi')],
        page_info: { end_cursor: null, has_next_page: false },
      }),
    ),
  )

  await dom.render(<ListFeedbackPage />)
  await act(async () => {
    await new Promise((r) => setTimeout(r, 10))
  })
  const link = document.querySelector('a[href^="mailto:"]')
  expect(link?.getAttribute('href')).toBe(
    'mailto:me%40x.co%3Fsubject%3DRefund%26body%3Dhi',
  )
})
