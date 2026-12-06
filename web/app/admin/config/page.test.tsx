// @vitest-environment jsdom
import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import ConfigPage from './page'

vi.mock('next/navigation', () => ({
  usePathname: () => '/admin/config',
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
// History owns its request and is exercised independently.
vi.mock('../components/config-history', () => ({ ConfigHistory: () => null }))

/** Four keys standing for the row shapes: a basic switch, a basic number
 *  with a unit and bounds sitting off its default, a paragraph whose
 *  editor is folded away, and an advanced number. */
const payload = {
  config: {
    signups_enabled: true,
    board_refresh_minutes: 9,
    application_draft_instructions: 'Answer plainly.',
    verify_new_per_cycle: 25,
  },
  keys: {
    signups_enabled: {
      type: 'bool',
      kind: 'value',
      section: 'Access',
      group: 'Sign-in',
      label: 'Open signups',
      default: true,
      help: 'Whether brand-new people can create tracker accounts. Existing users get in either way.',
      choices: [],
      unit: null,
      minimum: null,
      maximum: null,
      tier: 'basic',
    },
    board_refresh_minutes: {
      type: 'int',
      kind: 'value',
      section: 'Boards',
      label: 'Board refresh interval',
      default: 3,
      help: 'Minutes between recomputes of every board.',
      choices: [],
      unit: 'minutes',
      minimum: 1,
      maximum: 240,
      tier: 'basic',
    },
    application_draft_instructions: {
      type: 'str',
      kind: 'text',
      section: 'Applications',
      label: 'Answer drafting instructions',
      // Equal to the stored value: this row is unchanged.
      default: 'Answer plainly.',
      help: 'The rules the model drafts answers under.',
      choices: [],
      tier: 'basic',
    },
    verify_new_per_cycle: {
      type: 'int',
      kind: 'value',
      section: 'Catalog',
      label: 'New postings verified per cycle',
      default: 500,
      help: 'Postings the hourly verification reads per cycle.',
      choices: [],
      minimum: 1,
      tier: 'advanced',
    },
  },
}

const served = () => vi.fn().mockResolvedValue(Response.json(payload))

function inputNamed(label: string): HTMLInputElement {
  const el = document.querySelector<HTMLInputElement>(
    `input[aria-label="${label}"]`,
  )
  if (!el) throw new Error(`Missing input: ${label}`)
  return el
}

async function typeInto(label: string, value: string) {
  const el = inputNamed(label)
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    'value',
  )?.set
  await act(async () => {
    setter?.call(el, value)
    el.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

const SEARCH = 'Search settings by name, key or help'

describe('the config page', () => {
  const dom = domTest()

  it('shows the basic settings under their labels and keeps the advanced ones back', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    const text = dom.text()
    expect(text).toContain('Open signups')
    expect(text).toContain('Board refresh interval')
    expect(text).toContain('Sign-in')
    expect(text).not.toContain('New postings verified per cycle')
    expect(text).toContain('1 advanced setting is hidden')
  })

  it('shows the advanced settings on request and remembers the choice', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    await dom.click('Show advanced')
    expect(dom.text()).toContain('New postings verified per cycle')
    expect(window.localStorage.getItem('job-scripts:config-advanced')).toBe('1')
  })

  it('lists only what differs from the default under Changed, advanced included', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    const changed = Array.from(document.querySelectorAll('button')).find((b) =>
      b.textContent?.startsWith('Changed'),
    )
    await act(async () => changed?.click())
    const text = dom.text()
    expect(text).toContain('Board refresh interval')
    expect(text).toContain('New postings verified per cycle')
    expect(text).not.toContain('Answer drafting instructions')
  })

  it('searches labels, keys and help, across tiers', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    await typeInto(SEARCH, 'verify_new')
    expect(dom.text()).toContain('New postings verified per cycle')
    expect(dom.text()).not.toContain('Open signups')
    await typeInto(SEARCH, 'recomputes')
    expect(dom.text()).toContain('Board refresh interval')
  })

  it('opens searched for the setting a link names', async () => {
    window.history.replaceState(null, '', '/admin/config?q=signups_enabled')
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    expect(inputNamed(SEARCH).value).toBe('signups_enabled')
    expect(dom.text()).toContain('Open signups')
    expect(dom.text()).not.toContain('Board refresh interval')
    window.history.replaceState(null, '', '/admin/config')
  })

  it('puts a section nav before the list', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    const nav = document.querySelector('nav[aria-label="Sections"]')
    const links = Array.from(nav?.querySelectorAll('a') ?? []).map((a) =>
      a.getAttribute('href'),
    )
    expect(links).toEqual([
      '#config-access',
      '#config-boards',
      '#config-applications',
    ])
    expect(document.getElementById('config-boards')).not.toBeNull()
  })

  it('shows a number with its unit and what it amounts to', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    const input = inputNamed('Board refresh interval')
    expect(input.type).toBe('number')
    expect(input.min).toBe('1')
    expect(input.max).toBe('240')
    expect(dom.text()).toContain('minutes')
  })

  it('refuses an out-of-bounds number at the field without a request', async () => {
    const fetcher = served()
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<ConfigPage />)
    await typeInto('Board refresh interval', '0')
    await dom.click('Save')
    expect(fetcher).toHaveBeenCalledTimes(1)
    expect(dom.text()).toContain('Enter 1 or more.')
    const input = inputNamed('Board refresh interval')
    expect(input.value).toBe('0')
    expect(input.getAttribute('aria-invalid')).toBe('true')
  })

  it("says the API's refusal under the field and keeps what was typed", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(Response.json(payload))
      .mockResolvedValueOnce(
        Response.json(
          {
            error: {
              message: 'board_refresh_minutes: Input should be less than 61',
            },
          },
          { status: 400 },
        ),
      )
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<ConfigPage />)
    await typeInto('Board refresh interval', '200')
    await dom.click('Save')
    expect(dom.text()).toContain('Not saved: Input should be less than 61')
    expect(inputNamed('Board refresh interval').value).toBe('200')
  })

  it('saves a typed number as a number', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(Response.json(payload))
      .mockResolvedValueOnce(
        Response.json({ key: 'board_refresh_minutes', value: 12 }),
      )
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<ConfigPage />)
    await typeInto('Board refresh interval', '12')
    await dom.click('Save')
    expect(JSON.parse(String(fetcher.mock.calls[1][1].body))).toEqual({
      key: 'board_refresh_minutes',
      value: 12,
    })
    expect(inputNamed('Board refresh interval').value).toBe('12')
  })

  it('shows the derivation behind the row rather than in it', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    expect(dom.text()).toContain(
      'Whether brand-new people can create tracker accounts.',
    )
    expect(dom.text()).not.toContain('Existing users get in either way.')
  })

  it('keeps a paragraph editor folded until it is asked for', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    expect(dom.text()).toContain('15 characters')
    expect(document.querySelector('textarea')).toBeNull()
    await dom.click('Edit')
    expect(document.querySelector('textarea')?.value).toBe('Answer plainly.')
  })

  it('resets a changed key to the default the API served', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(Response.json(payload))
      .mockResolvedValueOnce(
        Response.json({ key: 'board_refresh_minutes', value: 3 }),
      )
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<ConfigPage />)
    await dom.click('Reset to default')
    await dom.click('Reset?')
    expect(fetcher).toHaveBeenCalledTimes(2)
    expect(JSON.parse(String(fetcher.mock.calls[1][1].body))).toEqual({
      key: 'board_refresh_minutes',
      value: 3,
    })
  })

  it('says the settings failed rather than that there are none', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(null, { status: 500 })),
    )
    await dom.render(<ConfigPage />)
    expect(dom.text()).not.toContain('No setting matches')
    expect(dom.text().toLowerCase()).toContain('settings')
  })
})
