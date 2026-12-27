// @vitest-environment jsdom
import { act, useEffect, useState } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { domTest } from '@/tests/dom'
import ForYouPage from './page'
import { LEDGER_STEP } from '@/app/admin/lib/ledger-step'
import {
  getJobOptions,
  listRecommendations,
  listSimilarPostings,
  patchJob,
  rebuildRecommendations,
} from '@/lib/jobs/tracker/client'
import {
  TrackerApiError,
  type Recommendation,
  type RecommendationsPage,
} from '@/lib/jobs/tracker/types'

// The drawer is the board's own and has its own tests: here it only has to
// open on the right job and tell the page when a status was set in it.
vi.mock('@/app/(tracker)/components/job-detail-drawer', () => ({
  JobDetailDrawer: ({
    jobId,
    onRowPatched,
  }: {
    jobId: string | null
    onRowPatched?: (id: string, patch: { status?: string }) => void
  }) =>
    jobId === null ? null : (
      <div>
        <span>drawer:{jobId}</span>
        <button
          type="button"
          onClick={() =>
            onRowPatched?.(jobId, { status: 'Application Submitted' })
          }
        >
          drawer-mark-applied
        </button>
      </div>
    ),
}))
// The toggle's state is the URL: push writes it here and re-renders the
// page through Navigated, the way a router navigation would.
let params = new URLSearchParams()
const navigate = { current: () => {} }
const push = vi.fn((href: string) => {
  params = new URLSearchParams(href.split('?')[1] ?? '')
  navigate.current()
})
function Navigated() {
  const [, setTick] = useState(0)
  useEffect(() => {
    navigate.current = () => setTick((n) => n + 1)
  }, [])
  return <ForYouPage />
}
vi.mock('next/navigation', () => ({
  usePathname: () => '/for-you',
  useSearchParams: () => params,
  useRouter: () => ({ push }),
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/jobs/tracker/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/jobs/tracker/client')>()),
  getJobOptions: vi.fn(),
  listRecommendations: vi.fn(),
  listSimilarPostings: vi.fn(),
  patchJob: vi.fn(),
  rebuildRecommendations: vi.fn(),
}))

const dom = domTest()

function rebuildButton(): HTMLButtonElement {
  const button = Array.from(document.querySelectorAll('button')).find((b) =>
    b.textContent?.includes('Rebuild ranking'),
  )
  if (!button) throw new Error('Missing Rebuild ranking')
  return button
}

function applyLink(): HTMLAnchorElement {
  const link = Array.from(document.querySelectorAll('a')).find((a) =>
    a.textContent?.startsWith('Apply'),
  )
  if (!link) throw new Error('Missing Apply link')
  return link
}

/** Follow Apply, without letting jsdom try to open the posting. */
async function openApply() {
  const link = applyLink()
  link.addEventListener('click', (e) => e.preventDefault(), { once: true })
  await act(async () => link.click())
}

it('puts the row back when the person has not applied yet', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1)]))
  await dom.render(<ForYouPage />)
  await openApply()
  await dom.click('Not yet')
  expect(patchJob).not.toHaveBeenCalled()
  expect(applyLink().href).toBe('https://example.com/1')
})

beforeEach(() => {
  params = new URLSearchParams()
})

const MODEL = {
  id: 7,
  trained_at: '2026-11-27T06:00:00Z',
  applied: 412,
  held_out_roc_auc: 0.81,
  held_out_in_top_share: 0.43,
  top_share: 0.1,
}

function rec(job_id: number, extra: Partial<Recommendation> = {}) {
  return {
    job_id,
    url: `https://example.com/${job_id}`,
    company: `Company ${job_id}`,
    title: `Role ${job_id}`,
    locations: ['New York, NY'],
    posted: '2026-11-20T00:00:00Z',
    pay: null,
    match: 0.99,
    like: null,
    applied_copy: false,
    filter: null,
    copies: [],
    ...extra,
  } satisfies Recommendation
}

function page(
  nodes: Recommendation[],
  extra: Partial<RecommendationsPage> = {},
): RecommendationsPage {
  return {
    nodes,
    page_info: { end_cursor: null, has_next_page: false },
    total_count: nodes.length,
    scope: null,
    model: MODEL,
    training: false,
    ...extra,
  }
}

