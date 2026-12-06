import { beforeEach, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { PUT } from './route'
import { AdminApiError, putUserGroups } from '@/app/admin/lib/api'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: vi.fn(async () => null),
}))
vi.mock('@/auth', () => ({ auth: vi.fn() }))
vi.mock('@/lib/server-telemetry', () => ({}))
vi.mock('@/app/admin/lib/api', async (importActual) => ({
  ...(await importActual<typeof import('@/app/admin/lib/api')>()),
  putUserGroups: vi.fn(),
}))

const put = (id: string, body: unknown) =>
  PUT(
    new NextRequest(`http://localhost/admin/api/users/${id}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
    { params: Promise.resolve({ id }) },
  )

beforeEach(() => vi.mocked(putUserGroups).mockReset())

it('stores the groups and passes back what will overwrite them', async () => {
  vi.mocked(putUserGroups).mockResolvedValue({
    groups: ['beta'],
    overwritten_by: ['proxy'],
  })
  const response = await put('7', { groups: ['beta'] })
  expect(putUserGroups).toHaveBeenCalledWith(7, ['beta'])
  expect(await response.json()).toEqual({
    groups: ['beta'],
    overwritten_by: ['proxy'],
  })
})

it('refuses a body that is not a list of names', async () => {
  const response = await put('7', { groups: 'beta' })
  expect(response.status).toBe(400)
  expect(putUserGroups).not.toHaveBeenCalled()
})

it('says why the API refused, such as demoting the last administrator', async () => {
  vi.mocked(putUserGroups).mockRejectedValueOnce(
    new AdminApiError(
      'LAST_ADMIN',
      'the instance must keep an administrator',
      409,
    ),
  )
  const response = await put('7', { groups: [] })
  expect(response.status).toBe(409)
  expect(await response.json()).toEqual({
    error: {
      code: 'LAST_ADMIN',
      message: 'the instance must keep an administrator',
    },
  })
})
