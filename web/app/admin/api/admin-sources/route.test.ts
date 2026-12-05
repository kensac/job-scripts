import { beforeEach, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from './route'
import {
  getAdminSourceCounts,
  listAdminSourceNames,
  listAdminSources,
  listSourceGroupsAdmin,
} from '@/app/admin/lib/api'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: async () => null,
}))
vi.mock('@/app/admin/lib/api', () => ({
  AdminApiError: class extends Error {},
  getAdminSourceCounts: vi.fn(),
  listAdminSourceNames: vi.fn(),
  listAdminSources: vi.fn(),
  listSourceGroupsAdmin: vi.fn(),
}))
beforeEach(() => {
  vi.mocked(listAdminSources).mockResolvedValue({
    sources: [],
    adminShape: true,
  })
})
for (const suffix of ['', '?only=groups']) {
  it(`reports a bundle outage as a failed request (${suffix || 'catalog'})`, async () => {
    vi.mocked(listSourceGroupsAdmin).mockRejectedValueOnce(new Error('offline'))
    const response = await GET(
      new NextRequest(`http://localhost/admin/api/admin-sources${suffix}`),
    )
    expect(response.status).toBe(502)
    expect(await response.json()).not.toHaveProperty('groups', [])
  })
}
it('preserves a successful empty group list', async () => {
  vi.mocked(listSourceGroupsAdmin).mockResolvedValueOnce([])
  const response = await GET(
    new NextRequest('http://localhost/admin/api/admin-sources?only=groups'),
  )
  expect(response.status).toBe(200)
  expect(await response.json()).toEqual({ groups: [] })
})

it('answers the names shape with names alone', async () => {
  vi.mocked(listAdminSourceNames).mockResolvedValueOnce(['acme', 'ramp'])
  const response = await GET(
    new NextRequest('http://localhost/admin/api/admin-sources?only=names'),
  )
  expect(await response.json()).toEqual({ names: ['acme', 'ramp'] })
  expect(listAdminSources).not.toHaveBeenCalled()
})

it('answers the counts shape without reading the ledger', async () => {
  const counts = {
    sources: 3,
    active: 2,
    by_kind: { greenhouse: 2 },
    pulled_ok_24h: 1,
    stale: 0,
    failing: [{ name: 'acme', error: 'HTTP 403', at: null }],
    bundles: 1,
  }
  vi.mocked(getAdminSourceCounts).mockResolvedValueOnce(counts)
  const response = await GET(
    new NextRequest('http://localhost/admin/api/admin-sources?only=counts'),
  )
  expect(await response.json()).toEqual(counts)
  expect(listAdminSources).not.toHaveBeenCalled()
})