function withOptions() {
  vi.mocked(getJobOptions).mockResolvedValue({
    statuses: [
      'Application Submitted',
      'Follow-up',
      'No Longer Interested',
      'Not For Me',
    ],
    not_applied_sentinel: 'Not Applied',
    sources: [],
    status_meta: [],
    ats: [],
    report_kinds: [],
  })
}

it('shows a failed load as an error, never as an empty list', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockRejectedValue(
    new TrackerApiError('HTTP_500', 'the database is away', 500),
  )
  await dom.render(<ForYouPage />)
  expect(dom.text()).toContain('Could not load postings.')
  expect(dom.text()).toContain('the database is away')
  expect(dom.text()).not.toContain('No recent postings left')
})

it("renders the server's 403 as an administrators-only state", async () => {
  withOptions()
  vi.mocked(listRecommendations).mockRejectedValue(
    new TrackerApiError('FORBIDDEN', 'admin group required', 403),
  )
  await dom.render(<ForYouPage />)
  expect(dom.text()).toContain('Only administrators can use this page')
})

it('says the model is being fitted, above the list, and holds Rebuild', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(
    page([], { model: null, training: true }),
  )
  await dom.render(<ForYouPage />)
  expect(dom.text()).toContain('No taste model yet.')
  expect(dom.text()).toContain('Ranking your postings')
  expect(dom.text()).not.toContain('No recent postings left')
  expect(rebuildButton().disabled).toBe(true)
})

it('says embeddings are off when the instance cannot rank', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(
    page([], {
      model: null,
      total_count: 0,
      unavailable: 'no embedding model is set',
    }),
  )
  await dom.render(<ForYouPage />)
  expect(dom.text()).toContain('Embeddings are off on this instance')
  expect(dom.text()).toContain('An administrator can turn them on.')
  expect(dom.text()).not.toContain('No ranking yet')
  expect(dom.text()).not.toContain('Could not load')
  expect(
    Array.from(document.querySelectorAll('button')).some((b) =>
      b.textContent?.includes('Rebuild ranking'),
    ),
  ).toBe(false)
})

it('reads embeddings switched off under a rebuild as the list says, not as a failure', async () => {
  withOptions()
  vi.mocked(listRecommendations)
    .mockResolvedValueOnce(page([rec(1)]))
    .mockResolvedValueOnce(
      page([], { model: null, total_count: 0, unavailable: 'no worker' }),
    )
  vi.mocked(rebuildRecommendations).mockRejectedValue(
    new TrackerApiError('EMBEDDINGS_OFF', 'no worker', 409),
  )
  await dom.render(<ForYouPage />)
  await dom.click('Rebuild ranking')
  expect(toast.error).not.toHaveBeenCalled()
  expect(dom.text()).toContain('Embeddings are off on this instance')
})

it('rebuilds on request and reads the list again', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1)]))
  vi.mocked(rebuildRecommendations).mockResolvedValue({
    task_id: 9,
    training: true,
  })
  await dom.render(<ForYouPage />)
  expect(rebuildButton().disabled).toBe(false)
  await dom.click('Rebuild ranking')
  expect(rebuildRecommendations).toHaveBeenCalledTimes(1)
  expect(listRecommendations).toHaveBeenCalledTimes(2)
  expect(toast.error).not.toHaveBeenCalled()
})

it('treats a fit already running as the state it wanted', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1)]))
  vi.mocked(rebuildRecommendations).mockRejectedValue(
    new TrackerApiError('FIT_RUNNING', 'already being rebuilt', 409),
  )
  await dom.render(<ForYouPage />)
  await dom.click('Rebuild ranking')
  expect(toast.error).not.toHaveBeenCalled()
  expect(listRecommendations).toHaveBeenCalledTimes(2)
})

