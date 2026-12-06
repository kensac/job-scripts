// @vitest-environment jsdom
import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { ImapConnection } from './imap-connection'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const { render, click, text } = domTest()

const NOT_CONNECTED = {
  connected: false,
  state: 'not_connected',
  host: null,
  port: null,
  security: null,
  username: null,
  connected_at: null,
  synced_at: null,
  error: null,
  folders: [],
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

type Route = (body: Record<string, unknown> | null) => Response

/** Answers each `METHOD path` from `routes`, recording what was sent. */
function api(routes: Record<string, Route>) {
  const sent: { route: string; body: Record<string, unknown> | null }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = new URL(url, 'http://x').pathname.replace(/^.*\/api\/v1/, '')
      const route = `${init?.method ?? 'GET'} ${path}`
      const body = init?.body ? JSON.parse(String(init.body)) : null
      sent.push({ route, body })
      const answer = routes[route]
      if (!answer) throw new Error(`unexpected ${route}`)
      return answer(body)
    }),
  )
  return sent
}

async function type(id: string, value: string) {
  const input = document.getElementById(id) as HTMLInputElement
  const setter = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    'value',
  )!.set!
  await act(async () => {
    setter.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

async function fill() {
  await click('Connect a mailbox')
  await type('imap-host', 'imap.example.com')
  await type('imap-username', 'me@example.com')
  await type('imap-password', 'app-secret-123')
}

describe('ImapConnection', () => {
  it('tests the login without storing it, then names the folders read', async () => {
    const sent = api({
      'GET /user/imap/status': () => json(200, NOT_CONNECTED),
      'POST /user/imap/test': () =>
        json(200, {
          folders: [
            { name: 'INBOX', attributes: [] },
            { name: 'Sent', attributes: [] },
          ],
          default_folders: ['INBOX'],
        }),
    })
    await render(<ImapConnection />)
    await fill()
    await click('Test connection')

    expect(text()).toContain(
      'Signed in. The server lists 2 folders; reading INBOX.',
    )
    const test = sent.find((s) => s.route === 'POST /user/imap/test')
    expect(test?.body).toEqual({
      host: 'imap.example.com',
      port: 993,
      security: 'tls',
      username: 'me@example.com',
      password: 'app-secret-123',
    })
    expect(sent.some((s) => s.route === 'POST /user/imap')).toBe(false)
  })

  it('says which field a refusal is about, and never shows the password', async () => {
    api({
      'GET /user/imap/status': () => json(200, NOT_CONNECTED),
      'POST /user/imap': () =>
        json(400, {
          detail: {
            code: 'IMAP_AUTH_FAILED',
            message:
              'the server refused the login: [AUTHENTICATIONFAILED] Invalid credentials',
          },
        }),
    })
    await render(<ImapConnection />)
    await fill()
    await act(async () => {
      document.querySelector('form')!.requestSubmit()
    })

    expect(text()).toContain('The server refused the username or app password.')
    expect(text()).toContain('Invalid credentials')
    expect(text()).not.toContain('app-secret-123')
  })

  it('moves the port with the encryption until a port is typed', async () => {
    api({ 'GET /user/imap/status': () => json(200, NOT_CONNECTED) })
    await render(<ImapConnection />)
    await click('Connect a mailbox')
    const select = document.getElementById('imap-security') as HTMLSelectElement
    await act(async () => {
      select.value = 'starttls'
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(
      (document.getElementById('imap-port') as HTMLInputElement).value,
    ).toBe('143')
  })

  it('shows a connected mailbox that stopped reading as a failure', async () => {
    api({
      'GET /user/imap/status': () =>
        json(200, {
          ...NOT_CONNECTED,
          connected: true,
          state: 'auth_failed',
          host: 'imap.example.com',
          username: 'me@example.com',
          error: 'Invalid credentials',
        }),
    })
    await render(<ImapConnection />)
    expect(text()).toContain('login refused')
    expect(text()).toContain('me@example.com on imap.example.com')
    expect(text()).toContain('Mail is not being read: Invalid credentials')
  })

  it('says the status could not be read rather than hiding the row', async () => {
    api({ 'GET /user/imap/status': () => json(503, { detail: 'down' }) })
    await render(<ImapConnection />)
    expect(text()).toContain('Could not load your IMAP mailbox')
  })
})
