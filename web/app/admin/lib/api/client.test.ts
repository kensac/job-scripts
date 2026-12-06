import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('server-only', () => ({}))
vi.mock('@/lib/identity/upstream', () => ({
  apiBase: () => 'http://api.test',
  identityHeaders: async () => ({
    cookie: 'jt_session=abc',
    origin: 'http://web.test',
  }),
}))
const captureUpstreamFailure = vi.hoisted(() => vi.fn())
vi.mock('@/lib/server-telemetry', () => ({
  captureUpstreamFailure,
  UPSTREAM_TIMEOUT_MS: 1000,
}))

import { AdminApiError } from './client'
import { listInvites, revokeInvite } from './users'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('the typed admin client', () => {
  it("calls the API's own origin with the caller's session", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValue(Response.json({ rows: [], configured: true }))
    vi.stubGlobal('fetch', fetcher)
    await expect(listInvites()).resolves.toEqual({
      rows: [],
      configured: true,
    })
    const request = fetcher.mock.calls[0][0] as Request
    expect(request.url).toBe('http://api.test/v1/admin/invites')
    expect(request.headers.get('cookie')).toBe('jt_session=abc')
    expect(request.headers.get('origin')).toBe('http://web.test')
    expect(request.headers.get('authorization')).toBeNull()
  })

  it("keeps the API's refusal code, message and status", async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          Response.json(
            { detail: { code: 'FORBIDDEN', message: 'admins only' } },
            { status: 403 },
          ),
        ),
    )
    await expect(revokeInvite('a/b')).rejects.toMatchObject({
      code: 'FORBIDDEN',
      message: 'admins only',
      status: 403,
    })
  })

  it('reports a server failure with the path, not the query', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(Response.json({}, { status: 502 })),
    )
    await expect(listInvites()).rejects.toBeInstanceOf(AdminApiError)
    expect(captureUpstreamFailure).toHaveBeenCalledWith(
      expect.objectContaining({
        path: '/admin/invites',
        method: 'GET',
        status: 502,
      }),
    )
  })
})
