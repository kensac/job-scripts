// @vitest-environment jsdom
import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { domTest, deferred } from '@/tests/dom'
import { JobDrawer } from './job-drawer'
import { MailDetailView } from './mail-detail'
import { RowDetailDrawer } from './row-detail-drawer'

vi.mock('next/navigation', () => ({ usePathname: () => '/admin' }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('./response-detail', () => ({ ResponseDetail: () => null }))
// The decision path has its own tests (decision-path.test.tsx).
vi.mock('./decision-path', () => ({ DecisionPath: () => null }))

// The proxies wrap ai_queries rows as { responses } or { query, timeline }.
const row = (id: number) => ({
  id,
  job_id: id,
  company: `Company ${id}`,
  job_title: `Role ${id}`,
  created_at: '2026-09-05T12:00:00Z',
  check_type: 'closed',
  status: 'passed',
})
const noop = () => {}

describe('detail drawers', () => {
  const dom = domTest()
  it('keeps closing available after a failed write, then allows a successful retry', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ responses: [row(1)] }))
      .mockResolvedValueOnce(new Response(null, { status: 500 }))
      .mockResolvedValueOnce(Response.json({ ok: true }))
    vi.stubGlobal('fetch', fetcher)
    await dom.render(
      <JobDrawer url="https://example.com/1" onClose={noop} boardUser={null} />,
    )
    await dom.click('Close the posting')
    await dom.click('Remove it from every board?')
    expect(dom.text()).not.toContain('posting closed:')
    await dom.click('Close the posting')
    await dom.click('Remove it from every board?')
    expect(dom.text()).toContain('posting closed:')
    expect(fetcher).toHaveBeenCalledTimes(3)
  })

  for (const kind of ['job', 'query'] as const) {
    for (const late of ['success', 'failure'] as const) {
      it(`${kind} ignores a previous record's late ${late}`, async () => {
        const first = deferred<Response>()
        const second = deferred<Response>()
        vi.stubGlobal(
          'fetch',
          vi
            .fn()
            .mockReturnValueOnce(first.promise)
            .mockReturnValueOnce(second.promise),
        )
        const show = (id: number | null) =>
          kind === 'job' ? (
            <JobDrawer
              url={id === null ? null : `https://example.com/${id}`}
              onClose={noop}
              boardUser={null}
            />
          ) : (
            <RowDetailDrawer id={id} onClose={noop} />
          )
        const payload = (id: number) =>
          kind === 'job'
            ? { responses: [row(id)] }
            : { query: row(id), timeline: [] }
        await dom.render(show(1))
        await dom.render(show(null))
        await dom.render(show(2))
        await act(async () => second.resolve(Response.json(payload(2))))
        await act(async () =>
          late === 'success'
            ? first.resolve(Response.json(payload(1)))
            : first.reject(new Error('offline')),
        )
        expect(dom.text()).toContain(kind === 'job' ? 'Role 2' : '#2')
        expect(dom.text()).not.toContain(kind === 'job' ? 'Role 1' : '#1')
        expect(dom.text()).not.toContain('Could not load')
      })
    }
  }

  it("mail ignores a previous message's late answer", async () => {
    const first = deferred<Response>()
    const second = deferred<Response>()
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockReturnValueOnce(first.promise)
        .mockReturnValueOnce(second.promise),
    )
    const detail = (id: number) => ({
      message: { id, subject: `Subject ${id}`, from_email: 'a@example.com' },
      events: [],
      matches: [],
      canonical_urls: [],
    })
    await dom.render(<MailDetailView id={1} onChanged={noop} />)
    await dom.render(<MailDetailView id={2} onChanged={noop} />)
    await act(async () => second.resolve(Response.json(detail(2))))
    await act(async () => first.resolve(Response.json(detail(1))))
    expect(dom.text()).toContain('Subject 2')
    expect(dom.text()).not.toContain('Subject 1')
  })
})
