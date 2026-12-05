import { describe, expect, it } from 'vitest'
import {
  isSavedView,
  normalizeParams,
  paramsToState,
  remoteViewStore,
  sameParams,
  stateToParams,
  type SavedView,
  type ViewApi,
  type ViewRow,
} from './saved-views'

describe('saved views', () => {
  it('treats empty values as absent', () => {
    expect(normalizeParams({ q: '', kind: 'a', b: '' })).toEqual({ kind: 'a' })
    expect(sameParams({ q: '', kind: 'a' }, { kind: 'a' })).toBe(true)
    expect(sameParams({}, { q: '' })).toBe(true)
  })
  it('compares sets, not order', () => {
    expect(sameParams({ a: '1', b: '2' }, { b: '2', a: '1' })).toBe(true)
    expect(sameParams({ a: '1' }, { a: '2' })).toBe(false)
    expect(sameParams({ a: '1' }, { a: '1', b: '1' })).toBe(false)
  })
  it('validates stored shapes', () => {
    expect(isSavedView({ name: 'x', params: { a: '1' } })).toBe(true)
    expect(isSavedView({ name: 'x' })).toBe(false)
    expect(isSavedView(null)).toBe(false)
  })
})

describe('view state translation', () => {
  it('stores the canonical request shape and reads it back', () => {
    const params = {
      statuses: 'applied,interviewing',
      source: 'Google',
      q: 'staff',
      sort: 'date_posted,company',
      dir: 'desc,asc',
      columns: '[{"colId":"company","hide":false}]',
    }
    const state = paramsToState(params)
    expect(state).toEqual({
      filters: { statuses: ['applied', 'interviewing'], source: ['Google'] },
      sorts: [
        { key: 'date_posted', dir: 'desc' },
        { key: 'company', dir: 'asc' },
      ],
      search: 'staff',
      columns: [{ colId: 'company', hide: false }],
    })
    expect(stateToParams(state)).toEqual(params)
  })
  it('reads a sparse or foreign state without throwing', () => {
    expect(stateToParams(null)).toEqual({})
    expect(stateToParams({ filters: { kind: [] }, sorts: [] })).toEqual({})
    expect(stateToParams({ search: 'x' })).toEqual({ q: 'x' })
  })
  it('ignores the column payload when deciding which view is active', () => {
    expect(
      sameParams({ q: 'a', columns: '[1]' }, { q: 'a', columns: '[2]' }),
    ).toBe(true)
    expect(sameParams({ q: 'a', columns: '[1]' }, { q: 'b' })).toBe(false)
  })
})

