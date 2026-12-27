// @vitest-environment jsdom
import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { deferred, domTest } from '@/tests/dom'
import { getJobDetail, patchJob } from '@/lib/jobs/tracker/client'
import type { JobDetail } from '@/lib/jobs/tracker/types'
import type { PostingPath } from '@/app/admin/lib/decision-path'
import { JobDetailDrawer } from '.'
import { BASE_PATH } from '@/lib/base-path'

vi.mock('next/navigation', () => ({ usePathname: () => '/' }))
vi.mock('@/lib/jobs/tracker/client', () => ({
  getJobDetail: vi.fn(),
  patchJob: vi.fn(),
  explainCheck: vi.fn(),
}))
vi.mock('../application-panel', () => ({ ApplicationPanel: () => null }))

const dom = domTest()
const settle = () => act(() => new Promise((r) => setTimeout(r, 50)))

const detail = (id: number): JobDetail =>
  ({
    job: {
      id,
      url: `https://example.com/${id}`,
      raw_url: null,
      company: `Company ${id}`,
      title: 'Engineer',
      locations: [],
      terms: [],
      source: 'greenhouse',
      active: true,
      closed_verdict: 'open',
      date_posted: null,
      comp_min: null,
      comp_max: null,
      comp_text: null,
    },
    row: null,
    history: [],
    content: null,
    content_fetched_at: null,
    checks: [],
    filter_verdicts: [],
    application: null,
  }) as unknown as JobDetail

const path = (id: number): PostingPath => ({
  job_id: id,
  url: `https://example.com/${id}`,
  title: 'Engineer',
  source: 'greenhouse',
  steps: [
    {
      stage: 'verification',
      outcome: 'passed',
      label: 'Open',
      detail: 'no closure signals',
      basis: 'recorded',
      at: null,
      check: 'closed',
      prompt_hash: null,
      filter_id: null,
    },
  ],
  consumers: [],
})

const closedBadge = () =>
  Array.from(document.querySelectorAll('span')).some(
    (s) => s.textContent === 'closed' && s.children.length === 0,
  )

it("a re-check started for one job does not move the next job's closed badge", async () => {
  const run = deferred<Response>()
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) => {
      if (url === `${BASE_PATH}/admin/api/checks/run`) return run.promise
      if (url === `${BASE_PATH}/admin/api/checks/options`)
        return Promise.resolve(Response.json({ models: [] }))
      const m = url.match(/\/user\/jobs\/(\d+)\/path/)
      if (m) return Promise.resolve(Response.json(path(Number(m[1]))))
      return Promise.resolve(Response.json({}))
    }),
  )
  vi.mocked(getJobDetail).mockImplementation((id) =>
    Promise.resolve(detail(Number(id))),
  )

  const onClose = () => {}
  await dom.render(<JobDetailDrawer jobId="1" onClose={onClose} />)
  await settle()
  expect(dom.text()).toContain('Company 1')
  expect(closedBadge()).toBe(false)

  // Arm, then confirm, the Re-check for job 1; leave it in flight.
  await dom.click('Re-check')
  await dom.click('Record a new verdict? Uses my budget')

  await dom.render(<JobDetailDrawer jobId="2" onClose={onClose} />)
  await settle()
  expect(dom.text()).toContain('Company 2')

  // Job 1's re-check now comes back closed.
  await act(async () =>
    run.resolve(Response.json({ status: 'rejected', model: 'm' })),
  )
  await settle()

  expect(dom.text()).toContain('Company 2')
  expect(closedBadge()).toBe(false)
})

it('Mark applied sends no day and hands the board the one the API stamped', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) => {
      const m = url.match(/\/user\/jobs\/(\d+)\/path/)
      return Promise.resolve(Response.json(m ? path(Number(m[1])) : {}))
    }),
  )
  vi.mocked(getJobDetail).mockResolvedValue({
    ...detail(1),
    row: { status: null, date_applied: null },
  } as unknown as JobDetail)
  vi.mocked(patchJob).mockResolvedValue({
    ok: true,
    autofilled: { date_applied: '2026-11-27' },
  })
  const onRowPatched = vi.fn()

  await dom.render(
    <JobDetailDrawer
      jobId="1"
      onClose={() => {}}
      onRowPatched={onRowPatched}
    />,
  )
  await settle()
  await dom.click('Mark applied')
  await settle()

  expect(patchJob).toHaveBeenCalledWith('1', {
    status: 'Application Submitted',
  })
  expect(onRowPatched).toHaveBeenCalledWith('1', {
    status: 'Application Submitted',
    date_applied: '2026-11-27',
  })
})
