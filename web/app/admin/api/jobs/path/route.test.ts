import { expect, it, vi } from 'vitest'
import { NextRequest, NextResponse } from 'next/server'
import { GET } from './route'
import { AdminApiError, getJobPath } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: vi.fn(async () => null),
}))
vi.mock('@/auth', () => ({ auth: vi.fn() }))
vi.mock('@/lib/server-telemetry', () => ({}))
vi.mock('@/app/admin/lib/api', async (importActual) => ({
  ...(await importActual<typeof import('@/app/admin/lib/api')>()),
  getJobPath: vi.fn(),
}))

const request = (query: string) =>
  new NextRequest(`http://localhost/admin/api/jobs/path${query}`)

it('refuses anyone who is not an admin before reading the path', async () => {
  vi.mocked(requireJobScriptsAdmin).mockResolvedValueOnce(
    NextResponse.json({ error: 'forbidden' }, { status: 403 }),
  )
  expect((await GET(request('?url=x'))).status).toBe(403)
  expect(getJobPath).not.toHaveBeenCalled()
})

it('needs the posting url', async () => {
  expect((await GET(request(''))).status).toBe(400)
})

it('returns the path for the posting', async () => {
  vi.mocked(getJobPath).mockResolvedValueOnce({
    job_id: 1,
    url: 'https://example.com/1',
    title: null,
    source: 's',
    steps: [],
    consumers: [],
  })
  const response = await GET(request('?url=https%3A%2F%2Fexample.com%2F1'))
  expect(response.status).toBe(200)
  expect(getJobPath).toHaveBeenCalledWith('https://example.com/1', null)
})

it('forwards a numeric board_user and drops anything else', async () => {
  vi.mocked(getJobPath).mockResolvedValue({
    job_id: 1,
    url: 'u',
    title: null,
    source: 's',
    steps: [],
    consumers: [],
  })
  await GET(request('?url=u&board_user=7'))
  expect(getJobPath).toHaveBeenLastCalledWith('u', '7')
  await GET(request('?url=u&board_user=7%20OR%201'))
  expect(getJobPath).toHaveBeenLastCalledWith('u', null)
})

it("passes the API's refusal through with its status, not as a 500", async () => {
  vi.mocked(getJobPath).mockRejectedValueOnce(
    new AdminApiError('FORBIDDEN', 'admin group required', 403),
  )
  const response = await GET(request('?url=u'))
  expect(response.status).toBe(403)
  expect(await response.json()).toEqual({
    error: { code: 'FORBIDDEN', message: 'admin group required' },
  })
})
