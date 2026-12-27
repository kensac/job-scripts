// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { SignUpForm } from './sign-up-form'

let params = new URLSearchParams()
vi.mock('next/navigation', () => ({
  useSearchParams: () => params,
}))

const PROVIDER = {
  id: 'corp',
  name: 'Corp SSO',
  start_path: '/v1/auth/oidc/corp/start',
}

const CLOSED = {
  first_run: false,
  password: {
    enabled: true,
    signup_open: false,
    email_verification: true,
    password_reset: true,
  },
  providers: [PROVIDER],
  auto_redirect: null,
}

const dom = domTest()
afterEach(() => {
  params = new URLSearchParams()
})

function type(id: string, value: string) {
  const input = document.getElementById(id) as HTMLInputElement
  const setter = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    'value',
  )!.set!
  setter.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

it('says signups are by invitation when no invitation came with the link', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(CLOSED)),
  )
  await dom.render(<SignUpForm />)
  expect(dom.text()).toContain('By invitation')
  expect(document.querySelector('form')).toBeNull()
})

it('keeps the page the person was headed to on its way back to sign in', async () => {
  params = new URLSearchParams({ next: '/admin/setup?step=2' })
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(CLOSED)),
  )
  await dom.render(<SignUpForm />)
  expect(
    document.querySelector('a[href^="/auth/sign-in"]')?.getAttribute('href'),
  ).toBe('/auth/sign-in?next=%2Fadmin%2Fsetup%3Fstep%3D2')
})

it("takes an invitation's link to an account while signups are closed", async () => {
  window.history.replaceState(null, '', '/auth/sign-up?invite=inv-token')
  params = new URLSearchParams(window.location.search)
  const posted: unknown[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/providers')) return Response.json(CLOSED)
      posted.push(JSON.parse(String(init?.body)))
      return Response.json({ status: 'verify_email', session: null })
    }),
  )
  await dom.render(<SignUpForm />)

  expect(dom.text()).toContain('You were invited.')
  // Either way in carries it: a provider's start, and the password form.
  expect(document.querySelector('a[href*="oidc"]')?.getAttribute('href')).toBe(
    '/api/v1/auth/oidc/corp/start?return_to=%2F&invite=inv-token',
  )
  // The token admits an account, so it leaves the address bar once read.
  expect(window.location.search).toBe('')

  await act(async () => {
    type('email', 'invited@example.com')
    type('password', 'a long enough password')
  })
  await act(async () => document.querySelector('form')!.requestSubmit())
  expect(posted).toEqual([
    {
      email: 'invited@example.com',
      password: 'a long enough password',
      name: '',
      invite: 'inv-token',
    },
  ])
})
