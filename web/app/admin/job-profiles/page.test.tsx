// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import JobProfilesPage from './page'

vi.mock('next/navigation', () => ({
  usePathname: () => '/admin/job-profiles',
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const report = {
  classifier_version: 'job-profile-v1',
  model: 'gpt-5.6-luna',
  classifications: 12,
  distinct_jobs: 10,
  superseded_observations: 2,
  output_tokens_p95: 190.4,
  output_tokens_p99: 241.2,
  output_tokens_max: 256,
  finish_reasons: [
    { value: 'stop', count: 10 },
    { value: 'max_output_tokens', count: 2 },
  ],
  role_families: [
    { value: 'software_engineering', count: 8 },
    { value: 'product_management', count: 2 },
  ],
  career_stages: [{ value: 'entry_level', count: 10 }],
  latest_task: {
    id: 42,
    status: 'running',
    progress: { done: 30, total: 50, label: 'job profiles classified' },
    error: null,
    created_at: '2026-09-11T12:00:00Z',
    finished_at: null,
  },
}

describe('job profile report', () => {
  const dom = domTest()

  it('renders coverage, backlog, output tails, truncation, and both distributions', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(report)))
    await dom.render(<JobProfilesPage />)
    const text = dom.text()
    for (const value of [
      'Profiled jobs',
      'Superseded',
      'Run remaining',
      'Output p95',
      'Output p99',
      'Output max',
      '2 truncated',
      'Role families',
      'Software engineering',
      'Career stages',
      'Entry level',
      'Finish reasons',
      'Max output tokens',
    ]) {
      expect(text).toContain(value)
    }
  })

  it('queues a manual run and refreshes the report', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(Response.json(report))
      .mockResolvedValueOnce(Response.json({ task_id: 43 }))
      .mockResolvedValueOnce(Response.json(report))
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<JobProfilesPage />)
    await dom.click('Run now')
    expect(fetcher.mock.calls[1][1]).toMatchObject({ method: 'POST' })
    expect(fetcher).toHaveBeenCalledTimes(3)
  })

  it('distinguishes empty and failed reports', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        Response.json({
          ...report,
          classifications: 0,
          distinct_jobs: 0,
          role_families: [],
          career_stages: [],
        }),
      ),
    )
    await dom.render(<JobProfilesPage />)
    expect(dom.text()).toContain('No current job profiles yet')
  })

  it('does not present a failed read as an empty population', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(null, { status: 500 })),
    )
    await dom.render(<JobProfilesPage />)
    expect(dom.text()).toContain('Could not load job profile report')
    expect(dom.text()).not.toContain('No current job profiles yet')
  })
})
