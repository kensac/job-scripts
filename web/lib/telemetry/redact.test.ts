import { describe, expect, it } from 'vitest'
import { redactProperties, redactUrl } from './redact'

describe('redact', () => {
  it('blanks a mailed token and keeps the rest of the URL', () => {
    expect(
      redactUrl('https://t.example/auth/reset-password?token=abc123&x=1'),
    ).toBe('https://t.example/auth/reset-password?token=[redacted]&x=1')
  })

  it('blanks a sign-on return in any property, however deep', () => {
    const out = redactProperties({
      $current_url: 'https://t.example/x?code=c1&state=s1',
      $set: { $initial_referrer: 'https://idp.example/cb?code=c2' },
      n: 3,
    })
    expect(out).toEqual({
      $current_url: 'https://t.example/x?code=[redacted]&state=[redacted]',
      $set: { $initial_referrer: 'https://idp.example/cb?code=[redacted]' },
      n: 3,
    })
  })

  it('leaves a word that merely ends in token alone', () => {
    expect(redactUrl('/settings?csrftoken=1')).toBe('/settings?csrftoken=1')
  })
})
