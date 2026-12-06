// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { mintToken, revokeToken } from '@/lib/jobs/tracker/client/tokens'
import { ExtensionSetup } from './setup'

vi.mock('@/lib/jobs/tracker/client/tokens', () => ({
  mintToken: vi.fn(),
  revokeToken: vi.fn(),
}))
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }))

const dom = domTest()

/** What the page posted to the extension. */
let posted: Record<string, unknown>[] = []

beforeEach(() => {
  posted = []
  vi.spyOn(window, 'postMessage').mockImplementation((data: unknown) => {
    posted.push(data as Record<string, unknown>)
  })
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            nodes: [],
            page_info: { end_cursor: null, has_next_page: false },
            total_count: 0,
          }),
          { headers: { 'content-type': 'application/json' } },
        ),
    ),
  )
  vi.mocked(mintToken).mockResolvedValue({
    id: 7,
    name: 'n',
    token: 'jt_abcdefghijklmnop',
    created_at: '2026-12-05T00:00:00Z',
  })
  vi.mocked(revokeToken).mockResolvedValue({ ok: true })
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
})

/** A message from the extension's bridge. */
const fromExtension = (data: Record<string, unknown>) =>
  act(async () => {
    window.dispatchEvent(
      new MessageEvent('message', {
        source: window,
        origin: window.location.origin,
        data: { source: 'job-tracker-apply', ...data },
      }),
    )
  })

const installed = () =>
  fromExtension({
    type: 'status',
    installed: true,
    version: '0.5.0',
    connected: false,
    paired: false,
    signedIn: null,
  })

it('asks the extension for its status, and says when nothing answers', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  await dom.render(<ExtensionSetup instance="http://localhost:3000/" />)
  expect(posted).toContainEqual({ source: 'job-tracker-setup', type: 'status' })
  expect(dom.text()).toContain('looking')
  await act(async () => {
    vi.advanceTimersByTime(2000)
  })
  expect(dom.text()).toContain('not found')
  expect(dom.text()).toContain('Load unpacked')
})

it('hands a new token to the extension and keeps it once paired', async () => {
  await dom.render(<ExtensionSetup instance="http://localhost:3000/" />)
  await installed()
  expect(dom.text()).toContain('0.5.0')
  await dom.click('Pair')
  expect(vi.mocked(mintToken).mock.calls[0]?.[0]).toMatch(
    /^Extension in Chrome/,
  )
  expect(posted).toContainEqual({
    source: 'job-tracker-setup',
    type: 'pair',
    token: 'jt_abcdefghijklmnop',
  })
  await fromExtension({ type: 'pair', outcome: 'opened' })
  expect(dom.text()).toContain('Confirm the address')
  await fromExtension({ type: 'pair', outcome: 'paired' })
  expect(dom.text()).toContain('Paired.')
  expect(revokeToken).not.toHaveBeenCalled()
})

it('revokes the token when the person declines in the extension', async () => {
  await dom.render(<ExtensionSetup instance="http://localhost:3000/" />)
  await installed()
  await dom.click('Pair')
  await fromExtension({ type: 'pair', outcome: 'declined' })
  expect(revokeToken).toHaveBeenCalledWith(7)
  expect(dom.text()).toContain('cancelled')
})

it('revokes the token when the extension refuses it', async () => {
  await dom.render(<ExtensionSetup instance="http://localhost:3000/" />)
  await installed()
  await dom.click('Pair')
  await fromExtension({
    type: 'pair',
    outcome: 'refused',
    error: 'a pairing request is already open',
  })
  expect(revokeToken).toHaveBeenCalledWith(7)
  expect(dom.text()).toContain('a pairing request is already open')
})

it('revokes the token when the person cancels on the page', async () => {
  await dom.render(<ExtensionSetup instance="http://localhost:3000/" />)
  await installed()
  await dom.click('Pair')
  await dom.click('Cancel')
  expect(revokeToken).toHaveBeenCalledWith(7)
  await fromExtension({ type: 'pair', outcome: 'paired' })
  expect(dom.text()).not.toContain('Paired.')
})

it('says a refused token is refused', async () => {
  await dom.render(<ExtensionSetup instance="http://localhost:3000/" />)
  await fromExtension({
    type: 'status',
    installed: true,
    version: '0.5.0',
    connected: true,
    paired: true,
    signedIn: false,
  })
  expect(dom.text()).toContain('refused: pair again')
  expect(dom.text()).toContain('Pair again')
})
