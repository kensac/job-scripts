'use client'

import { useEffect, useRef, useState } from 'react'
import { Btn, Input, Tag, labelType, quietLink } from './kit'
import { cn } from '@/lib/utils'
import {
  localViewStore,
  normalizeParams,
  remoteViewStore,
  sameParams,
  type SavedView,
  type ViewApi,
  type ViewParams,
  type ViewRow,
  type ViewStore,
} from '@/lib/saved-views'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Saved views: a named state of one list page, the same bar on every list
 * in both apps (Kanishk: "the point of a view is to get back to a page
 * with particular filtering and sorting; each page should have several,
 * and clicking one applies all of it").
 *
 * A view is nothing more than the params a page already reads (statuses,
 * source, search, sort, columns...), so applying one is the page setting
 * those params through its own setters, and saving one is the page
 * handing over what it currently holds (plus what `snapshot` adds at save
 * time, like a column layout). The bar owns none of the filtering.
 * Built-in lenses are views the page declares; saved ones live in a store
 * (the account's /user/views rows where the API serves them, the browser
 * otherwise), and the active view is whichever set
 * equals the current params. One view per page can be the default: it
 * applies on load when the page opened with nothing explicit (`pristine`).
 */
export type { SavedView, ViewParams, ViewStore } from '@/lib/saved-views'
export { localViewStore, normalizeParams, sameParams } from '@/lib/saved-views'

// The admin's account rows, through the /job-scripts/api/views proxy; the
// browser store covers a deploy without the endpoint.
async function adminViewCall<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const res = await fetch(`${BASE_PATH}/admin/api/views${path}`, {
    method,
    headers: body !== undefined ? { 'content-type': 'application/json' } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  })
  if (!res.ok) {
    const payload = (await res.json().catch(() => null)) as {
      error?: { code?: string; message?: string }
    } | null
    throw Object.assign(
      new Error(
        payload?.error?.message ?? `views request failed (${res.status})`,
      ),
      {
        status: res.status,
        code: payload?.error?.code ?? `HTTP_${res.status}`,
      },
    )
  }
  return res.json() as Promise<T>
}
const adminViewApi: ViewApi = {
  list: (page) =>
    adminViewCall<{ views?: ViewRow[] }>(
      'GET',
      `?page=${encodeURIComponent(page)}`,
    ).then((r) => (Array.isArray(r?.views) ? r.views : [])),
  create: (page, body) => adminViewCall('POST', '', { page, ...body }),
  update: (id, patch) =>
    adminViewCall('PATCH', `/${encodeURIComponent(id)}`, patch),
  remove: (id) => adminViewCall('DELETE', `/${encodeURIComponent(id)}`),
}
export const adminViewStore: ViewStore = remoteViewStore(
  adminViewApi,
  localViewStore,
)

