import { describe, expect, it } from 'vitest'
import { parseColumnPrefs } from './columns'
import { COLUMNS } from './job-rows'

const ALL = COLUMNS.map((c) => c.key)

describe('parseColumnPrefs', () => {
  it('falls back to the default layout on a missing, malformed or oversized cookie', () => {
    const defaults = { order: ALL, hidden: [] }
    expect(parseColumnPrefs(undefined)).toEqual(defaults)
    expect(parseColumnPrefs('{not json')).toEqual(defaults)
    expect(parseColumnPrefs('null')).toEqual(defaults)
    expect(parseColumnPrefs('"x"'.padEnd(2000, ' '))).toEqual(defaults)
  })

  it('drops unknown and duplicate keys and appends columns the layout lacks', () => {
    const prefs = parseColumnPrefs(
      JSON.stringify({
        order: ['title', 'nope', 'title', 'company', 7],
        hidden: ['comp', '__proto__'],
      }),
    )
    expect(prefs.order.slice(0, 2)).toEqual(['title', 'company'])
    expect([...prefs.order].sort()).toEqual([...ALL].sort())
    expect(prefs.hidden).toEqual(['comp'])
  })

  it('forgets the Source column a layout saved before it was withdrawn', () => {
    const prefs = parseColumnPrefs(
      JSON.stringify({
        order: ['source', 'title', 'company'],
        hidden: ['source', 'comp'],
      }),
    )
    expect(prefs.order).not.toContain('source')
    expect(prefs.order.slice(0, 2)).toEqual(['title', 'company'])
    expect(prefs.hidden).toEqual(['comp'])
  })
})
