import { beforeEach, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from './route'
import { GET as GET_PEOPLE } from '../people/route'
import { listAdminUsers } from '@/app/admin/lib/api'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: vi.fn(async () => null),
}))
vi.mock('@/app/admin/lib/api', () => ({
  listAdminUsers: vi.fn(),
}))

const connection = {
  nodes: [{ id: 1, email: 'a@test.invalid', name: null }],
  page_info: { end_cursor: 'next', has_next_page: true },
  total_count: 4,
}

beforeEach(() => {
  vi.mocked(listAdminUsers).mockReset()
  vi.mocked(listAdminUsers).mockResolvedValue(connection as never)
})

it('walks the people by cursor and passes the connection through', async () => {
  const response = await GET(
    new NextRequest('http://localhost/admin/api/users?first=200&after=abc'),
  )
  expect(listAdminUsers).toHaveBeenCalledWith(
    expect.objectContaining({ first: 200, after: 'abc' }),
  )
  expect(await response.json()).toEqual(connection)
})

it('looks named people up in one read', async () => {
  await GET(new NextRequest('http://localhost/admin/api/users?ids=1,2'))
  expect(listAdminUsers).toHaveBeenCalledWith(
    expect.objectContaining({ ids: '1,2', first: 200 }),
  )
})

it('serves the Users page its people, most recently seen first', async () => {
  const response = await GET_PEOPLE(
    new NextRequest('http://localhost/admin/api/people?first=50&after=abc'),
  )
  expect(listAdminUsers).toHaveBeenCalledWith({
    first: 50,
    after: 'abc',
    sort: 'last_seen_at',
    dir: 'desc',
  })
  expect(await response.json()).toEqual(connection)
})
