import { beforeEach, expect, it, vi } from 'vitest'
import { GET, POST } from './route'
import { getJobProfileReport, runJobProfiles } from '@/app/admin/lib/api'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: vi.fn().mockResolvedValue(null),
}))
vi.mock('@/app/admin/lib/api', () => ({
  AdminApiError: class extends Error {},
  getJobProfileReport: vi.fn(),
  runJobProfiles: vi.fn(),
}))

beforeEach(() => vi.clearAllMocks())

it('proxies the typed report', async () => {
  vi.mocked(getJobProfileReport).mockResolvedValue({} as never)
  const response = await GET()
  expect(response.status).toBe(200)
  expect(getJobProfileReport).toHaveBeenCalledOnce()
})

it('proxies the idempotent run admission', async () => {
  vi.mocked(runJobProfiles).mockResolvedValue({ task_id: 9 })
  const response = await POST()
  expect(response.status).toBe(200)
  expect(await response.json()).toEqual({ task_id: 9 })
})
