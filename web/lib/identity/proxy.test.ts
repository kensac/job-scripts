// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  downstreamHeaders,
  upstreamRequestHeaders,
  upstreamSignal,
} from './proxy'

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

describe('live feeds through the proxy', () => {
  it("carries a reconnect's Last-Event-ID, so the API can replay the gap", () => {
    const h = upstreamRequestHeaders(
      new Headers({ 'last-event-id': 'a1b2.17', cookie: 'jt_session=s' }),
      '/v1/events',
      ORIGIN,
    )
    expect(h.get('last-event-id')).toBe('a1b2.17')
  })

  it("passes the API's request not to buffer down to the browser", () => {
    const h = downstreamHeaders(
      new Headers({
        'content-type': 'text/event-stream',
        'cache-control': 'no-cache, no-transform',
        'x-accel-buffering': 'no',
      }),
    )
    expect(h.get('x-accel-buffering')).toBe('no')
    expect(h.get('cache-control')).toBe('no-cache, no-transform')
  })

  it('bounds an ordinary request whatever stage it is at', () => {
    vi.useFakeTimers()
    try {
      const { signal, answered } = upstreamSignal(
        '/v1/user/jobs',
        new AbortController().signal,
        1000,
      )
      answered()
      vi.advanceTimersByTime(1000)
      expect(signal.aborted).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })

  for (const path of ['/v1/events', '/v1/admin/events']) {
    it(`holds ${path} open past the bound once answered, until the browser leaves`, () => {
      vi.useFakeTimers()
      try {
        const browser = new AbortController()
        const { signal, answered } = upstreamSignal(path, browser.signal, 1000)
        answered()
        vi.advanceTimersByTime(10_000)
        expect(signal.aborted).toBe(false)
        browser.abort()
        expect(signal.aborted).toBe(true)
      } finally {
        vi.useRealTimers()
      }
    })
  }

  it('still times out a live feed the API never answers', () => {
    vi.useFakeTimers()
    try {
      const { signal } = upstreamSignal(
        '/v1/events',
        new AbortController().signal,
        1000,
      )
      vi.advanceTimersByTime(1000)
      expect(signal.aborted).toBe(true)
      expect((signal.reason as DOMException).name).toBe('TimeoutError')
    } finally {
      vi.useRealTimers()
    }
  })
})
