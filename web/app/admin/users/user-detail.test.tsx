// @vitest-environment jsdom
import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { deferred, domTest } from '@/tests/dom'
import { UserDetail } from './user-detail'
import { BASE_PATH } from '@/lib/base-path'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const detail = (groups: string[]) => ({
  user: {
    id: 7,
    sub: 's',
    email: 'p@example.com',
    name: 'Pat',
    groups,
    created_at: null,
    last_seen_at: null,
    ai_provider: null,
    ai_model: null,
    ai_params: null,
    bypass_sponsorship_filter: false,
    criteria: null,
    has_byo_key: false,
  },
  budget: {
    owner_key: true,
    weekly_token_budget: 1000000,
    spent_this_week: 0,
    granted_by: [],
    by_default: groups.length === 0,
  },
  spend_by_day: [],
  spend_by_purpose: [],
  board: [],
  filters: [],
  sources: [],
  uploads: { total: 0, failed: 0 },
  reports: { open: 0, total: 0 },
  recent_tasks: [],
})

const ok = (body: unknown) =>
  Promise.resolve({ ok: true, status: 200, json: async () => body })

describe('user detail groups', () => {
  const dom = domTest()

  it('adds a group and saves it, saying what will overwrite the edit', async () => {
    let stored: string[] = []
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith(`${BASE_PATH}/admin/api/group-budgets`))
        return ok({ groups: [{ group_name: 'beta' }], catalog_models: [] })
      if (init?.method === 'PUT') {
        stored = JSON.parse(String(init.body)).groups
        return ok({ groups: stored, overwritten_by: ['proxy'] })
      }
      return ok(detail(stored))
    })
    vi.stubGlobal('fetch', fetchMock)
    await dom.render(<UserDetail id={7} onBack={() => {}} />)
    expect(dom.text()).toContain('In no group.')
    expect(dom.text()).toContain('instance default')

    const input = document.querySelector(
      'input[aria-label="Group to add"]',
    ) as HTMLInputElement
    await act(async () => {
      const set = Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        'value',
      )!.set!
      set.call(input, 'beta')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await dom.click('Add')
    await dom.click('Save groups')

    const put = fetchMock.mock.calls.find(([, init]) => init?.method === 'PUT')
    expect(put?.[0]).toContain(`${BASE_PATH}/admin/api/users/7`)
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({ groups: ['beta'] })
    expect(dom.text()).toContain('the trusted proxy (next request)')
    expect(dom.text()).not.toContain('In no group.')
  })

  it('drops a late answer for the person no longer shown', async () => {
    const first = deferred<unknown>()
    const second = deferred<unknown>()
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        if (url.endsWith('/users/1')) return first.promise
        if (url.endsWith('/users/2')) return second.promise
        return ok({ groups: [], catalog_models: [] })
      }),
    )
    const named = (id: number, name: string) => {
      const body = detail([])
      return ok({ ...body, user: { ...body.user, id, name } })
    }
    await dom.render(<UserDetail id={1} onBack={() => {}} />)
    await dom.render(<UserDetail id={2} onBack={() => {}} />)
    await act(async () => second.resolve(await named(2, 'Second')))
    await act(async () => first.resolve(await named(1, 'First')))
    expect(dom.text()).toContain('Second')
    expect(dom.text()).not.toContain('First')
  })

  it('deletes the person after a second click and shows them as being deleted', async () => {
    let deleting: string | null = null
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith(`${BASE_PATH}/admin/api/group-budgets`))
        return ok({ groups: [], catalog_models: [] })
      if (init?.method === 'DELETE') {
        deleting = '2026-12-06T10:00:00Z'
        return ok({
          user_id: 7,
          already: false,
          boards_moved: 0,
          boards_moved_to: null,
          cancelled_tasks: 0,
        })
      }
      const body = detail([])
      return ok({ ...body, user: { ...body.user, deleting_at: deleting } })
    })
    vi.stubGlobal('fetch', fetchMock)
    await dom.render(<UserDetail id={7} onBack={() => {}} />)
    await dom.click('Delete account')
    expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'DELETE')).toBe(
      false,
    )
    await dom.click('Really delete p@example.com?')
    const del = fetchMock.mock.calls.find(([, i]) => i?.method === 'DELETE')
    expect(del?.[0]).toContain(`${BASE_PATH}/admin/api/users/7`)
    expect(dom.text()).toContain('being deleted since')
    expect(dom.text()).not.toContain('Delete account')
  })
})
