// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import UsersPage from './page'

const params = new URLSearchParams()
vi.mock('next/navigation', () => ({
  useSearchParams: () => params,
  usePathname: () => '/admin/users',
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}))

describe('users', () => {
  const dom = domTest()

  it('says so in one line when no one has an account', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            nodes: [],
            page_info: { end_cursor: null, has_next_page: false },
            configured: false,
          }),
        }),
      ),
    )
    await dom.render(<UsersPage />)
    expect(dom.text()).toContain('No one has an account yet.')
  })
})
