import { expect, it, vi } from 'vitest'
import { AdminApiError } from '@/app/admin/lib/api'
import {
  adminErrorOrNotDeployed,
  booleanParam,
  numberParam,
} from './route-helpers'

vi.mock('@/app/admin/lib/api', () => ({
  AdminApiError: class extends Error {
    constructor(
      public code: string,
      message: string,
      public status: number,
    ) {
      super(message)
    }
  },
  adminErrorResponse: () => new Response(null, { status: 502 }),
}))

const params = (q: string) => new URLSearchParams(q)

it('clamps a number parameter and falls back on missing or garbage input', () => {
  expect(numberParam(params('limit=30'), 'limit', 50, 1, 200)).toBe(30)
  expect(numberParam(params('limit=900'), 'limit', 50, 1, 200)).toBe(200)
  expect(numberParam(params('limit=-3'), 'limit', 50, 1, 200)).toBe(1)
  expect(numberParam(params(''), 'limit', 50, 1, 200)).toBe(50)
  expect(numberParam(params('limit='), 'limit', 50, 1, 200)).toBe(50)
  expect(numberParam(params('limit=abc'), 'limit', 50, 1, 200)).toBe(50)
  expect(numberParam(params('offset=40'), 'offset', 0, 0)).toBe(40)
})

it('reads a tri-state boolean parameter', () => {
  expect(booleanParam(params('matched=true'), 'matched')).toBe(true)
  expect(booleanParam(params('matched=false'), 'matched')).toBe(false)
  expect(booleanParam(params('matched=yes'), 'matched')).toBeUndefined()
  expect(booleanParam(params(''), 'matched')).toBeUndefined()
})

it('reports a 404 from the API as not deployed', async () => {
  const missing = adminErrorOrNotDeployed(
    new AdminApiError('NOT_FOUND', 'no route', 404),
  )
  expect(missing.status).toBe(404)
  expect(await missing.json()).toEqual({ error: { code: 'NOT_DEPLOYED' } })
  expect(
    adminErrorOrNotDeployed(new AdminApiError('DOWN', 'down', 503)).status,
  ).toBe(502)
})
