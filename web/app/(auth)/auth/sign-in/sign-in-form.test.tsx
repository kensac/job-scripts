// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { SignInForm } from './sign-in-form'

let params = new URLSearchParams()
vi.mock('next/navigation', () => ({
  useSearchParams: () => params,
}))

const PROVIDER = {
  id: 'corp',
  name: 'Corp SSO',
  start_path: '/v1/auth/oidc/corp/start',
}

function methods(over: Record<string, unknown> = {}) {
  return {
    first_run: false,
    password: {
      enabled: true,
      signup_open: false,
      email_verification: true,
      password_reset: true,
    },
    providers: [],
    auto_redirect: null,
    ...over,
  }
}

function serve(body: unknown) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(body)),
  )
}

const dom = domTest()
afterEach(() => {
  params = new URLSearchParams()
})

it('sends the first visitor to create the administrator account', async () => {
  serve(methods({ first_run: true }))
  await dom.render(<SignInForm />)
  expect(dom.text()).toContain('Set up this tracker')
  expect(document.querySelector('form')).toBeNull()
})

it('offers each provider and the password form', async () => {
  serve(methods({ providers: [PROVIDER] }))
  await dom.render(<SignInForm />)
  const link = document.querySelector<HTMLAnchorElement>('a[href*="oidc"]')
  expect(link?.textContent).toBe('Continue with Corp SSO')
  expect(link?.getAttribute('href')).toBe(
    '/api/v1/auth/oidc/corp/start?return_to=%2F',
  )
  expect(document.querySelector('input[type=password]')).not.toBeNull()
  expect(dom.text()).toContain('Forgot your password?')
})

it('hides the password form when the instance turned it off, unless asked directly', async () => {
  serve(
    methods({
      providers: [PROVIDER],
      password: { ...methods().password, enabled: false },
    }),
  )
  await dom.render(<SignInForm />)
  expect(document.querySelector('input[type=password]')).toBeNull()

  params = new URLSearchParams({ direct: '1' })
  await dom.render(<SignInForm key="direct" />)
  expect(document.querySelector('input[type=password]')).not.toBeNull()
})

it("words a provider's failure it was sent back with", async () => {
  params = new URLSearchParams({ error: 'NOT_IN_USER_GROUP' })
  serve(methods({ providers: [PROVIDER] }))
  await dom.render(<SignInForm />)
  expect(dom.text()).toContain('That account is not admitted to this tracker.')
})

it('goes straight to the only provider when passwords are off', async () => {
  const replace = vi.fn()
  vi.stubGlobal('location', { ...window.location, replace })
  serve(
    methods({
      providers: [PROVIDER],
      auto_redirect: 'corp',
      password: { ...methods().password, enabled: false },
    }),
  )
  await dom.render(<SignInForm />)
  expect(replace).toHaveBeenCalledWith(
    '/api/v1/auth/oidc/corp/start?return_to=%2F',
  )
  expect(dom.text()).toContain('Taking you to Corp SSO')
})

it('does not send someone straight back to a provider that just failed them', async () => {
  const replace = vi.fn()
  vi.stubGlobal('location', { ...window.location, replace })
  params = new URLSearchParams({ error: 'PROVIDER_UNAVAILABLE' })
  serve(
    methods({
      providers: [PROVIDER],
      auto_redirect: 'corp',
      password: { ...methods().password, enabled: false },
    }),
  )
  await dom.render(<SignInForm />)
  expect(replace).not.toHaveBeenCalled()
  expect(dom.text()).toContain('The sign-in provider did not answer.')
  expect(dom.text()).toContain('Continue with Corp SSO')
})