export function ViewBar({
  surface,
  current,
  onApply,
  builtins = [],
  store = adminViewStore,
  pristine = true,
  snapshot,
}: {
  /** Storage key; one per list page. */
  surface: string
  /** What the page holds right now, in the page's own param names. */
  current: ViewParams
  /** Set the page's filters to these params (missing keys mean cleared). */
  onApply: (params: ViewParams) => void
  /** The page's fixed lenses, rendered first. */
  builtins?: Array<{ label: string; params: ViewParams; count?: string }>
  store?: ViewStore
  /**
   * True while the page holds nothing anyone asked for (no deep link, no
   * restored filters): the default view, if one exists, applies then and
   * only then. A page that restores state asynchronously passes false
   * until that restore has landed.
   */
  pristine?: boolean
  /** Payload attached at save time that is not identity: a column layout. */
  snapshot?: () => ViewParams
}) {
  const [views, setViews] = useState<SavedView[]>([])
  const [loaded, setLoaded] = useState(false)
  const [mode, setMode] = useState<'idle' | 'naming' | 'renaming'>('idle')
  const [name, setName] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const defaultAppliedRef = useRef(false)
  // The most recent save; an earlier one settling later must not paint
  // over a newer choice, in either direction.
  const saveSeqRef = useRef(0)

  useEffect(() => {
    let stale = false
    store.load(surface).then((v) => {
      if (stale) return
      setViews(v)
      setLoaded(true)
    })
    return () => {
      stale = true
    }
  }, [store, surface])

  // The default applies once, when the views have loaded and the page
  // still holds nothing explicit. A deep link or a restored filter set
  // wins over it, which is what makes a link mean what it says.
  const defaultView = views.find((v) => v.is_default) ?? null
  useEffect(() => {
    if (!loaded || !pristine || defaultAppliedRef.current) return
    defaultAppliedRef.current = true
    if (defaultView && !sameParams(defaultView.params, current)) {
      onApply(defaultView.params)
    }
    // current and onApply are read once, at the moment the default lands.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, pristine, defaultView])

  const isEmpty = Object.keys(normalizeParams(current)).length === 0
  const activeSaved = views.find((v) => sameParams(v.params, current)) ?? null
  const activeBuiltin =
    builtins.find((b) => sameParams(b.params, current)) ?? null
  // Save is offered only for a set nobody has named yet.
  const canSave = !isEmpty && activeSaved === null && activeBuiltin === null

  const persist = (next: SavedView[]) => {
    const seq = ++saveSeqRef.current
    setViews(next)
    setProblem(null)
    store
      .save(surface, next)
      .then((canonical) => {
        // An account-backed store hands back what it holds after the
        // writes (ids for new views, the server's default).
        if (seq !== saveSeqRef.current) return
        if (Array.isArray(canonical)) setViews(canonical)
      })
      .catch((err: unknown) => {
        // The API refused (a duplicate name, a state too large, a blip):
        // the bar shows the store's truth again, previous default
        // included, and says why.
        if (seq !== saveSeqRef.current) return
        const message = (err as { message?: string } | null)?.message
        setProblem(message ?? 'could not save this view')
        store
          .load(surface)
          .then((v) => {
            if (seq === saveSeqRef.current) setViews(v)
          })
          .catch(() => {})
      })
  }
  const paramsNow = (): ViewParams => ({
    ...normalizeParams(current),
    ...(snapshot ? normalizeParams(snapshot()) : {}),
  })
  const saveCurrent = () => {
    const n = name.trim()
    if (!n) return
    const existing = views.find((v) => v.name === n)
    persist(
      existing
        ? views.map((v) => (v === existing ? { ...v, params: paramsNow() } : v))
        : [...views, { name: n, params: paramsNow() }],
    )
    setMode('idle')
    setName('')
  }
  const rename = () => {
    const n = name.trim()
    if (!n || !activeSaved) return
    if (views.some((v) => v !== activeSaved && v.name === n)) {
      setProblem(`a view named ${n} already exists here`)
      return
    }
    persist(views.map((v) => (v === activeSaved ? { ...v, name: n } : v)))
    setMode('idle')
    setName('')
  }
  const setDefault = (target: SavedView | null) =>
    persist(views.map((v) => ({ ...v, is_default: v === target })))
  const update = () => {
    if (!activeSaved) return
    persist(
      views.map((v) => (v === activeSaved ? { ...v, params: paramsNow() } : v)),
    )
  }

  const editing = mode !== 'idle'
  // The bar's own verbs are inline text that acts, so they wear the kit's
  // one resting affordance rather than a hand-typed copy of it that had
  // drifted onto the invisible smoke underline.
  const verb = `text-[11px] text-[var(--x-slate)] hover:text-[var(--x-ink)] ${quietLink}`

  return (
    <div className="flex flex-wrap items-center gap-1.5 border-b border-[var(--x-hair)] px-3 py-2">
      <span className={cn('mr-1', labelType)}>Views</span>
      {builtins.map((b) => (
        <Tag
          key={`b:${b.label}`}
          tone={activeBuiltin?.label === b.label ? 'accent' : 'quiet'}
          onClick={() => onApply(b.params)}
        >
          {b.label}
          {b.count !== undefined ? ` ${b.count}` : ''}
        </Tag>
      ))}
      {views.map((v) => (
        <Tag
          key={`v:${v.id ?? v.name}`}
          tone={activeSaved === v ? 'accent' : 'quiet'}
          onClick={() => onApply(v.params)}
          title={v.is_default ? 'Opens by default' : undefined}
        >
          {v.is_default ? '★ ' : ''}
          {v.name}
        </Tag>
      ))}
      {activeSaved && !editing && (
        <span className="ml-1 flex items-center gap-2">
          {snapshot && (
            <button type="button" className={verb} onClick={update}>
              update with current columns
            </button>
          )}
          <button
            type="button"
            className={verb}
            onClick={() => {
              setName(activeSaved.name)
              setMode('renaming')
            }}
          >
            rename
          </button>
          {activeSaved.is_default ? (
            <button
              type="button"
              className={verb}
              onClick={() => setDefault(null)}
            >
              not the default
            </button>
          ) : (
            <button
              type="button"
              className={verb}
              onClick={() => setDefault(activeSaved)}
            >
              open by default
            </button>
          )}
          <button
            type="button"
            className={verb}
            onClick={() => persist(views.filter((v) => v !== activeSaved))}
          >
            forget this view
          </button>
        </span>
      )}
      {canSave && !editing && (
        <Tag tone="neutral" onClick={() => setMode('naming')}>
          save as a view
        </Tag>
      )}
      {editing && (
        <span className="flex items-center gap-1.5">
          <Input
            aria-label={mode === 'renaming' ? 'New view name' : 'View name'}
            autoFocus
            placeholder={mode === 'renaming' ? 'new name' : 'name this view'}
            className="h-7 w-44 text-xs"
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                if (mode === 'renaming') rename()
                else saveCurrent()
              }
              if (e.key === 'Escape') setMode('idle')
            }}
          />
          <Btn
            size="sm"
            variant="primary"
            onClick={mode === 'renaming' ? rename : saveCurrent}
          >
            {mode === 'renaming' ? 'Rename' : 'Save'}
          </Btn>
          <Btn size="sm" variant="ghost" onClick={() => setMode('idle')}>
            Cancel
          </Btn>
        </span>
      )}
      {problem && (
        <span className="text-[11px] text-[var(--x-danger)]">{problem}</span>
      )}
      {loaded && views.length === 0 && !canSave && !editing && (
        <span className="text-[11px] text-[var(--x-ash)]">
          filter the list, then save it as a view
        </span>
      )}
    </div>
  )
}
