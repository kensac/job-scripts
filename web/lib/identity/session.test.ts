// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('next/server', () => ({ connection: async () => {} }))
vi.mock('next/headers', () => ({
  headers: async () => new Headers({ cookie: 'jt_session=s1; other=2' }),
}))

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
})

async function sessionFor(response: () => Promise<Response>) {
  vi.stubEnv('JOBTRACKER_API_URL', 'http://api.test/')
  const fetcher = vi.fn(response)
  vi.stubGlobal('fetch', fetcher)
  const { currentSession } = await import('./session')
  return { session: await currentSession(), fetcher }
}

describe('currentSession', () => {
  it('asks the API with the request session cookie', async () => {
    const { session, fetcher } = await sessionFor(async () =>
      Response.json({
        user: { id: 7, email: 'a@b.test', name: 'A', is_admin: true },
      }),
    )
    expect(session).toEqual({
      kind: 'signed-in',
      user: { id: 7, email: 'a@b.test', name: 'A', is_admin: true },
    })
    const [url, init] = fetcher.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ]
    expect(url).toBe('http://api.test/v1/auth/session')
    expect((init.headers as Record<string, string>).cookie).toBe(
      'jt_session=s1',
    )
  })

  it('is signed out only when the API says 401', async () => {
    const { session } = await sessionFor(
      async () => new Response(null, { status: 401 }),
    )
    expect(session.kind).toBe('signed-out')
  })

  it('reports an API failure as unavailable, never as signed out', async () => {
    const down = await sessionFor(async () => {
      throw new TypeError('fetch failed')
    })
    expect(down.session.kind).toBe('unavailable')
    vi.resetModules()
    const broken = await sessionFor(
      async () => new Response('{}', { status: 500 }),
    )
    expect(broken.session.kind).toBe('unavailable')
  })

  it('does not grant admin unless the API says so', async () => {
    const { session } = await sessionFor(async () =>
      Response.json({ user: { id: 7, email: 'a@b.test' } }),
    )
    expect(session.kind === 'signed-in' && session.user.is_admin).toBe(false)
  })
})
