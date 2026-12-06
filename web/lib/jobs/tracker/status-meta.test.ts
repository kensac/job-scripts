import { afterEach, describe, expect, it } from 'vitest'
import {
  forgetStatusMeta,
  isTerminalStatus,
  rememberStatusMeta,
  statusOutcome,
} from './status-meta'

afterEach(forgetStatusMeta)

describe('status meta', () => {
  it('falls back to the name-based rules before a registry arrives', () => {
    expect(isTerminalStatus('Accepted')).toBe(true)
    expect(statusOutcome('Accepted')).toBe('won')
    expect(isTerminalStatus('Rejected - Phone screen')).toBe(true)
    expect(statusOutcome('Rejected')).toBe('lost')
    expect(statusOutcome('No Longer Interested')).toBe('withdrawn')
    expect(isTerminalStatus('Interview')).toBe(false)
    expect(statusOutcome('Interview')).toBeNull()
  })

  it('reads the served registry once it has one', () => {
    rememberStatusMeta([
      { name: 'Ghosted', terminal: true, outcome: 'lost' },
      { name: 'Accepted', terminal: false, outcome: null },
    ])
    // A status the name rules never heard of.
    expect(isTerminalStatus('Ghosted')).toBe(true)
    expect(statusOutcome('Ghosted')).toBe('lost')
    // The server's word beats the name rule.
    expect(isTerminalStatus('Accepted')).toBe(false)
    expect(statusOutcome('Accepted')).toBeNull()
    // A name the registry did not list keeps the fallback.
    expect(isTerminalStatus('Rejected - Late')).toBe(true)
  })

  it('ignores an empty registry', () => {
    rememberStatusMeta([])
    expect(isTerminalStatus('Accepted')).toBe(true)
  })
})
