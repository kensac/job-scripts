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

/** Three keys standing for the three row shapes: a switch, a typed
 *  number sitting off its default, and a paragraph whose editor is
 *  folded away. */
const payload = {
  config: {
    signups_enabled: true,
    board_refresh_minutes: 9,
    application_draft_instructions: 'Answer plainly.',
  },
  keys: {
    signups_enabled: {
      type: 'bool',
      kind: 'value',
      section: 'Access',
      default: true,
      help: 'Whether brand-new people can create tracker accounts. Existing users get in either way.',
      choices: [],
    },
    board_refresh_minutes: {
      type: 'int',
      kind: 'value',
      section: 'Boards',
      default: 3,
      help: 'Minutes between recomputes of every board.',
      choices: [],
    },
    application_draft_instructions: {
      type: 'str',
      kind: 'text',
      section: 'Applications',
      // Equal to the stored value: this row is unchanged, so the one
      // "changed" marker in the page belongs to the number below.
      default: 'Answer plainly.',
      help: 'The rules the model drafts answers under.',
      choices: [],
    },
  },
}

const served = () => vi.fn().mockResolvedValue(Response.json(payload))

function typeInto(label: string, value: string) {
  const el = document.querySelector<HTMLInputElement>(
    `input[aria-label="${label}"]`,
  )
  if (!el) throw new Error(`Missing input: ${label}`)
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    'value',
  )?.set
  setter?.call(el, value)
  el.dispatchEvent(new Event('input', { bubbles: true }))
}

describe('the config page', () => {
  const dom = domTest()

  it('files every key under its section and marks only what differs from the default', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    const text = dom.text()
    for (const section of ['Access', 'Boards', 'Applications']) {
      expect(text).toContain(section)
    }
    // 9 against a default of 3 is the only changed value here.
    expect(text.match(/changed/g)).toHaveLength(1)
    expect(text).toContain('Board refresh minutes')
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

  it('searches over names, help and values', async () => {
    vi.stubGlobal('fetch', served())
    await dom.render(<ConfigPage />)
    await act(async () =>
      typeInto('Search settings, values and help…', 'board'),
    )
    expect(dom.text()).toContain('Board refresh minutes')
    expect(dom.text()).not.toContain('Signups enabled')
  })

  it('resets a changed key to the default the API served', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(Response.json(payload))
      .mockResolvedValueOnce(Response.json({ ok: true }))
    vi.stubGlobal('fetch', fetcher)
    await dom.render(<ConfigPage />)
    await dom.click('Reset')
    await dom.click('Reset?')
    expect(fetcher).toHaveBeenCalledTimes(2)
    expect(JSON.parse(String(fetcher.mock.calls[1][1].body))).toEqual({
      key: 'board_refresh_minutes',
      value: 3,
    })
    // The row was the only changed one, so the marker goes with it.
    expect(dom.text()).not.toContain('changed')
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
