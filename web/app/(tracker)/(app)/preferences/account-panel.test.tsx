// @vitest-environment jsdom
import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import {
  AuthError,
  deleteAccount,
  identities,
  session,
} from '@/lib/identity/client'
import { AccountPanel } from './account-panel'

vi.mock('@/lib/identity/client', async (original) => ({
  ...(await original<typeof import('@/lib/identity/client')>()),
  session: vi.fn(),
  identities: vi.fn(),
  deleteAccount: vi.fn(),
  changePassword: vi.fn(),
  signOut: vi.fn(),
}))

const dom = domTest()

function type(id: string, value: string) {
  const input = document.getElementById(id) as HTMLInputElement
  const set = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    'value',
  )!.set!
  set.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

function deleteButton() {
  return Array.from(document.querySelectorAll('button')).find(
    (b) => b.textContent?.trim() === 'Delete my account',
  ) as HTMLButtonElement
}

async function renderFor(kinds: string[]) {
  vi.mocked(session).mockResolvedValue({
    user: {
      id: 7,
      sub: 's',
      email: 'me@example.test',
      name: '',
      groups: [],
      is_admin: false,
    },
    expires_at: '2027-01-01T00:00:00Z',
    csrf_token: 't',
  } as never)
  vi.mocked(identities).mockResolvedValue({
    nodes: kinds.map((kind) => ({ kind })),
  })
  await dom.render(<AccountPanel />)
}

it('asks a password account for its password and the typed address', async () => {
  await renderFor(['password'])
  expect(deleteButton().disabled).toBe(true)
  await act(async () => type('delete-account-email', 'ME@example.test'))
  expect(deleteButton().disabled).toBe(true)
  await act(async () => type('delete-account-password', 'secret words'))
  expect(deleteButton().disabled).toBe(false)

  vi.mocked(deleteAccount).mockRejectedValue(
    new AuthError('INVALID_CREDENTIALS', 'the password is wrong', 401),
  )
  await act(async () => deleteButton().form!.requestSubmit())
  expect(deleteAccount).toHaveBeenCalledWith({
    email: 'ME@example.test',
    password: 'secret words',
  })
  expect(dom.text()).toContain('The password is wrong.')
})

it('asks an account without a password only for the typed address', async () => {
  await renderFor(['oidc'])
  expect(document.getElementById('delete-account-password')).toBeNull()
  await act(async () => type('delete-account-email', 'me@example.test'))
  vi.mocked(deleteAccount).mockRejectedValue(
    new AuthError('SIGN_IN_AGAIN', 'sign in again', 403),
  )
  await act(async () => deleteButton().form!.requestSubmit())
  expect(dom.text()).toContain('sign out and sign in again')
})