it('renders the row, its reason, and the model above the list', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(
    page([
      rec(1, {
        match: 0.999,
        like: {
          job_id: 9,
          title: 'Platform Engineer',
          company: 'Initech',
          similarity: 0.8,
        },
        pay: { min: 150000, max: 180000, period: 'year', currency: 'USD' },
      }),
    ]),
  )
  await dom.render(<ForYouPage />)
  const text = dom.text()
  expect(text).toContain('top 0.1%')
  expect(text).toContain(
    'Like your application to Platform Engineer at Initech',
  )
  expect(text).toContain('$150k\u2013$180k/yr')
  expect(text).toContain('from 412 applications')
  expect(text).toContain('43% of held-out applications rank in the top 10%')
  // Apply is the posting itself, opening in a new tab for the extension.
  const link = applyLink()
  expect(link.href).toBe('https://example.com/1')
  expect(link.target).toBe('_blank')
})

it('opens the row, and the application it resembles, in the drawer', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(
    page([
      rec(1, {
        like: {
          job_id: 9,
          title: 'Platform Engineer',
          company: 'Initech',
          similarity: 0.8,
        },
      }),
    ]),
  )
  await dom.render(<ForYouPage />)
  await dom.click('Role 1')
  expect(dom.text()).toContain('drawer:1')
  await dom.click('Platform Engineer at Initech')
  expect(dom.text()).toContain('drawer:9')
})

it('names the applied copy and opens it in the drawer', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(
    page([
      rec(1, {
        applied_copy: true,
        like: {
          job_id: 4,
          title: 'Backend Engineer',
          company: 'Hooli',
          similarity: 0.97,
        },
      }),
    ]),
  )
  await dom.render(<ForYouPage />)
  expect(dom.text()).toContain(
    'You applied to a copy: Backend Engineer at Hooli',
  )
  expect(dom.text()).not.toContain('Like your application')
  await dom.click('Backend Engineer at Hooli')
  expect(dom.text()).toContain('drawer:4')
})

it('folds the copies into the row as an expandable list', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(
    page([
      rec(1, {
        copies: [
          {
            job_id: 2,
            url: 'https://example.com/2',
            company: 'Acme',
            title: 'Role 1',
            locations: ['Austin, TX'],
          },
          {
            job_id: 3,
            url: 'https://example.com/3',
            company: 'Acme Corp',
            title: 'Role 1 (repost)',
            locations: [],
          },
        ],
      }),
    ]),
  )
  await dom.render(<ForYouPage />)
  expect(document.querySelectorAll('tbody tr')).toHaveLength(1)
  expect(dom.text()).not.toContain('Role 1 (repost)')
  await dom.click('Also listed 2 more times')
  expect(document.querySelectorAll('tbody tr')).toHaveLength(1)
  expect(dom.text()).toContain('Role 1 at Acme · Austin, TX')
  const repost = Array.from(document.querySelectorAll('a')).find(
    (a) => a.textContent === 'Role 1 (repost)',
  )
  expect(repost?.href).toBe('https://example.com/3')
  expect(repost?.target).toBe('_blank')
})

it('drops a row whose status was set in the drawer', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1), rec(2)]))
  await dom.render(<ForYouPage />)
  await dom.click('Role 1')
  await dom.click('drawer-mark-applied')
  expect(dom.text()).not.toContain('Role 1')
  expect(dom.text()).toContain('Role 2')
})

it('subtracts a dropped row from the served total only until the next read', async () => {
  withOptions()
  vi.mocked(listRecommendations)
    .mockResolvedValueOnce(
      page([rec(1), rec(2)], {
        page_info: { end_cursor: 'c1', has_next_page: true },
        total_count: 3,
      }),
    )
    // Read after the status was written, so it no longer counts Role 1.
    .mockResolvedValueOnce(page([rec(3)], { total_count: 2 }))
  await dom.render(<ForYouPage />)
  const count = () => document.querySelector('h1')?.nextElementSibling
  expect(count()?.textContent).toBe('3')
  await dom.click('Role 1')
  await dom.click('drawer-mark-applied')
  expect(count()?.textContent).toBe('2')
  await dom.click('Load more')
  expect(dom.text()).toContain('Role 3')
  expect(count()?.textContent).toBe('2')
})

