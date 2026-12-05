/**
 * Saved views, the storage half: a named set of filter params, the same
 * shape on every list in both job apps. No app imports here on purpose:
 * the kit's ViewBar and the tracker's account-backed store both build on
 * this, and the lint boundary keeps lib/ out of the kit.
 */
export type ViewParams = Record<string, string>
export interface SavedView {
  /** The account row behind it, when the API holds views; absent in the
   *  browser and prefs stores. */
  id?: string
  name: string
  params: ViewParams
  /** Applies on load when the page opened with nothing explicit. */
  is_default?: boolean
}
export interface ViewStore {
  load: (surface: string) => Promise<SavedView[]>
  /**
   * Persist the whole list. A store backed by account rows resolves with
   * the canonical list read back after the writes (ids assigned, the
   * server's default), and rejects with the API's sentence after a
   * refused write; either way its next `load` is the truth. The browser
   * and prefs stores resolve with nothing.
   */
  save: (surface: string, views: SavedView[]) => Promise<SavedView[] | void>
}

/**
 * Payload keys travel with a view and apply with it, but say nothing
 * about which view is active: a column layout changes with every resize,
 * and comparing it would flicker the active tag off mid-drag.
 */
const PAYLOAD_KEYS = new Set(['columns'])

/** Drop empty values so "no filter" compares equal however it is spelled. */
export function normalizeParams(p: ViewParams): ViewParams {
  return Object.fromEntries(
    Object.entries(p)
      .filter(([, v]) => v !== undefined && v !== null && v !== '')
      .sort(([a], [b]) => a.localeCompare(b)),
  )
}
export function sameParams(a: ViewParams, b: ViewParams): boolean {
  const x = normalizeParams(a)
  const y = normalizeParams(b)
  const kx = Object.keys(x).filter((k) => !PAYLOAD_KEYS.has(k))
  const ky = Object.keys(y).filter((k) => !PAYLOAD_KEYS.has(k))
  return kx.length === ky.length && kx.every((k) => x[k] === y[k])
}

/**
 * The durable shape a view is stored in on the account: the page's
 * canonical request, under the names the API echoes, never a build's
 * private wording. Pages keep speaking flat params (their URL names) and
 * these two translate at the store boundary: `q`/`search` is the search,
 * `sort` + `dir` (comma stacks) are the sorts, `columns` (a JSON string)
 * is the column state, and everything else is a filter whose value is a
 * comma list.
 */
export interface ViewState {
  filters: Record<string, string[]>
  sorts: Array<{ key: string; dir: 'asc' | 'desc' }>
  columns?: unknown
  search?: string
}

export function paramsToState(params: ViewParams): ViewState {
  const p = normalizeParams(params)
  const state: ViewState = { filters: {}, sorts: [] }
  const keys = (p.sort ?? '')
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean)
  const dirs = (p.dir ?? '').split(',').map((x) => x.trim())
  state.sorts = keys.map((key, i) => ({
    key,
    dir: dirs[i] === 'asc' ? 'asc' : 'desc',
  }))
  for (const [k, v] of Object.entries(p)) {
    if (k === 'sort' || k === 'dir') continue
    if (k === 'q' || k === 'search') {
      state.search = v
      continue
    }
    if (k === 'columns') {
      try {
        state.columns = JSON.parse(v)
      } catch {
        // Not JSON: dropped rather than stored as a string nobody reads.
      }
      continue
    }
    if (k === 'column_filters') {
      // JSON conditions may contain commas and significant whitespace in text.
      state.filters[k] = [v]
      continue
    }
    state.filters[k] = v
      .split(',')
      .map((x) => x.trim())
      .filter(Boolean)
  }
  return state
}

export function stateToParams(state: unknown): ViewParams {
  const s = (state ?? {}) as Partial<ViewState>
  const params: ViewParams = {}
  for (const [k, v] of Object.entries(s.filters ?? {})) {
    if (Array.isArray(v) && v.length > 0) params[k] = v.map(String).join(',')
  }
  if (Array.isArray(s.sorts) && s.sorts.length > 0) {
    params.sort = s.sorts.map((x) => x.key).join(',')
    params.dir = s.sorts
      .map((x) => (x.dir === 'asc' ? 'asc' : 'desc'))
      .join(',')
  }
  if (typeof s.search === 'string' && s.search !== '') params.q = s.search
  if (s.columns !== undefined && s.columns !== null)
    params.columns = JSON.stringify(s.columns)
  return params
}

/** One account row, as the API serves it. */
export interface ViewRow {
  id: string | number
  page: string
  name: string
  state: unknown
  is_default: boolean
  position?: number
}
/** The writable fields of one account row. */
type ViewBody = { name: string; state: ViewState; is_default: boolean }
export interface ViewApi {
  list: (page: string) => Promise<ViewRow[]>
  create: (page: string, body: ViewBody) => Promise<ViewRow>
  update: (id: string, patch: Partial<ViewBody>) => Promise<unknown>
  remove: (id: string) => Promise<unknown>
}
/** Whether a ViewApi error means the API has no /user/views (an older deploy). */
export function isNotServed(err: unknown): boolean {
  const status = (err as { status?: number } | null)?.status
  return status === 404 || status === 405
}

function viewToBody(v: SavedView): ViewBody {
  return {
    name: v.name,
    state: paramsToState(v.params),
    is_default: v.is_default === true,
  }
}

function rowToView(r: ViewRow): SavedView {
  return {
    id: String(r.id),
    name: r.name,
    params: stateToParams(r.state),
    is_default: r.is_default === true,
  }
}

