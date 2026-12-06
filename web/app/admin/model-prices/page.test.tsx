// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { domTest } from '@/tests/dom'
import ModelPricesPage from './page'
import { BASE_PATH } from '@/lib/base-path'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const dom = domTest()

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

const price = (model: string, extra: object = {}) => ({
  model,
  rate_in_per_mtok: 0.1,
  rate_out_per_mtok: 0.4,
  rate_cached_in_per_mtok: null,
  effective_from: '2026-12-01T00:00:00Z',
  note: 'local box',
  set_by: 1,
  changes: 1,
  datasheet_priced: false,
  ...extra,
})

const page = (nodes: object[]) =>
  Response.json({
    nodes,
    page_info: { end_cursor: null, has_next_page: false },
    total_count: nodes.length,
  })

const settle = () =>
  act(async () => {
    await new Promise((r) => setTimeout(r, 10))
  })

function type(id: string, value: string) {
  const el = document.getElementById(id) as HTMLInputElement
  const setter = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    'value',
  )!.set!
  act(() => {
    setter.call(el, value)
    el.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

const button = (label: string) =>
  Array.from(document.querySelectorAll('button')).find(
    (b) => b.textContent?.trim() === label,
  ) as HTMLButtonElement

it('lists each priced model with its rates', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () =>
      page([
        price('acme/local-llm-8b'),
        price('gpt-x', { datasheet_priced: true, changes: 3 }),
      ]),
    ),
  )
  await dom.render(<ModelPricesPage />)
  await settle()
  const text = document.body.textContent ?? ''
  expect(text).toContain('acme/local-llm-8b')
  expect(text).toContain('$0.10')
  expect(text).toContain('$0.40')
  expect(text).toContain('at the input rate')
  expect(text).toContain('datasheet bills it')
  expect(text).toContain('3 prices so far')
})

it('says nothing is priced when the list is empty', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => page([])),
  )
  await dom.render(<ModelPricesPage />)
  await settle()
  expect(document.body.textContent).toContain('No model has a price set here.')
})

it('says the read failed, never that nothing is priced, when the API fails', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () =>
      Response.json({ error: { message: 'down' } }, { status: 502 }),
    ),
  )
  await dom.render(<ModelPricesPage />)
  await settle()
  expect(document.body.textContent).not.toContain(
    'No model has a price set here.',
  )
  expect(document.body.textContent).toContain('down')
})

it('keeps the form and shows the refusal of a datasheet-priced model', async () => {
  const puts: unknown[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string | URL, init?: RequestInit) => {
      if (init?.method === 'PUT') {
        puts.push(JSON.parse(String(init.body)))
        return Response.json(
          {
            error: {
              code: 'DATASHEET_PRICED',
              message: 'gpt-x is priced by the openai datasheet',
            },
          },
          { status: 409 },
        )
      }
      expect(String(input)).toContain(`${BASE_PATH}/admin/api/model-prices?`)
      return page([])
    }),
  )
  await dom.render(<ModelPricesPage />)
  await settle()
  expect(button('Save price').disabled).toBe(true)
  type('price-model', 'gpt-x')
  type('price-in', '1')
  type('price-out', '2.5')
  expect(button('Save price').disabled).toBe(false)
  await act(async () => button('Save price').click())
  await settle()
  expect(puts).toEqual([
    {
      model: 'gpt-x',
      rate_in_per_mtok: 1,
      rate_out_per_mtok: 2.5,
      rate_cached_in_per_mtok: null,
      note: '',
    },
  ])
  expect(document.body.textContent).toContain(
    'gpt-x is priced by the openai datasheet',
  )
  expect(
    (document.getElementById('price-model') as HTMLInputElement).value,
  ).toBe('gpt-x')
  expect(toast.success).not.toHaveBeenCalled()
})

it('saves a price, clears the form and reloads the list', async () => {
  let lists = 0
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_input: string | URL, init?: RequestInit) => {
      if (init?.method === 'PUT') return Response.json(price('m'))
      lists++
      return page(lists > 1 ? [price('m')] : [])
    }),
  )
  await dom.render(<ModelPricesPage />)
  await settle()
  type('price-model', 'm')
  type('price-in', '0')
  type('price-out', '0')
  await act(async () => button('Save price').click())
  await settle()
  expect(toast.success).toHaveBeenCalledWith('m is priced from now.')
  expect(
    (document.getElementById('price-model') as HTMLInputElement).value,
  ).toBe('')
  expect(lists).toBe(2)
  expect(document.body.textContent).toContain('local box')
})
