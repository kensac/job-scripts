// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import ResponsesPage from './page'

const params = new URLSearchParams()
vi.mock('next/navigation', () => ({
  usePathname: () => '/admin',
  useSearchParams: () => params,
  useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('./ui/views', () => ({ ViewBar: () => null }))
vi.mock('./ui/live', () => ({ useAdminLive: () => ({ live: false }) }))

const dom = domTest()
it('shows a bundle failure and lets the reader retry without reloading responses', async () => {
  let groupsCalls = 0
  let queryCalls = 0
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      if (input.includes('admin-sources?only=groups')) {
        groupsCalls++
        return groupsCalls === 1
          ? new Response(null, { status: 502 })
          : Response.json({ groups: [] })
      }
      if (input.includes('/api/options'))
        return Response.json({
          sources: [],
          check_types: [],
          statuses: [],
          contexts: [],
          workers: [],
        })
      if (input.includes('/api/filter-insight/groups'))
        return Response.json({ groups: [] })
      if (input.includes('/api/queries?')) {
        queryCalls++
        return Response.json({
          nodes: [],
          page_info: { end_cursor: null, has_next_page: false },
          total_count: 0,
        })
      }
      throw new Error(`Unexpected request: ${input}`)
    }),
  )
  await dom.render(<ResponsesPage />)
  expect(dom.text()).toContain('Could not load source bundles')
  await dom.click('Retry source bundles')
  expect(dom.text()).not.toContain('Could not load source bundles')
  expect(groupsCalls).toBe(2)
  expect(queryCalls).toBe(1)
})

it('shows a filter-options failure instead of empty menus, and retries it', async () => {
  let optionsCalls = 0
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      if (input.includes('/api/options')) {
        optionsCalls++
        return optionsCalls === 1
          ? new Response(null, { status: 502 })
          : Response.json({
              sources: [],
              check_types: [],
              statuses: [],
              contexts: [],
              workers: [],
            })
      }
      if (input.includes('admin-sources?only=groups'))
        return Response.json({ groups: [] })
      if (input.includes('/api/filter-insight/groups'))
        return Response.json({ groups: [] })
      if (input.includes('/api/queries?'))
        return Response.json({
          nodes: [],
          page_info: { end_cursor: null, has_next_page: false },
          total_count: 0,
        })
      throw new Error(`Unexpected request: ${input}`)
    }),
  )
  await dom.render(<ResponsesPage />)
  expect(dom.text()).toContain('Could not load filter options')
  await dom.click('Retry filter options')
  expect(dom.text()).not.toContain('Could not load filter options')
  expect(optionsCalls).toBe(2)
})

it('offers no way to delete responses', async () => {
  // Responses are the record of what a model was asked and answered; the
  // ledger reads them and never deletes them.
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      if (input.includes('/api/options'))
        return Response.json({
          sources: [],
          check_types: [],
          statuses: [],
          contexts: [],
          workers: [],
        })
      if (input.includes('admin-sources?only=groups'))
        return Response.json({ groups: [] })
      if (input.includes('/api/filter-insight/groups'))
        return Response.json({ groups: [] })
      if (input.includes('/api/queries?'))
        return Response.json({
          nodes: [],
          page_info: { end_cursor: null, has_next_page: false },
          total_count: 0,
        })
      throw new Error(`Unexpected request: ${input}`)
    }),
  )
  await dom.render(<ResponsesPage />)
  expect(document.querySelector('input[type="checkbox"]')).toBeNull()
  expect(dom.text()).not.toContain('bulk actions')
})
