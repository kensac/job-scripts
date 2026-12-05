import { describe, expect, it } from 'vitest'
import { createWindowRequests } from './window-requests'

describe('board window requests', () => {
  it('allows concurrent pages but rejects an older response for the same page', () => {
    const requests = createWindowRequests()
    const oldFirst = requests.begin('A', 0)
    const nextPage = requests.begin('A', 100)
    const first = requests.begin('A', 0)
    expect(oldFirst()).toBe(false)
    expect(nextPage()).toBe(true)
    expect(first()).toBe(true)
  })

  it('rejects old results even when the user returns to the original filters', () => {
    const requests = createWindowRequests()
    const oldA = requests.begin('A', 0)
    const b = requests.begin('B', 0)
    const newA = requests.begin('A', 0)
    expect(oldA()).toBe(false)
    expect(b()).toBe(false)
    expect(newA()).toBe(true)
  })

  it('invalidates pending successes and failures immediately on refresh or teardown', () => {
    const requests = createWindowRequests()
    const pending = requests.begin('A', 0)
    requests.invalidate()
    expect(pending()).toBe(false)
    const refreshed = requests.begin('A', 0)
    expect(refreshed()).toBe(true)
    expect(pending()).toBe(false)
  })

  it('runs afterReads once every read on the wire has landed', () => {
    const requests = createWindowRequests()
    const ran: string[] = []
    requests.afterReads(() => ran.push('idle'))
    expect(ran).toEqual(['idle'])
    requests.begin('A', 0)
    requests.begin('A', 100)
    requests.afterReads(() => ran.push('settled'))
    requests.end()
    expect(ran).toEqual(['idle'])
    requests.end()
    expect(ran).toEqual(['idle', 'settled'])
    requests.end()
    requests.begin('A', 0)
    requests.afterReads(() => ran.push('again'))
    requests.end()
    expect(ran).toEqual(['idle', 'settled', 'again'])
  })
})
