import { describe, expect, it } from 'vitest'
import { PROJECT_CONTACT, PROJECT_POLICY, securityTxt } from './security-txt'

const now = new Date('2026-12-05T00:00:00Z')

describe('security.txt', () => {
  it('sends reports to the project when the operator names no contact', () => {
    const txt = securityTxt({
      contact: undefined,
      publicUrl: undefined,
      basePath: '',
      now,
    })
    expect(txt).toContain(`Contact: ${PROJECT_CONTACT}\n`)
    expect(txt).toContain(`Policy: ${PROJECT_POLICY}\n`)
    expect(txt).toContain('Expires: 2027-06-03T00:00:00.000Z\n')
    expect(txt).not.toContain('Canonical')
  })

  it("lists each of the operator's contacts, and the canonical URL", () => {
    const txt = securityTxt({
      contact: 'mailto:security@example.com, https://example.com/report',
      publicUrl: 'https://tracker.example.com',
      basePath: '',
      now,
    })
    expect(txt).toContain('Contact: mailto:security@example.com\n')
    expect(txt).toContain('Contact: https://example.com/report\n')
    expect(txt).not.toContain(PROJECT_CONTACT)
    expect(txt).toContain(
      'Canonical: https://tracker.example.com/.well-known/security.txt\n',
    )
  })

  it('states no canonical URL under a base path', () => {
    const txt = securityTxt({
      contact: undefined,
      publicUrl: 'https://example.com/jobs',
      basePath: '/jobs',
      now,
    })
    expect(txt).not.toContain('Canonical')
  })
})