it('writes the served applied status, reports it, and drops the card', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1), rec(2)]))
  vi.mocked(patchJob).mockResolvedValue({
    ok: true,
    autofilled: { date_applied: '2026-11-27' },
  })
  await dom.render(<ForYouPage />)
  // Nothing is written by following Apply: the row asks first.
  await openApply()
  expect(patchJob).not.toHaveBeenCalled()
  expect(dom.text()).toContain('Applied?')
  await dom.click('Mark applied')
  expect(patchJob).toHaveBeenCalledWith('1', {
    status: 'Application Submitted',
  })
  expect(vi.mocked(toast.success).mock.calls[0][0]).toContain(
    'Role 1 at Company 1 is on your board as Application Submitted',
  )
  expect(dom.text()).not.toContain('Role 1')
  expect(dom.text()).toContain('Role 2')
})

it('keeps the card and says so when the write fails', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1)]))
  vi.mocked(patchJob).mockRejectedValue(
    new TrackerApiError('NOT_FOUND', 'unknown job', 404),
  )
  await dom.render(<ForYouPage />)
  await openApply()
  await dom.click('Mark applied')
  expect(dom.text()).toContain('Role 1')
  expect(dom.text()).toContain('Not saved: unknown job')
})

it('leaves Mark applied unavailable when the statuses could not load', async () => {
  vi.mocked(getJobOptions).mockRejectedValue(new Error('offline'))
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1)]))
  await dom.render(<ForYouPage />)
  expect(dom.text()).toContain('Mark applied and Not for me are unavailable')
  await openApply()
  const applied = Array.from(document.querySelectorAll('button')).find(
    (b) => b.textContent === 'Mark applied',
  )
  expect(applied?.disabled).toBe(true)
})

it('starts over from the first page when the cursor predates a refit', async () => {
  withOptions()
  vi.mocked(listRecommendations)
    .mockResolvedValueOnce(
      page([rec(1)], {
        page_info: { end_cursor: 'c1', has_next_page: true },
        total_count: 2,
      }),
    )
    .mockRejectedValueOnce(
      new TrackerApiError(
        'INVALID_CURSOR',
        'the cursor is not from this query',
        400,
      ),
    )
    .mockResolvedValueOnce(page([rec(5)]))
  await dom.render(<ForYouPage />)
  await dom.click('Load more')
  expect(
    vi.mocked(listRecommendations).mock.calls.map(([p]) => p.after),
  ).toEqual([null, 'c1', null])
  expect(dom.text()).toContain('started again from the top')
  expect(dom.text()).toContain('Role 5')
  expect(dom.text()).not.toContain('Role 1')
})

it('expands more like this with its own error state', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1)]))
  vi.mocked(listSimilarPostings)
    .mockRejectedValueOnce(new Error('timed out'))
    .mockResolvedValueOnce({
      nodes: [
        {
          job_id: 8,
          url: 'https://example.com/8',
          company: 'Globex',
          title: 'Nearby Role',
          locations: [],
          posted: null,
          pay: null,
          similarity: 0.874,
        },
      ],
      page_info: { end_cursor: null, has_next_page: false },
      total_count: 1,
    })
  await dom.render(<ForYouPage />)
  await dom.click('Similar')
  expect(listSimilarPostings).toHaveBeenCalledWith(1, { after: null })
  expect(dom.text()).toContain('Could not load similar postings: timed out')
  await act(async () => {})
  await dom.click('Retry')
  expect(dom.text()).toContain('Nearby Role')
  expect(dom.text()).toContain('87.4% similar')
})

it('says embeddings are off in more like this, without a retry', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1)]))
  vi.mocked(listSimilarPostings).mockRejectedValue(
    new TrackerApiError('EMBEDDINGS_OFF', 'no worker', 409),
  )
  await dom.render(<ForYouPage />)
  await dom.click('Similar')
  expect(dom.text()).toContain('Embeddings are off on this instance')
  expect(dom.text()).not.toContain('Could not load similar postings')
  expect(
    Array.from(document.querySelectorAll('button')).some(
      (b) => b.textContent === 'Retry',
    ),
  ).toBe(false)
})

it('writes the served Not For Me status from its own button', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1)]))
  vi.mocked(patchJob).mockResolvedValue({ ok: true, autofilled: {} })
  await dom.render(<ForYouPage />)
  await dom.click('Not for me')
  expect(patchJob).toHaveBeenCalledWith('1', { status: 'Not For Me' })
  expect(vi.mocked(toast.success).mock.calls[0][0]).toBe(
    'Role 1 at Company 1 is on your board as Not For Me.',
  )
  expect(dom.text()).not.toContain('Role 1')
})