describe('remoteViewStore', () => {
  const fallbackOf = (initial: SavedView[]) => {
    const mem = new Map<string, SavedView[]>([['p', initial]])
    return {
      store: {
        load: async (s: string) => mem.get(s) ?? [],
        save: async (s: string, v: SavedView[]) => {
          mem.set(s, v)
        },
      },
      mem,
    }
  }
  const apiOf = (rows: ViewRow[], opts: { notServed?: boolean } = {}) => {
    const calls: string[] = []
    let seq = 100
    const api: ViewApi = {
      list: async (page) => {
        if (opts.notServed)
          throw Object.assign(new Error('nf'), { status: 404 })
        calls.push(`list ${page}`)
        return rows.filter((r) => r.page === page)
      },
      create: async (page, body) => {
        calls.push(`create ${page} ${body.name}`)
        const row: ViewRow = {
          id: ++seq,
          page,
          ...body,
          is_default: body.is_default,
        }
        rows.push(row)
        return row
      },
      update: async (id, patch) => {
        calls.push(`update ${id} ${Object.keys(patch).sort().join('+')}`)
        const row = rows.find((r) => String(r.id) === id)
        if (row) {
          Object.assign(row, patch)
          // As the server does: one default per page, cleared in the
          // same transaction that sets the new one.
          if (patch.is_default === true)
            for (const other of rows)
              if (other.page === row.page && other !== row)
                other.is_default = false
        }
      },
      remove: async (id) => {
        calls.push(`remove ${id}`)
        const i = rows.findIndex((r) => String(r.id) === id)
        if (i >= 0) rows.splice(i, 1)
      },
    }
    return { api, calls, rows }
  }

  it('falls back when the API has no views endpoint', async () => {
    const fb = fallbackOf([{ name: 'mine', params: { q: 'x' } }])
    const { api } = apiOf([], { notServed: true })
    const store = remoteViewStore(api, fb.store)
    expect(await store.load('p')).toEqual([
      { name: 'mine', params: { q: 'x' } },
    ])
    await store.save('p', [])
    expect(fb.mem.get('p')).toEqual([])
  })
  it('carries fallback views up on the first empty read', async () => {
    const fb = fallbackOf([{ name: 'mine', params: { q: 'x' } }])
    const { api, calls } = apiOf([])
    const store = remoteViewStore(api, fb.store)
    const views = await store.load('p')
    expect(calls).toEqual(['list p', 'create p mine', 'list p'])
    expect(views).toEqual([
      { id: '101', name: 'mine', params: { q: 'x' }, is_default: false },
    ])
  })
  it('saves as a diff: create, patch, delete', async () => {
    const fb = fallbackOf([])
    const { api, calls } = apiOf([
      {
        id: 1,
        page: 'p',
        name: 'a',
        state: { filters: { k: ['1'] } },
        is_default: false,
      },
      {
        id: 2,
        page: 'p',
        name: 'b',
        state: { filters: { k: ['2'] } },
        is_default: true,
      },
    ])
    const store = remoteViewStore(api, fb.store)
    const views = await store.load('p')
    calls.length = 0
    await store.save('p', [
      { ...views[0], name: 'a2', is_default: true },
      { name: 'c', params: { k: '3' } },
    ])
    // Every save ends by reading the rows back: the canonical list.
    expect(calls).toEqual([
      'update 1 is_default+name',
      'create p c',
      'remove 2',
      'list p',
    ])
  })

  const twoRows = (): ViewRow[] => [
    {
      id: 1,
      page: 'p',
      name: 'a',
      state: { filters: { k: ['1'] } },
      is_default: true,
    },
    {
      id: 2,
      page: 'p',
      name: 'b',
      state: { filters: { k: ['2'] } },
      is_default: false,
    },
  ]

  it('switches the default with one patch, the new one only', async () => {
    const { api, calls } = apiOf(twoRows())
    const store = remoteViewStore(api, fallbackOf([]).store)
    const views = await store.load('p')
    calls.length = 0
    const canonical = await store.save('p', [
      { ...views[0], is_default: false },
      { ...views[1], is_default: true },
    ])
    // The server clears the old default in the same transaction, so the
    // old default's is_default false never goes out.
    expect(calls).toEqual(['update 2 is_default', 'list p'])
    expect(Array.isArray(canonical) && canonical.map((v) => v.id)).toEqual([
      '1',
      '2',
    ])
  })

  it('a new default is one create; the old default is left to the server', async () => {
    const { api, calls } = apiOf(twoRows())
    const store = remoteViewStore(api, fallbackOf([]).store)
    const views = await store.load('p')
    calls.length = 0
    await store.save('p', [
      { ...views[0], is_default: false },
      views[1],
      { name: 'c', params: { k: '3' }, is_default: true },
    ])
    expect(calls).toEqual(['create p c', 'list p'])
  })

  it('a deliberate no-default still clears the current one', async () => {
    const { api, calls } = apiOf(twoRows())
    const store = remoteViewStore(api, fallbackOf([]).store)
    const views = await store.load('p')
    calls.length = 0
    await store.save('p', [{ ...views[0], is_default: false }, views[1]])
    expect(calls).toEqual(['update 1 is_default', 'list p'])
  })

  it('reads the rows back after a refused write, then rethrows', async () => {
    const { api, calls } = apiOf(twoRows())
    const failing: ViewApi = {
      ...api,
      update: async () => {
        calls.push('update refused')
        throw Object.assign(new Error('a view named b already exists'), {
          status: 409,
        })
      },
    }
    const store = remoteViewStore(failing, fallbackOf([]).store)
    const views = await store.load('p')
    calls.length = 0
    await expect(
      store.save('p', [
        { ...views[0], is_default: false },
        { ...views[1], is_default: true },
      ]),
    ).rejects.toThrow('already exists')
    expect(calls).toEqual(['update refused', 'list p'])
    // The store's truth is still the server's: a is the default.
    const again = await store.load('p')
    expect(again.find((v) => v.is_default)?.id).toBe('1')
  })

  it('refuses an empty name before any request', async () => {
    const { api, calls } = apiOf(twoRows())
    const store = remoteViewStore(api, fallbackOf([]).store)
    const views = await store.load('p')
    calls.length = 0
    await expect(
      store.save('p', [...views, { name: '   ', params: { k: '9' } }]),
    ).rejects.toThrow('needs a name')
    expect(calls).toEqual([])
  })

  it('runs overlapping saves one at a time, in order', async () => {
    const { api, calls, rows } = apiOf(twoRows())
    let release: () => void = () => {}
    const slow: ViewApi = {
      ...api,
      update: async (id, patch) => {
        if (id === '2') await new Promise<void>((r) => (release = r))
        return api.update(id, patch)
      },
    }
    const store = remoteViewStore(slow, fallbackOf([]).store)
    const views = await store.load('p')
    calls.length = 0
    // First save: b becomes the default (slow). Second: a renamed.
    const first = store.save('p', [
      { ...views[0], is_default: false },
      { ...views[1], is_default: true },
    ])
    // The bar builds a save on its optimistic state, so the second carries
    // the first's default choice and adds a rename.
    const second = store.save('p', [
      { ...views[0], name: 'a2', is_default: false },
      { ...views[1], is_default: true },
    ])
    await new Promise((r) => setTimeout(r, 0))
    // The second has not started while the first is in flight.
    expect(calls).toEqual([])
    release()
    await first
    await second
    expect(calls[0]).toBe('update 2 is_default')
    expect(calls[1]).toBe('list p')
    expect(calls.slice(2)).toEqual(['update 1 name', 'list p'])
    expect(rows.find((r) => r.id === 1)?.name).toBe('a2')
  })
})
