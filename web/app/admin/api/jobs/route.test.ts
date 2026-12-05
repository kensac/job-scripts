import { expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from './route'
import { listJobs } from '@/app/admin/lib/api'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: vi.fn(async () => null),
}))
vi.mock('@/app/admin/lib/api', () => ({
  adminErrorResponse: vi.fn(),
  listJobs: vi.fn(),
}))

it('forwards the cursor and passes the connection through', async () => {
  const connection = {
    nodes: [{ url: 'https://x.test/a' }],
    page_info: { end_cursor: 'next', has_next_page: true },
    total_count: 3,
    sorts: [{ key: 'company', dir: 'asc' }],
    sortable: ['company'],
  }
  vi.mocked(listJobs).mockResolvedValueOnce(connection as never)
  const response = await GET(
    new NextRequest(
      'http://localhost/admin/api/jobs?first=50&after=abc&sort=company&dir=asc&verdict=passed',
    ),
  )
  expect(listJobs).toHaveBeenCalledWith(
    expect.objectContaining({
      first: 50,
      after: 'abc',
      sort: 'company',
      dir: 'asc',
      verdict: 'passed',
    }),
  )
  expect(await response.json()).toEqual(connection)
})
