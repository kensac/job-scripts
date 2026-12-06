import { beforeEach, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET, PUT } from './route'
import { AdminApiError } from '@/app/admin/lib/api'
import {
  listModelPrices,
  putModelPrice,
} from '@/app/admin/lib/api/model-prices'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: vi.fn(async () => null),
}))
vi.mock('@/app/admin/lib/api/model-prices', () => ({
  listModelPrices: vi.fn(),
  putModelPrice: vi.fn(),
}))

const URL = 'http://localhost/admin/api/model-prices'

function put(body: unknown) {
  return PUT(
    new NextRequest(URL, { method: 'PUT', body: JSON.stringify(body) }),
  )
}

beforeEach(() => {
  vi.mocked(listModelPrices).mockReset()
  vi.mocked(putModelPrice).mockReset()
})

it('walks the priced models by cursor', async () => {
  const connection = {
    nodes: [],
    page_info: { end_cursor: null, has_next_page: false },
    total_count: 0,
  }
  vi.mocked(listModelPrices).mockResolvedValue(connection)
  const response = await GET(new NextRequest(`${URL}?first=50&after=abc`))
  expect(listModelPrices).toHaveBeenCalledWith({ first: 50, after: 'abc' })
  expect(await response.json()).toEqual(connection)
})

it('sends a price with the model name exactly as typed', async () => {
  vi.mocked(putModelPrice).mockResolvedValue({} as never)
  const response = await put({
    model: ' acme/local 8b',
    rate_in_per_mtok: 0,
    rate_out_per_mtok: 1.5,
  })
  expect(response.status).toBe(200)
  expect(putModelPrice).toHaveBeenCalledWith(' acme/local 8b', {
    rate_in_per_mtok: 0,
    rate_out_per_mtok: 1.5,
    rate_cached_in_per_mtok: null,
    note: '',
  })
})

it.each([
  [{ model: '', rate_in_per_mtok: 1, rate_out_per_mtok: 1 }],
  [{ model: 'm', rate_in_per_mtok: -1, rate_out_per_mtok: 1 }],
  [{ model: 'm', rate_in_per_mtok: 1, rate_out_per_mtok: '2' }],
  [
    {
      model: 'm',
      rate_in_per_mtok: 1,
      rate_out_per_mtok: 1,
      rate_cached_in_per_mtok: -2,
    },
  ],
])('refuses a malformed price before it reaches the API: %j', async (body) => {
  const response = await put(body)
  expect(response.status).toBe(400)
  expect(putModelPrice).not.toHaveBeenCalled()
})

it("passes the API's refusal of a datasheet-priced model through", async () => {
  vi.mocked(putModelPrice).mockRejectedValue(
    new AdminApiError(
      'DATASHEET_PRICED',
      'gpt-5 is priced by the openai datasheet in core.providers; change it there',
      409,
    ),
  )
  const response = await put({
    model: 'gpt-5',
    rate_in_per_mtok: 1,
    rate_out_per_mtok: 1,
  })
  expect(response.status).toBe(409)
  expect(await response.json()).toEqual({
    error: {
      code: 'DATASHEET_PRICED',
      message:
        'gpt-5 is priced by the openai datasheet in core.providers; change it there',
    },
  })
})
