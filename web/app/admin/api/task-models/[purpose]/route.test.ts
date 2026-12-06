import { beforeEach, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { PUT } from './route'
import { setTaskModel } from '@/app/admin/lib/api'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: vi.fn(async () => null),
}))
vi.mock('@/app/admin/lib/api', () => ({
  adminErrorResponse: vi.fn(),
  setTaskModel: vi.fn(async () => ({})),
}))

const put = (body: unknown) =>
  PUT(
    new NextRequest('http://localhost/admin/api/task-models/filter', {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
    { params: Promise.resolve({ purpose: 'filter' }) },
  )

beforeEach(() => vi.mocked(setTaskModel).mockClear())

it('passes a confirmed cost increase through to the API', async () => {
  await put({ model: 'big-model', acknowledge_cost: true })
  expect(setTaskModel).toHaveBeenCalledWith(
    'filter',
    'big-model',
    undefined,
    true,
  )
})

it('never acknowledges a cost the person did not confirm', async () => {
  await put({ model: 'big-model' })
  expect(setTaskModel).toHaveBeenCalledWith(
    'filter',
    'big-model',
    undefined,
    false,
  )
})
