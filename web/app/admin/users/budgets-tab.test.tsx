// @vitest-environment jsdom
import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { BudgetsTab } from './budgets-tab'

const dom = domTest()

const GROUPS = {
  groups: [
    {
      group_name: 'friends',
      weekly_token_budget: 50000,
      allowed_models: ['small-model'],
    },
  ],
  catalog_models: ['small-model'],
}

function name(value: string) {
  const input = document.querySelector<HTMLInputElement>(
    'input[aria-label="Group name"]',
  )!
  const setter = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    'value',
  )!.set!
  setter.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

it('does not reset a group that has access by granting it again', async () => {
  const fetchMock = vi.fn(async () => Response.json(GROUPS))
  vi.stubGlobal('fetch', fetchMock)
  await dom.render(<BudgetsTab />)
  expect(dom.text()).toContain('friends')
  await act(async () => name('friends'))
  await dom.click('Grant access')
  expect(
    fetchMock.mock.calls.map((c) => (c as unknown[])[1]),
  ).not.toContainEqual(expect.objectContaining({ method: 'PUT' }))
})

it('keeps the typed name when the grant is refused', async () => {
  const methods: Array<string | undefined> = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_url: string, init?: RequestInit) =>
      methods.push(init?.method) && init?.method === 'PUT'
        ? Response.json(
            { error: { code: 'INVALID', message: 'bad name' } },
            { status: 422 },
          )
        : Response.json(GROUPS),
    ),
  )
  await dom.render(<BudgetsTab />)
  await act(async () => name('family'))
  await dom.click('Grant access')
  expect(methods).toContain('PUT')
  expect(
    document.querySelector<HTMLInputElement>('input[aria-label="Group name"]')!
      .value,
  ).toBe('family')
})

it('offers no grant while which groups exist is unknown', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(null, { status: 503 })),
  )
  await dom.render(<BudgetsTab />)
  await act(async () => name('family'))
  const grant = Array.from(document.querySelectorAll('button')).find(
    (b) => b.textContent?.trim() === 'Grant access',
  )!
  expect(grant.disabled).toBe(true)
})
