// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthError, safeNext, signIn, ssoStartUrl } from './client'

afterEach(() => vi.unstubAllGlobals())

describe('safeNext', () => {
  it('keeps a path in this app', () => {
    expect(safeNext('/inbox?x=1')).toBe('/inbox?x=1')
    expect(safeNext('/jobs/42#notes')).toBe('/jobs/42#notes')
  })

  it('sends anything else to the board', () => {
    for (const raw of [
      null,
      '',
      'https://evil.example',
      '//evil.example',
      '/\\evil.example',
      '/\t/evil.example',
      '/\n/evil.example',
      '/ /evil.example',
      // Dot-segments that resolve to two leading slashes, another host.
      '/..//evil.example',
      '/.//evil.example',
      '/a/..//evil.example',
      '/%2e%2e//evil.example',
    ]) {
      expect(safeNext(raw)).toBe('/')
    }
  })
})

describe('ssoStartUrl', () => {
  it("starts at the API's own path through the proxy, coming back to next", () => {
    expect(
      ssoStartUrl(
        {
          id: 'google',
          name: 'Google',
          start_path: '/v1/auth/oidc/google/start',
        },
        '/inbox',
        null,
      ),
    ).toBe('/api/v1/auth/oidc/google/start?return_to=%2Finbox')
  })

  it('carries an invitation to the provider start', () => {
    expect(
      ssoStartUrl(
        {
          id: 'google',
          name: 'Google',
          start_path: '/v1/auth/oidc/google/start',
        },
        '/',
        'inv-token',
      ),
    ).toBe('/api/v1/auth/oidc/google/start?return_to=%2F&invite=inv-token')
  })
})

describe('refusals', () => {
  it('carries the code the API refused with', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json(
          {
            detail: {
              code: 'INVALID_CREDENTIALS',
              message: 'email or password is wrong',
            },
          },
          { status: 401 },
        ),
      ),
    )
    const err = await signIn({ email: 'a@example.com', password: 'x' }).catch(
      (e: unknown) => e,
    )
    expect(err).toBeInstanceOf(AuthError)
    expect((err as AuthError).code).toBe('INVALID_CREDENTIALS')
    expect((err as AuthError).status).toBe(401)
  })

  it('names the field a validation failure is about', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json(
          {
            detail: [
              {
                loc: ['body', 'new_password'],
                msg: 'String should have at least 8 characters',
              },
            ],
          },
          { status: 422 },
        ),
      ),
    )
    const err = (await signIn({ email: 'a', password: 'b' }).catch(
      (e: unknown) => e,
    )) as AuthError
    expect(err.code).toBe('INVALID')
    expect(err.message).toBe(
      'new password: string should have at least 8 characters',
    )
  })

  it('says an unreachable tracker is unreachable', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed')
      }),
    )
    const err = (await signIn({ email: 'a', password: 'b' }).catch(
      (e: unknown) => e,
    )) as AuthError
    expect(err.code).toBe('NETWORK')
  })
})