/**
 * Views on the account, through the API's /user/views rows, by presence:
 * a deploy without the endpoint (404) hands the page to `fallback` (the
 * browser's own storage), and the first
 * successful read of an empty page carries the fallback's views up so
 * nothing anyone named is lost in the move. Saves are diffs against the
 * rows last read: new names are created, changed ones patched, missing
 * ones deleted; the API keeps one default per page and refuses a
 * duplicate name (409), which surfaces to the bar as a rejected save.
 *
 * The default is the server's to switch: when a view becomes the default
 * only ITS row is patched (or created) with is_default true, and the API
 * clears the previous default in the same transaction, so a failed
 * request can never leave the page with no default at all. A deliberate
 * "no default" (nothing becomes the default) still clears the current
 * one. Saves on one page run one at a time, and every save ends by
 * reading the rows back, so a slow earlier save cannot undo a newer
 * choice and the bar always shows what the account holds.
 */
export function remoteViewStore(api: ViewApi, fallback: ViewStore): ViewStore {
  const served = new Map<string, boolean>()
  const known = new Map<string, SavedView[]>()
  const queues = new Map<string, Promise<unknown>>()
  const load = async (page: string): Promise<SavedView[]> => {
    if (served.get(page) === false) return fallback.load(page)
    let rows: ViewRow[]
    try {
      rows = await api.list(page)
    } catch (err) {
      if (isNotServed(err)) served.set(page, false)
      return fallback.load(page)
    }
    served.set(page, true)
    let views = rows.map(rowToView)
    if (views.length === 0) {
      const mine = await fallback.load(page)
      if (mine.length > 0) {
        for (const v of mine) {
          try {
            await api.create(page, viewToBody(v))
          } catch {
            // A name the API refuses stays in the fallback only.
          }
        }
        try {
          views = (await api.list(page)).map(rowToView)
        } catch {
          views = mine
        }
      }
    }
    known.set(page, views)
    return views
  }
  const write = async (page: string, views: SavedView[]): Promise<void> => {
    const before = known.get(page) ?? []
    const byId = new Map(before.filter((v) => v.id).map((v) => [v.id, v]))
    const keep = new Set<string>()
    // Something becomes the default in this save: the server clears the
    // old one with it, so no is_default false goes out for the old one.
    const promoting = views.some(
      (v) =>
        v.is_default === true && (!v.id || byId.get(v.id)?.is_default !== true),
    )
    for (const v of views) {
      if (!v.id) {
        const row = await api.create(page, viewToBody(v))
        v.id = String(row.id)
        keep.add(v.id)
        continue
      }
      keep.add(v.id)
      const prev = byId.get(v.id)
      if (!prev) continue
      // Only what changed: the API rejects explicit nulls, and an
      // unchanged field must not travel at all.
      const patch: Partial<ViewBody> = {}
      if (prev.name !== v.name) patch.name = v.name
      if (
        JSON.stringify(normalizeParams(prev.params)) !==
        JSON.stringify(normalizeParams(v.params))
      )
        patch.state = paramsToState(v.params)
      const wasDefault = prev.is_default === true
      const isDefault = v.is_default === true
      if (isDefault && !wasDefault) patch.is_default = true
      else if (wasDefault && !isDefault && !promoting) patch.is_default = false
      if (Object.keys(patch).length > 0) await api.update(v.id, patch)
    }
    for (const v of before) {
      if (v.id && !keep.has(v.id)) await api.remove(v.id)
    }
  }
  const reconcile = async (page: string): Promise<SavedView[]> => {
    const views = (await api.list(page)).map(rowToView)
    known.set(page, views)
    return views
  }
  const save = (
    page: string,
    views: SavedView[],
  ): Promise<SavedView[] | void> => {
    if (served.get(page) !== true) return fallback.save(page, views)
    // Names travel trimmed, and an empty one is refused here, before
    // anything is queued or sent for the API to refuse.
    for (const v of views) {
      v.name = v.name.trim()
      if (v.name === '') return Promise.reject(new Error('a view needs a name'))
    }
    const run = async (): Promise<SavedView[]> => {
      try {
        await write(page, views)
      } catch (err) {
        // The rows are the truth after a refusal too (a duplicate name,
        // a state too large): read them back so the previous default
        // stays selected, then say why.
        try {
          await reconcile(page)
        } catch {
          // The read failed as well; the bar's own reload will retry.
        }
        throw err
      }
      return reconcile(page)
    }
    // One save at a time per page, in the order they were asked.
    const prior = queues.get(page) ?? Promise.resolve()
    const next = prior.then(run, run)
    queues.set(
      page,
      next.catch(() => {}),
    )
    return next
  }
  return { load, save }
}

export function isSavedView(v: unknown): v is SavedView {
  return (
    typeof v === 'object' &&
    v !== null &&
    typeof (v as SavedView).name === 'string' &&
    typeof (v as SavedView).params === 'object' &&
    (v as SavedView).params !== null
  )
}

const KEY = (surface: string) => `rampx-views:${surface}`

/** The browser's own storage: the admin's store, and the tracker's fallback. */
export const localViewStore: ViewStore = {
  async load(surface) {
    try {
      const raw = localStorage.getItem(KEY(surface))
      const parsed: unknown = raw ? JSON.parse(raw) : []
      return Array.isArray(parsed) ? parsed.filter(isSavedView) : []
    } catch {
      return []
    }
  },
  async save(surface, views) {
    try {
      localStorage.setItem(KEY(surface), JSON.stringify(views))
    } catch {
      // Private mode: the views last for this page only.
    }
  },
}
