// @vitest-environment jsdom
import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { SetupChecklist, type InstanceSetup, type SetupItem } from './checklist'

function item(over: Partial<SetupItem> & Pick<SetupItem, 'key'>): SetupItem {
  return {
    status: 'done',
    required: true,
    where: 'admin',
    detail: `${over.key} detail`,
    fix: null,
    href: null,
    ...over,
  }
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })

const fresh: InstanceSetup = {
  ready: false,
  items: [
    item({
      key: 'public_url',
      status: 'todo',
      where: 'environment',
      detail: 'The instance has no address.',
      fix: 'Set JOBTRACKER_PUBLIC_URL in .env.',
    }),
    item({ key: 'spend_cap', href: '/admin/config?q=weekly_spend_cap_usd' }),
    item({
      key: 'sources',
      status: 'todo',
      detail: 'No source is switched on.',
      fix: 'Add the starter catalog.',
      href: '/admin/sources',
    }),
    item({
      key: 'mailbox',
      required: false,
      status: 'attention',
      where: 'account',
      fix: 'Connect the mailbox again.',
      href: '/settings',
    }),
  ],
}

function links(): string[] {
  return Array.from(document.querySelectorAll('a')).map(
    (a) => a.getAttribute('href') ?? '',
  )
}

describe('the setup checklist', () => {
  const dom = domTest()

  it('renders what the server says is left, and how to fix it', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(json(fresh))),
    )
    await dom.render(<SetupChecklist />)
    const text = dom.text()
    expect(text).toContain('2 needed items left')
    expect(text).toContain('Public address')
    expect(text).toContain('Set JOBTRACKER_PUBLIC_URL in .env.')
    expect(text).toContain('In .env')
    expect(text).toContain('Optional')
    expect(text).toContain('Connect the mailbox again.')
    expect(
      document.querySelector('[aria-label="Needs attention"]'),
    ).not.toBeNull()
    expect(links()).toContain('/settings')
    expect(links()).toContain('/admin/config?q=weekly_spend_cap_usd')
  })

  it('says so when the instance is ready', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve(
          json({ ready: true, items: [item({ key: 'worker' })] }),
        ),
      ),
    )
    await dom.render(<SetupChecklist />)
    expect(dom.text()).toContain('This instance has everything it needs.')
    expect(dom.text()).not.toContain('items left')
  })

  it('shows a failed read as an error, never as an empty list', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve(
          json(
            { detail: { code: 'FORBIDDEN', message: 'admin group required' } },
            403,
          ),
        ),
      ),
    )
    await dom.render(<SetupChecklist />)
    expect(dom.text()).toContain('admin group required')
    expect(dom.text()).not.toContain('Needed')
  })

  it('adds the starter catalog and reads the checklist again', async () => {
    const after: InstanceSetup = {
      ready: false,
      items: [item({ key: 'sources', detail: '40 sources switched on.' })],
    }
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(json(fresh))
      .mockResolvedValueOnce(json({ bundle: 'Starter catalog', entries: [] }))
      .mockResolvedValueOnce(json(after))
    vi.stubGlobal('fetch', fetch)
    await dom.render(<SetupChecklist />)
    await dom.click('Add the starter catalog')
    await act(async () => {})
    expect(fetch.mock.calls[1][0]).toMatch(
      /\/api\/v1\/admin\/sources\/starter-catalog$/,
    )
    expect(fetch.mock.calls[1][1].method).toBe('POST')
    expect(dom.text()).toContain('40 sources switched on.')
  })
})
