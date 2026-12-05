// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import ApplyPage from './page'
import {
  getApplyProblemReport,
  listApplyReports,
} from '@/lib/jobs/tracker/client'

const params = new URLSearchParams('tab=reports&report=40')
vi.mock('next/navigation', () => ({
  usePathname: () => '/apply',
  useSearchParams: () => params,
  useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/jobs/tracker/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/jobs/tracker/client')>()),
  listApplyReports: vi.fn(),
  getApplyProblemReport: vi.fn(),
}))

const dom = domTest()

// The capture is a browser's, not a shape this app controls: `control` is an
// object and the fill's answers sit beside the fields keyed by `key`.
it('renders a capture whose cells are objects, and reads resolved and filled by key', async () => {
  vi.mocked(listApplyReports).mockResolvedValue([
    {
      id: 40,
      url: 'https://jobs.ashbyhq.com/x/y',
      host: 'jobs.ashbyhq.com',
      note: 'auto: filled page 1',
      created_at: '2026-09-09T00:00:00Z',
      title: 'Apply',
      fields: 1,
    },
  ])
  vi.mocked(getApplyProblemReport).mockResolvedValue({
    id: 40,
    url: 'https://jobs.ashbyhq.com/x/y',
    host: 'jobs.ashbyhq.com',
    note: 'auto: filled page 1',
    created_at: '2026-09-09T00:00:00Z',
    page: {
      title: 'Apply',
      fields: [
        {
          key: '_systemfield_name',
          label: 'Name',
          kind: 'text',
          options: [],
          current: 'Kanishk Sachdev',
          control: { tag: 'INPUT', type: 'text', id: '_systemfield_name' },
        },
      ],
      resolved: { fields: [{ key: '_systemfield_name', value: 'Kanishk S' }] },
      filled: { _systemfield_name: { ok: true, value: 'Kanishk Sachdev' } },
    },
  })

  await dom.render(<ApplyPage />)

  const text = dom.text()
  expect(text).toContain('"tag":"INPUT"')
  expect(text).toContain('Kanishk S')
  expect(text).not.toContain('Something went wrong')
})
