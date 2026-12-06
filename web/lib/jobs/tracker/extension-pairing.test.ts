import { describe, expect, it } from 'vitest'
import {
  readExtensionMessage,
  requestOrigin,
  tokenName,
  unencrypted,
} from './extension-pairing'

const win = { location: { origin: 'https://site.example' } } as Window

const from = (data: unknown, over: Partial<MessageEvent> = {}) =>
  readExtensionMessage(
    { source: win, origin: 'https://site.example', data, ...over },
    win,
  )

describe('readExtensionMessage', () => {
  it('reads the status the bridge posts', () => {
    expect(
      from({
        source: 'job-tracker-apply',
        type: 'status',
        installed: true,
        version: '0.5.0',
        connected: true,
        paired: true,
        signedIn: false,
      }),
    ).toEqual({
      type: 'status',
      version: '0.5.0',
      connected: true,
      paired: true,
      signedIn: false,
      error: null,
    })
  })

  it('says an accepted state it was not told is unknown', () => {
    const msg = from({ source: 'job-tracker-apply', type: 'status' })
    expect(msg).toMatchObject({
      connected: false,
      paired: false,
      signedIn: null,
    })
  })

  it('reads each pairing outcome and nothing else', () => {
    for (const outcome of ['opened', 'refused', 'paired', 'declined']) {
      expect(
        from({ source: 'job-tracker-apply', type: 'pair', outcome }),
      ).toEqual({ type: 'pair', outcome, error: null })
    }
    expect(
      from({ source: 'job-tracker-apply', type: 'pair', outcome: 'maybe' }),
    ).toBeNull()
  })

  it('ignores the page itself, other windows and other origins', () => {
    const status = { source: 'job-tracker-apply', type: 'status' }
    expect(from({ source: 'job-tracker-setup', type: 'status' })).toBeNull()
    expect(from(status, { source: null })).toBeNull()
    expect(from(status, { origin: 'https://evil.example' })).toBeNull()
    expect(from(null)).toBeNull()
  })
})

describe('tokenName', () => {
  const day = new Date('2026-12-05T12:00:00Z')

  it('names the platform and the day', () => {
    expect(
      tokenName(
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/140.0',
        day,
      ),
    ).toBe('Extension in Chrome on macOS, 2026-12-05')
    expect(tokenName('Mozilla/5.0 (X11; CrOS x86_64 14541.0.0)', day)).toBe(
      'Extension in Chrome on ChromeOS, 2026-12-05',
    )
    expect(tokenName('', day)).toBe('Extension in Chrome, 2026-12-05')
  })
})

describe('requestOrigin', () => {
  const h = (init: Record<string, string>) => new Headers(init)

  it('prefers what the proxy in front said', () => {
    expect(
      requestOrigin(
        h({
          host: 'internal:3000',
          'x-forwarded-host': 'site.example',
          'x-forwarded-proto': 'https, http',
        }),
      ),
    ).toBe('https://site.example')
  })

  it('falls back to the Host, http only on loopback', () => {
    expect(requestOrigin(h({ host: 'localhost:3000' }))).toBe(
      'http://localhost:3000',
    )
    expect(requestOrigin(h({ host: 'site.example' }))).toBe(
      'https://site.example',
    )
  })

  it('refuses a host that is not one', () => {
    expect(requestOrigin(h({}))).toBeNull()
    expect(requestOrigin(h({ host: 'a.example/path' }))).toBeNull()
    expect(requestOrigin(h({ host: 'user@a.example' }))).toBeNull()
    expect(
      requestOrigin(h({ host: 'a.example', 'x-forwarded-proto': 'ftp' })),
    ).toBeNull()
  })
})

describe('unencrypted', () => {
  it('warns only for plain http off this machine', () => {
    expect(unencrypted({ protocol: 'http:', hostname: '192.168.1.5' })).toBe(
      true,
    )
    expect(unencrypted({ protocol: 'http:', hostname: 'localhost' })).toBe(
      false,
    )
    expect(unencrypted({ protocol: 'https:', hostname: 'site.example' })).toBe(
      false,
    )
  })
})
