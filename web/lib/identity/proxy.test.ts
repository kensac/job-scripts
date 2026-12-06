// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest'
import { downstreamHeaders, upstreamRequestHeaders } from './proxy'

const ORIGIN = new URL('https://tracker.example/api/v1/user/jobs')

afterEach(() => vi.unstubAllEnvs())

describe('upstreamRequestHeaders', () => {
  it("carries a single sign-on flow's cookie beside the session", () => {
    const h = upstreamRequestHeaders(
      new Headers({ cookie: 'jt_oidc=f1; ph_x=1; jt_session=s1' }),
      '/v1/auth/oidc/google/callback',
      ORIGIN,
    )
    expect(h.get('cookie')).toBe('jt_oidc=f1; jt_session=s1')
  })

  const incoming = new Headers({
    cookie: 'ph_x=1; jt_session=abc.def; theme=dark',
    authorization: 'Bearer t',
    'content-type': 'application/json',
    'accept-encoding': 'gzip',
    'if-none-match': '"v1"',
    'x-forwarded-for': '203.0.113.9',
    'x-csrf-token': 'c1',
    origin: 'https://tracker.example',
    host: 'tracker.example',
  })

  it('carries only the session cookie to a private route', () => {
    const cookieOnly = new Headers(incoming)
    cookieOnly.delete('authorization')
    const h = upstreamRequestHeaders(cookieOnly, '/v1/user/jobs', ORIGIN)
    expect(h.get('cookie')).toBe('jt_session=abc.def')
    expect(h.get('authorization')).toBeNull()
    expect(h.get('content-type')).toBe('application/json')
    expect(h.get('if-none-match')).toBe('"v1"')
    expect(h.get('accept-encoding')).toBeNull()
    expect(h.get('x-forwarded-for')).toBe('203.0.113.9')
    expect(h.get('x-forwarded-host')).toBe('tracker.example')
    expect(h.get('x-forwarded-proto')).toBe('https')
    expect(h.get('origin')).toBe('https://tracker.example')
    expect(h.get('x-csrf-token')).toBe('c1')
  })

  it('carries no identity at all to a public route', () => {
    const h = upstreamRequestHeaders(
      incoming,
      '/v1/public/job-lists/tech',
      ORIGIN,
    )
    expect(h.get('cookie')).toBeNull()
    expect(h.get('authorization')).toBeNull()
    expect(h.get('if-none-match')).toBe('"v1"')
  })

  it('passes a bearer token through unchanged, with no cookie or dev identity', () => {
    vi.stubEnv('NODE_ENV', 'development')
    vi.stubEnv('JOBTRACKER_DEV_SERVICE_TOKEN', 'dev-token')
    vi.stubEnv('JOBTRACKER_DEV_USER_SUB', 'corpus-user-0')
    vi.stubEnv('JOBTRACKER_DEV_USER_EMAIL', 'user0@corpus.invalid')
    const bearer = new Headers({
      authorization: 'Bearer jt_abcdefghijklmnop',
      cookie: 'jt_session=abc.def',
      'content-type': 'application/json',
    })
    const h = upstreamRequestHeaders(bearer, '/v1/user/settings', ORIGIN)
    expect(h.get('authorization')).toBe('Bearer jt_abcdefghijklmnop')
    expect(h.get('content-type')).toBe('application/json')
    expect(h.get('cookie')).toBeNull()
    expect(h.get('x-service-token')).toBeNull()
    expect(h.get('x-user-sub')).toBeNull()
  })

  it('sends the dev identity to a request without a bearer token', () => {
    vi.stubEnv('NODE_ENV', 'development')
    vi.stubEnv('JOBTRACKER_DEV_SERVICE_TOKEN', 'dev-token')
    vi.stubEnv('JOBTRACKER_DEV_USER_SUB', 'corpus-user-0')
    vi.stubEnv('JOBTRACKER_DEV_USER_EMAIL', 'user0@corpus.invalid')
    const h = upstreamRequestHeaders(
      new Headers({ cookie: 'jt_session=abc.def' }),
      '/v1/user/settings',
      ORIGIN,
    )
    expect(h.get('x-service-token')).toBe('dev-token')
  })

  it('never sends a service token from a production build', () => {
    vi.stubEnv('NODE_ENV', 'production')
    vi.stubEnv('JOBTRACKER_DEV_SERVICE_TOKEN', 'dev-token')
    vi.stubEnv('JOBTRACKER_DEV_USER_SUB', 'corpus-user-0')
    vi.stubEnv('JOBTRACKER_DEV_USER_EMAIL', 'user0@corpus.invalid')
    const h = upstreamRequestHeaders(incoming, '/v1/user/jobs', ORIGIN)
    expect(h.get('x-service-token')).toBeNull()
  })
})

describe('downstreamHeaders', () => {
  it('passes every cookie the API sets and drops the encoding fetch undid', () => {
    const upstream = new Headers({
      'content-type': 'application/json',
      'content-encoding': 'gzip',
      'content-length': '12',
      etag: '"v2"',
    })
    upstream.append('set-cookie', 'jt_session=new; Path=/; HttpOnly')
    upstream.append('set-cookie', 'jt_csrf=x; Path=/')
    const h = downstreamHeaders(upstream)
    expect(h.getSetCookie()).toEqual([
      'jt_session=new; Path=/; HttpOnly',
      'jt_csrf=x; Path=/',
    ])
    expect(h.get('content-encoding')).toBeNull()
    expect(h.get('content-length')).toBeNull()
    expect(h.get('etag')).toBe('"v2"')
    expect(h.get('cache-control')).toBe('no-store')
  })
})
