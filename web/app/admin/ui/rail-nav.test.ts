import { describe, expect, it } from 'vitest'
import { Inbox, Mail, Table2 } from 'lucide-react'
import { resolveActive, type RailItem } from './kit'

const NAV: RailItem[] = [
  { href: '/app', label: 'Board', icon: Table2, group: 'Tracker' },
  {
    href: '/app/threads',
    label: 'Mail',
    icon: Mail,
    group: 'Mail',
    pages: [
      { href: '/app/threads', label: 'Conversations' },
      { href: '/app/mail', label: 'All mail' },
      { href: '/app/mail/unmatched', label: 'Unmatched' },
    ],
  },
  { href: '/app/jobs', label: 'Jobs', icon: Inbox, group: 'Catalog' },
]

const at = (pathname: string) => {
  const { item, page } = resolveActive(NAV, pathname, '/app')
  return [item?.label ?? null, page?.label ?? null]
}

describe('resolveActive', () => {
  it('matches the root route exactly, never as a prefix', () => {
    expect(at('/app')).toEqual(['Board', null])
    expect(at('/app/unknown')).toEqual([null, null])
  })

  it('lights the entry and names the sub-page for each sibling route', () => {
    expect(at('/app/threads')).toEqual(['Mail', 'Conversations'])
    expect(at('/app/mail')).toEqual(['Mail', 'All mail'])
  })

  it('takes the longest matching page, so a nested route lights one', () => {
    expect(at('/app/mail/unmatched')).toEqual(['Mail', 'Unmatched'])
  })

  it('matches whole path segments only', () => {
    expect(at('/app/jobs/42')).toEqual(['Jobs', null])
    expect(at('/app/jobs-archive')).toEqual([null, null])
  })
})
