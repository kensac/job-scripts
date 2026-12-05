// @vitest-environment jsdom
import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import {
  getJobOptions,
  getSettings,
  getStats,
  listJobsWindow,
  listViews,
} from '@/lib/jobs/tracker/client'
import type { TrackerSettings } from '@/lib/jobs/tracker/types'
import { JobsGrid } from './jobs-grid'

vi.mock('next/navigation', () => ({
  usePathname: () => '/',
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}))

vi.mock('@/lib/jobs/tracker/client', () => ({
  getJobOptions: vi.fn(),
  getSettings: vi.fn(),
  getStats: vi.fn(),
  listJobsWindow: vi.fn(),
  listSources: vi.fn(),
  listViews: vi.fn(),
  putSettings: vi.fn(),
  createView: vi.fn(),
  updateView: vi.fn(),
  deleteView: vi.fn(),
}))

const dom = domTest()

const settle = () => act(() => new Promise((r) => setTimeout(r, 50)))

it('the empty board clears every filter and reads the board again', async () => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
  vi.mocked(getJobOptions).mockResolvedValue({
    statuses: ['Applied'],
    sources: [],
  } as never)
  vi.mocked(getStats).mockResolvedValue({ by_status: [] } as never)
  vi.mocked(listViews).mockResolvedValue([])
  vi.mocked(getSettings).mockResolvedValue({
    column_layout: null,
    prefs: { tracker_filters: { source: 'greenhouse' } },
  } as unknown as TrackerSettings)
  vi.mocked(listJobsWindow).mockResolvedValue({
    rows: [],
    offset: 0,
    has_more: false,
    total: 0,
  } as never)

  await dom.render(<JobsGrid />)
  await settle()
  expect(dom.text()).toContain('No jobs match these filters.')
  const reads = vi.mocked(listJobsWindow).mock.calls.length
  expect(vi.mocked(listJobsWindow).mock.calls[reads - 1][0]).toMatchObject({
    source: 'greenhouse',
  })

  await dom.click('Clear filters')
  await settle()

  const calls = vi.mocked(listJobsWindow).mock.calls
  expect(calls.length).toBeGreaterThan(reads)
  expect(calls[calls.length - 1][0]).toMatchObject({
    source: undefined,
    statuses: [],
  })
})