it('offers no Not for me button when the board does not serve the status', async () => {
  vi.mocked(getJobOptions).mockResolvedValue({
    statuses: ['Application Submitted'],
    not_applied_sentinel: 'Not Applied',
    sources: [],
    status_meta: [],
    ats: [],
    report_kinds: [],
  })
  vi.mocked(listRecommendations).mockResolvedValue(page([rec(1)]))
  await dom.render(<ForYouPage />)
  const labels = Array.from(document.querySelectorAll('button')).map(
    (b) => b.textContent,
  )
  expect(labels).toContain('Similar')
  expect(labels).not.toContain('Not for me')
})

it('shows a failed fit as the page state, not an empty list', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(
    page([], {
      model: null,
      training: false,
      fit_failed: 'too few applications',
    }),
  )
  await dom.render(<ForYouPage />)
  expect(dom.text()).toContain('The last fit failed: too few applications.')
  expect(dom.text()).toContain('the fit failed. Rebuild ranking tries again')
  expect(dom.text()).not.toContain('Ranking your postings')
  expect(dom.text()).not.toContain('No recent postings left')
})

it('keeps the last ranking and notes a failed refit above it', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(
    page([rec(1)], { fit_failed: 'the fit timed out' }),
  )
  await dom.render(<ForYouPage />)
  expect(dom.text()).toContain('Role 1')
  expect(dom.text()).toContain(
    'The last fit failed: the fit timed out. This ranking is from the fit before it.',
  )
})

it('says the ranking is being computed when a model has no rows yet', async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([], { training: true }))
  await dom.render(<ForYouPage />)
  expect(dom.text()).toContain('Ranking your postings')
  expect(dom.text()).not.toContain('No recent postings left')
  expect(dom.text()).not.toContain('No taste model yet')
})

it("shows what the person's filter said, and nothing without one", async () => {
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(
    page([
      rec(1, { filter: 'kept' }),
      rec(2, { filter: 'unchecked' }),
      rec(3, { filter: null }),
    ]),
  )
  await dom.render(<ForYouPage />)
  const rows = Array.from(document.querySelectorAll('tbody tr')).map(
    (r) => r.textContent ?? '',
  )
  expect(rows[0]).toContain('kept by your filter')
  expect(rows[1]).toContain('not checked by your filter yet')
  expect(rows[2]).not.toMatch(/filter/i)
})

it('refetches from the first page with kept_only and keeps it in the URL', async () => {
  withOptions()
  vi.mocked(listRecommendations)
    .mockResolvedValueOnce(
      page([rec(1)], {
        page_info: { end_cursor: 'c1', has_next_page: true },
        total_count: 2,
      }),
    )
    .mockResolvedValueOnce(page([rec(2)]))
    .mockResolvedValueOnce(page([rec(1, { filter: 'kept' })]))
  await dom.render(<Navigated />)
  await dom.click('Load more')
  const toggle = document.querySelector('[role="switch"]') as HTMLButtonElement
  await act(async () => toggle.click())
  expect(push).toHaveBeenCalledWith('/for-you?kept=1', {
    scroll: false,
  })
  // The cursor from the other setting is not reused.
  expect(vi.mocked(listRecommendations).mock.calls).toEqual([
    [{ after: null, first: LEDGER_STEP }, false],
    [{ after: 'c1', first: LEDGER_STEP }, false],
    [{ after: null, first: LEDGER_STEP }, true],
  ])
  expect(toggle.getAttribute('aria-checked')).toBe('true')
  expect(dom.text()).toContain('kept by your filter')
  expect(dom.text()).not.toContain('Role 2')
})

it('says so when the filter kept nothing, rather than that nothing is left', async () => {
  params = new URLSearchParams('kept=1')
  withOptions()
  vi.mocked(listRecommendations).mockResolvedValue(page([]))
  await dom.render(<ForYouPage />)
  expect(listRecommendations).toHaveBeenCalledWith(
    { after: null, first: LEDGER_STEP },
    true,
  )
  expect(dom.text()).toContain('kept by every filter you have on')
})
