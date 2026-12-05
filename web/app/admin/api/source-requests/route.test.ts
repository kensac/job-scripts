import { expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from './route'
import { listSourceRequestsAdmin } from '@/app/admin/lib/api'

vi.mock('@/app/admin/lib/guard', () => ({
  requireJobScriptsAdmin: vi.fn(async () => null),
}))
vi.mock('@/app/admin/lib/api', () => ({
  adminErrorResponse: vi.fn(),
  listSourceRequestsAdmin: vi.fn(),
}))

it('forwards the cursor and passes the connection through', async () => {
  const connection = {
    nodes: [{ id: '7', url: 'https://board.test' }],
    page_info: { end_cursor: 'next', has_next_page: true },
    total_count: 9,
  }
  vi.mocked(listSourceRequestsAdmin).mockResolvedValueOnce(connection as never)
  const response = await GET(
    new NextRequest(
      'http://localhost/admin/api/source-requests?status=added&first=20&after=abc',
    ),
  )
  expect(listSourceRequestsAdmin).toHaveBeenCalledWith('added', 20, 'abc')
  expect(await response.json()).toEqual(connection)
})
