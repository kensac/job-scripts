// @vitest-environment jsdom
import { act } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { domTest, deferred } from '@/tests/dom'
import { Board } from '@/app/lists/[slug]/board'
import type { PublicJobList } from './types'

const navigation = vi.hoisted(() => ({
  params: new URLSearchParams(),
  router: { replace: vi.fn() },
}))
vi.mock('next/navigation', () => ({
  useSearchParams: () => navigation.params,
  useRouter: () => navigation.router,
}))
vi.mock('@/app/lists/job-drawer', () => ({ JobDrawer: () => null }))

const page = (
  title: string,
  cursor: string | null = 'next',
): PublicJobList => ({
  slug: 'tech',
  name: 'Tech jobs',
  description: '',
  job_count: 3,
  matched_count: 3,
  updated_at: null,
  next_cursor: cursor,
  has_more: cursor !== null,
  jobs: [
    {
      job_id: title === 'First' ? 1 : 2,
      company: 'Company',
      title,
      url: `https://jobs.test/${title}`,
      locations: [],
      terms: [],
      date_posted: null,
      compensation: {
        minimum: null,
        maximum: null,
        currency: null,
        period: null,
        basis: null,
        text: null,
      },
    },
  ],
})

const board = (initial: PublicJobList) => (
  <Board
    slug="tech"
    initial={initial}
    initialSort="posted"
    initialDir="desc"
    initialQuery={navigation.params.get('q') ?? ''}
    termOptions={[]}
    expanded
    publicUrl="https://example.com/lists/tech"
  />
)

describe('public board request ownership', () => {
  const dom = domTest()
  beforeEach(() => {
    navigation.params = new URLSearchParams()
    vi.stubGlobal('matchMedia', () => ({
      matches: false,
      addEventListener() {},
      removeEventListener() {},
    }))
  })

  it('restores the search, pay and filter chips from a navigated URL', async () => {
    navigation.params = new URLSearchParams(
      'q=First&location=Boston&remote=true',
    )
    await dom.render(board(page('First')))
    navigation.params = new URLSearchParams(
      'q=Next&place=US%2FCA&not_company=Acme&min_comp=80&comp_currency=CAD&comp_period=hour',
    )
    await dom.render(board(page('Next')))
    expect(
      document.querySelector<HTMLInputElement>(
        '[aria-label="Search title or company…"]',
      )?.value,
    ).toBe('Next')
    expect(
      document.querySelector<HTMLInputElement>(
        '[aria-label="Pay range reaches"]',
      )?.value,
    ).toBe('80')
    const text = dom.text()
    expect(text).toContain('In CA, United States')
    expect(text).toContain('Not Acme')
    expect(text).toContain('Pay reaches 80 CAD / hour')
    expect(text).not.toContain('Boston')
  })

  it('removes one pick and keeps its siblings', async () => {
    navigation.params = new URLSearchParams('place=US&place=remote&cursor=x')
    await dom.render(board(page('First')))
    await act(async () =>
      document
        .querySelector<HTMLButtonElement>(
          '[aria-label="Remove filter: In United States"]',
        )
        ?.click(),
    )
    expect(navigation.router.replace).toHaveBeenLastCalledWith(
      '?place=remote',
      { scroll: false },
    )
  })

  it('shares the current constraints without a pagination cursor', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })
    navigation.params = new URLSearchParams(
      'q=engineer&location=Toronto&cursor=old',
    )
    await dom.render(board(page('First')))
    await dom.click('Copy link')
    expect(writeText).toHaveBeenCalledWith(
      'https://example.com/lists/tech?q=engineer&location=Toronto',
    )
  })

  it('uses the server-rendered navigation result without another browser fetch', async () => {
    const fetcher = vi.fn(() => new Promise<Response>(() => {}))
    vi.stubGlobal('fetch', fetcher)
    await dom.render(board(page('First')))
    navigation.params = new URLSearchParams('q=Next')
    await dom.render(board(page('Next')))
    expect(fetcher).not.toHaveBeenCalled()
    expect(dom.text()).toContain('Next')
    expect(dom.text()).not.toContain('First')
  })

  it('aborts and ignores a retired page request when filters change', async () => {
    const pending = deferred<Response>()
    const fetcher = vi.fn(() => pending.promise)
    vi.stubGlobal('fetch', fetcher)
    await dom.render(board(page('First')))
    await dom.click('Load more')
    const init = (fetcher.mock.calls[0] as unknown as [string, RequestInit])[1]
    navigation.params = new URLSearchParams('q=Changed')
    await dom.render(board(page('Changed', null)))
    expect(init?.signal?.aborted).toBe(true)
    await act(async () => pending.resolve(Response.json(page('Stale', null))))
    expect(dom.text()).toContain('Changed')
    expect(dom.text()).not.toContain('Stale')
    expect(fetcher).toHaveBeenCalledOnce()
  })

  it('retains loaded rows and retries the failed cursor without an automatic retry loop', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockResolvedValueOnce(Response.json(page('Second', null)))
    vi.stubGlobal('fetch', fetcher)
    await dom.render(board(page('First')))
    await dom.click('Load more')
    expect(dom.text()).toContain('First')
    expect(dom.text()).not.toContain('Load more')
    await dom.click('Retry')
    expect(fetcher.mock.calls[1][0]).toContain('cursor=next')
    expect(dom.text()).toContain('First')
    expect(dom.text()).toContain('Second')
  })

  it('admits only one cursor request before React commits the loading state', async () => {
    const fetcher = vi.fn(() => new Promise<Response>(() => {}))
    vi.stubGlobal('fetch', fetcher)
    await dom.render(board(page('First')))
    const button = Array.from(document.querySelectorAll('button')).find(
      (b) => b.textContent === 'Load more',
    )!
    await act(async () => {
      button.click()
      button.click()
    })
    expect(fetcher).toHaveBeenCalledOnce()
  })
})
