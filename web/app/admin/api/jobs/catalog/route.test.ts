import { expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from './route'
import { AdminApiError, listCatalogJobs } from '@/app/admin/lib/api'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: vi.fn(async () => null),
}))
vi.mock('@/app/admin/lib/api', () => ({
  AdminApiError: class extends Error {
    constructor(
      readonly code: string,
      message: string,
      readonly status: number,
    ) {
      super(message)
    }
  },
  listCatalogJobs: vi.fn(),
}))

it('passes a refused column filter through as the 422 the page reads', async () => {
  vi.mocked(listCatalogJobs).mockRejectedValueOnce(
    new AdminApiError('INVALID_FILTER', 'notes is not a catalog field', 422),
  )
  const response = await GET(
    new NextRequest('http://localhost/admin/api/jobs/catalog?column_filters=x'),
  )
  expect(response.status).toBe(422)
  expect(await response.json()).toEqual({
    detail: { code: 'INVALID_FILTER', message: 'notes is not a catalog field' },
  })
})
