'use client'

/**
 * Lists are connections: a client asks for the first `LEDGER_STEP` nodes
 * after a cursor and is given `nodes`, `page_info` and (optionally)
 * `total_count` (job-scripts `api.connections`). This file is the one way
 * a list in either job app reads one, so every list loads, grows, fails
 * and ends the same way:
 *
 * - `useConnection` owns the requests: the first page, each later page,
 *   refresh, retry, and the race between a filter change and a slow reply
 *   (superseded requests are aborted and their answers dropped).
 * - `ConnectionRows` sits at the end of a ledger's `<tbody>` and draws
 *   skeleton rows in the table's own columns, so the first load and every
 *   later page reserve the space their rows will take.
 * - `ConnectionFooter` sits under the table: it loads the next page when
 *   the end of the list nears the viewport, keeps a button for doing it by
 *   hand, says why a page failed with a retry beside it (keeping every row
 *   already loaded), says when the list has ended, and announces each of
 *   those to a screen reader.
 *
 * A list the browser already holds (`useListWindow`) produces the same
 * `ListWindow` shape, so it renders through the same footer.
 */

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { cn } from '@/lib/utils'
import { LEDGER_STEP } from '../../lib/ledger-step'
import { errorMessage, fmtInt } from '../../lib/format'
import { Btn, Spin } from './controls'
import { Skeleton } from './content'
import type { Connection } from '../../lib/connection'

export type { Connection }

/** A failed request, with the status the server answered (0 if none). */
export class ListRequestError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
    this.name = 'ListRequestError'
  }
}

/**
 * GET a JSON body, throwing `ListRequestError` with the server's own
 * sentence (`{error}` from a job-scripts route, `{detail: {message}}`
 * from the API) when it refuses.
 */
export async function fetchListJson<B>(
  url: string,
  signal: AbortSignal,
): Promise<B> {
  const response = await fetch(url, { cache: 'no-store', signal })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = (body as { detail?: { message?: unknown } } | null)?.detail
    const message =
      errorMessage(body) ??
      (typeof detail?.message === 'string' ? detail.message : undefined) ??
      `The server answered ${response.status}.`
    throw new ListRequestError(message, response.status)
  }
  return body as B
}

/**
 * What a footer needs to know about a list, whether the server pages it
 * (`useConnection`) or the browser holds it whole (`useListWindow`).
 */
export interface ListWindow {
  /** Rows rendered now. */
  shown: number
  /** Rows the whole query selects, when known. */
  total: number | null
  /** The first page: still loading, failed, or answered 404 (not deployed). */
  status: 'loading' | 'ready' | 'error' | 'missing'
  /** Why the first page, a later page or a refresh failed. */
  failure: { kind: 'first' | 'more' | 'refresh'; message: string } | null
  hasNextPage: boolean
  /**
   * More than one page has been read (or the held list is longer than
   * one step). A list that arrived whole in one page needs no strip
   * saying it ended: the table's own last row says so.
   */
  paged: boolean
  loadingMore: boolean
  loadMore: () => void
  retry: () => void
}

type Failure = NonNullable<ListWindow['failure']> & { status: number }

interface Snapshot<T, B> {
  query: string
  nodes: T[]
  body: B | null
  /** The latest response's `total_count`, less the rows removed since. */
  total: number | null
  endCursor: string | null
  hasNextPage: boolean
  pages: number
  scrollY: number
}

interface State<T, B> extends Omit<Snapshot<T, B>, 'scrollY'> {
  /** The first page of `query` has answered. */
  ready: boolean
  missing: boolean
  /** Rows of the query before this one, shown until this one answers. */
  previous: T[] | null
  loadingMore: boolean
  refreshing: boolean
  failure: Failure | null
}

/**
 * The last state of each list that asked to be remembered, so coming back
 * to it (the browser's back button, or a link back) shows the rows already
 * read instead of a skeleton, and a back navigation returns to where the
 * reader was. One entry per list, replaced as it changes.
 */
const remembered = new Map<string, Snapshot<unknown, unknown>>()

// Whether the navigation in progress is a history traversal. A popstate
// starts one; any click starts an ordinary navigation instead. Only a
// traversal restores the scroll position: following a link to a list
// opens it at the top, as a link does everywhere else.
let traversing = false
if (typeof window !== 'undefined') {
  window.addEventListener('popstate', () => (traversing = true))
  window.addEventListener('click', () => (traversing = false), true)
}

function fresh<T, B>(query: string, previous: T[] | null): State<T, B> {
  return {
    query,
    nodes: [],
    body: null,
    total: null,
    endCursor: null,
    hasNextPage: false,
    pages: 0,
    ready: false,
    missing: false,
    previous,
    loadingMore: false,
    refreshing: false,
    failure: null,
  }
}

function initial<T, B>(query: string, rememberAs?: string): State<T, B> {
  const snap = rememberAs ? remembered.get(rememberAs) : undefined
  if (snap && snap.query === query) {
    const s = snap as Snapshot<T, B>
    return { ...fresh<T, B>(query, null), ...s, ready: true }
  }
  return fresh(query, null)
}

function failureOf(error: unknown, kind: Failure['kind']): Failure {
  return error instanceof ListRequestError
    ? { kind, message: error.message, status: error.status }
    : {
        kind,
        message:
          error instanceof Error && error.message
            ? error.message
            : 'The request did not complete.',
        status: 0,
      }
}

export interface UseConnection<T, B> extends ListWindow {
  /** This query's rows; while a new query's first page loads, the last
   *  query's rows (see `switching`) so the table keeps its height. */
  nodes: T[]
  /** The latest response, for the envelope fields a list carries beside
   *  its rows (caveats, coverage, filterable). Null until one answers. */
  page: B | null
  /** `nodes` belong to the previous query; render them dimmed and inert. */
  switching: boolean
  /** A refresh is reading the first page again over the shown rows. */
  refreshing: boolean
  /** Read the first page again. Rows stay on screen until it answers. */
  refresh: () => void
  /**
   * For server events: refresh when only the first page is loaded. With
   * later pages loaded a refresh would pull the rows out from under the
   * reader, so it waits for the next explicit refresh instead.
   */
  liveRefresh: () => void
  /** Edit the loaded rows in place (a row resolved, a row removed). */
  update: (edit: (nodes: T[]) => T[]) => void
  /** Take out a row that no longer matches the query, and count it out of
   *  `total` until the next response, whose own total leaves it out. */
  remove: (key: string | number) => void
}

/**
 * Reads a connection a page at a time.
 *
 * `query` is the identity of everything the request depends on except the
 * cursor (filters, search, sort): when it changes the list starts again
 * from the first page and any request for the old one is dropped.
 * `fetchPage` is called with the cursor to read after (null for the first
 * page), the number of nodes to ask for, and a signal that aborts when the
 * request is superseded. `rememberAs` names the list for back navigation.
 */
export function useConnection<T, B extends Connection<T> = Connection<T>>({
  query,
  fetchPage,
  nodeKey,
  rememberAs,
  enabled = true,
}: {
  query: string
  fetchPage: (
    after: string | null,
    first: number,
    signal: AbortSignal,
  ) => Promise<B>
  /** Identity of a node: a row a later page repeats is kept once. */
  nodeKey: (node: T) => string | number
  rememberAs?: string
  /** False holds the first request (a prerequisite still loading). */
  enabled?: boolean
}): UseConnection<T, B> {
  const [state, setState] = useState<State<T, B>>(() =>
    initial<T, B>(query, rememberAs),
  )
  const latest = useRef(state)
  latest.current = state
  const fetchRef = useRef(fetchPage)
  fetchRef.current = fetchPage
  const keyRef = useRef(nodeKey)
  keyRef.current = nodeKey
  const inflight = useRef<AbortController | null>(null)

  const request = useCallback((kind: 'first' | 'more' | 'refresh') => {
    const current = latest.current
    const after = kind === 'more' ? current.endCursor : null
    if (kind === 'more' && (after === null || !current.hasNextPage)) return
    inflight.current?.abort()
    const controller = new AbortController()
    inflight.current = controller
    const forQuery = current.query
    setState((s) =>
      s.query !== forQuery
        ? s
        : {
            ...s,
            failure: null,
            loadingMore: kind === 'more',
            refreshing: kind === 'refresh',
          },
    )
    fetchRef
      .current(after, LEDGER_STEP, controller.signal)
      .then((body) => {
        if (controller.signal.aborted) return
        setState((s) => {
          if (s.query !== forQuery) return s
          const incoming = Array.isArray(body?.nodes) ? body.nodes : []
          let nodes = incoming
          if (kind === 'more') {
            const seen = new Set(s.nodes.map((n) => keyRef.current(n)))
            nodes = [
              ...s.nodes,
              ...incoming.filter((n) => !seen.has(keyRef.current(n))),
            ]
          }
          return {
            ...s,
            nodes,
            body,
            total: body?.total_count ?? null,
            endCursor: body?.page_info?.end_cursor ?? null,
            hasNextPage: Boolean(body?.page_info?.has_next_page),
            pages: kind === 'more' ? s.pages + 1 : 1,
            ready: true,
            missing: false,
            previous: null,
            loadingMore: false,
            refreshing: false,
            failure: null,
          }
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setState((s) => {
          if (s.query !== forQuery) return s
          const failure = failureOf(error, kind)
          // A first page that is not deployed is its own state: it fills
          // in when the API rolls, and it is not a failure to retry.
          if (kind === 'first' && failure.status === 404)
            return { ...s, missing: true, previous: null }
          return {
            ...s,
            previous: kind === 'first' ? null : s.previous,
            loadingMore: false,
            refreshing: false,
            failure,
          }
        })
      })
      .finally(() => {
        if (inflight.current === controller) inflight.current = null
      })
  }, [])

  // A new query starts again, keeping the old rows on screen (dimmed)
  // until its first page answers, so the table does not collapse to a
  // skeleton and spring back on every keystroke.
  if (state.query !== query) {
    const previous = state.ready ? state.nodes : state.previous
    const next = fresh<T, B>(query, previous)
    latest.current = next
    setState(next)
  }

  useEffect(() => {
    if (!enabled) return
    const s = latest.current
    if (s.ready) {
      // Restored from a remembered visit: catch the first page up quietly
      // unless the reader had gone further than it.
      if (s.pages <= 1 && s.failure === null) request('refresh')
      return
    }
    request('first')
  }, [query, enabled, request])

  useEffect(
    () => () => {
      inflight.current?.abort()
      inflight.current = null
    },
    [],
  )

  // Remember the list as it stands, and where the reader was in it.
  useEffect(() => {
    if (!rememberAs || !state.ready) return
    remembered.set(rememberAs, {
      query: state.query,
      nodes: state.nodes,
      body: state.body,
      total: state.total,
      endCursor: state.endCursor,
      hasNextPage: state.hasNextPage,
      pages: state.pages,
      scrollY: remembered.get(rememberAs)?.scrollY ?? 0,
    })
  }, [rememberAs, state])
  useEffect(() => {
    if (!rememberAs) return
    const save = () => {
      const snap = remembered.get(rememberAs)
      if (snap) snap.scrollY = window.scrollY
    }
    window.addEventListener('scroll', save, { passive: true })
    return () => window.removeEventListener('scroll', save)
  }, [rememberAs])
  // Back to a remembered list: the rows are already rendered from the
  // snapshot, so the old position exists to scroll to.
  useLayoutEffect(() => {
    if (!rememberAs || !traversing) return
    traversing = false
    const snap = remembered.get(rememberAs)
    if (snap && snap.query === latest.current.query && snap.scrollY > 0)
      window.scrollTo({ top: snap.scrollY })
    // Mount only: a traversal is a property of arriving.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const loadMore = useCallback(() => {
    const s = latest.current
    if (!s.ready || s.loadingMore || s.refreshing || s.failure) return
    request('more')
  }, [request])
  const retry = useCallback(() => {
    const kind = latest.current.failure?.kind ?? 'first'
    request(kind)
  }, [request])
  const refresh = useCallback(() => {
    request(latest.current.ready ? 'refresh' : 'first')
  }, [request])
  const liveRefresh = useCallback(() => {
    const s = latest.current
    if (!s.ready) return
    if (s.pages <= 1 && !s.loadingMore) request('refresh')
  }, [request])
  const update = useCallback(
    (edit: (nodes: T[]) => T[]) =>
      setState((s) => ({ ...s, nodes: edit(s.nodes) })),
    [],
  )
  const remove = useCallback(
    (key: string | number) =>
      setState((s) => {
        const nodes = s.nodes.filter((n) => keyRef.current(n) !== key)
        if (nodes.length === s.nodes.length) return s
        return {
          ...s,
          nodes,
          total: s.total === null ? null : Math.max(0, s.total - 1),
        }
      }),
    [],
  )

  const switching = !state.ready && state.previous !== null
  const nodes = switching ? (state.previous ?? []) : state.nodes
  const status: ListWindow['status'] = state.missing
    ? 'missing'
    : state.ready
      ? 'ready'
      : state.failure?.kind === 'first'
        ? 'error'
        : 'loading'
  return {
    nodes,
    page: state.body,
    shown: nodes.length,
    total: state.total,
    status,
    failure: state.failure,
    hasNextPage: state.ready && state.hasNextPage,
    paged: state.pages > 1,
    loadingMore: state.loadingMore,
    switching,
    refreshing: state.refreshing || switching,
    loadMore,
    retry,
    refresh,
    liveRefresh,
    update,
    remove,
  }
}

/**
 * A window over a list the client already holds: the first `step` rows,
 * and `step` more each time the end of the list nears the viewport. The
 * alternative was a hard cap with "narrow the search to reach the rest",
 * which read as a list nobody could scroll; the window keeps first
 * paint bounded and lets the scroll reach every row. Resets when the list
 * changes identity (a new filter or sort).
 */
export function useListWindow<T>(
  items: T[],
  step = LEDGER_STEP,
): ListWindow & { rows: T[] } {
  const [n, setN] = useState({ items, n: step })
  const limit = n.items === items ? n.n : step
  const more = useCallback(
    () => setN((x) => ({ items, n: (x.items === items ? x.n : step) + step })),
    [items, step],
  )
  return {
    rows: items.length > limit ? items.slice(0, limit) : items,
    shown: Math.min(items.length, limit),
    total: items.length,
    status: 'ready',
    failure: null,
    hasNextPage: items.length > limit,
    paged: items.length > step,
    loadingMore: false,
    loadMore: more,
    retry: more,
  }
}

/** One column of a skeleton row: how wide its bar is and where it sits. */
export type SkeletonCell =
  'check' | 'wide' | 'text' | 'short' | 'num' | 'tag' | 'chevron'

const BAR: Record<Exclude<SkeletonCell, 'chevron'>, string> = {
  check: 'h-3.5 w-3.5 rounded-sm',
  wide: 'w-48 max-w-full',
  text: 'w-28 max-w-full',
  short: 'w-16',
  num: 'ml-auto w-10',
  tag: 'h-4 w-16 rounded',
}

/**
 * Skeleton rows in the table's own columns: the last children of a
 * ledger's `<tbody>`. They stand in for the first page while it loads
 * and for the next page while it is on its way, so a page's rows land in
 * space that was already theirs. `cells` names each column's shape, in
 * order, matching the header.
 */
export function ConnectionRows({
  list,
  cells,
  dense,
}: {
  list: Pick<ListWindow, 'status' | 'loadingMore' | 'shown'>
  cells: SkeletonCell[]
  /** Match `Tr dense`. */
  dense?: boolean
}) {
  const first = list.status === 'loading' && list.shown === 0
  if (!first && !list.loadingMore) return null
  const count = first ? SKELETON_ROWS_FIRST : SKELETON_ROWS_MORE
  return (
    <>
      {Array.from({ length: count }, (_, r) => (
        <tr
          key={`skeleton-${r}`}
          aria-hidden
          className={cn(
            dense ? 'h-10' : 'h-11',
            'border-b border-[var(--x-hair)] last:border-0',
          )}
        >
          {cells.map((cell, c) => (
            <td key={c} className={cell === 'chevron' ? 'w-8 pr-3' : 'px-4'}>
              {cell !== 'chevron' && (
                <Skeleton className={cn('h-3', BAR[cell])} />
              )}
            </td>
          ))}
        </tr>
      ))}
    </>
  )
}

/** Enough rows to fill a laptop viewport under a page header. */
const SKELETON_ROWS_FIRST = 8
/** A visible promise that more is coming, without pushing the footer
 *  far below the fold. */
const SKELETON_ROWS_MORE = 3

/**
 * The nearest ancestor that scrolls, so a list inside a drawer starts
 * loading before its end is reached as one on the page does.
 */
function scrollParent(el: HTMLElement): HTMLElement | null {
  for (let p = el.parentElement; p; p = p.parentElement) {
    const { overflowY } = getComputedStyle(p)
    if (overflowY === 'auto' || overflowY === 'scroll') return p
  }
  return null
}

/**
 * The strip under a list. It is always one line tall, so the states
 * below never move the page:
 *
 * - more to read: "200 of 8,503 companies", and the next page loads as
 *   the strip nears the viewport (with "Load more" for doing it by hand);
 * - loading: the same count with "Loading more" (the skeleton rows above
 *   are the visible promise);
 * - a later page or a refresh failed: the server's sentence and Retry,
 *   with every loaded row kept; loading pauses until Retry;
 * - ended: "All 8,503 companies".
 *
 * A first page that failed, is not deployed, or is empty renders its own
 * block instead (`empty` is the sentence for no rows). Each change is
 * announced politely; a failure is announced at once.
 */
export function ConnectionFooter({
  list,
  noun,
  empty,
  countedElsewhere,
  className,
}: {
  list: ListWindow
  /** Plural noun for the rows: "companies". */
  noun: string
  /** The surface shows the count itself (a sticky bar): the strip keeps
   *  only the loading, failure and end states. */
  countedElsewhere?: boolean
  /** What an empty answer means here, worded for the filters in play. */
  empty: ReactNode
  className?: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const { status, failure, hasNextPage, loadingMore, loadMore, retry } = list
  const auto = status === 'ready' && hasNextPage && !loadingMore && !failure

  useEffect(() => {
    const el = ref.current
    if (!el || !auto || typeof IntersectionObserver === 'undefined') return
    // Re-created after every page, so a page too short to push the strip
    // out of view loads the next one straight away.
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) loadMore()
      },
      { root: scrollParent(el), rootMargin: PRELOAD_MARGIN },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [auto, loadMore, list.shown])

  const announcement = useAnnouncement(list, noun)

  if (status === 'missing' || (status === 'error' && list.shown === 0)) {
    return (
      <div className={cn('px-4 py-6', className)}>
        <LoadState
          state={status === 'missing' ? 'missing' : 'error'}
          noun={noun}
          detail={failure?.message}
          onRetry={status === 'error' ? retry : undefined}
        />
      </div>
    )
  }
  if (status === 'loading') return null
  if (list.shown === 0 && !failure) {
    return <EmptyText>{empty}</EmptyText>
  }
  const live = (
    <span className="sr-only" aria-live="polite">
      {announcement}
    </span>
  )
  if (
    !hasNextPage &&
    !loadingMore &&
    !failure &&
    (!list.paged || countedElsewhere)
  )
    return live

  const count =
    list.total !== null
      ? `${fmtInt(list.shown)} of ${fmtInt(list.total)} ${noun}`
      : `${fmtInt(list.shown)} ${noun}`
  return (
    <div
      ref={ref}
      className={cn(
        'flex min-h-10 flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-[var(--x-hair)] px-4 py-1.5 text-xs text-[var(--x-slate)]',
        className,
      )}
    >
      <span className="tabular-nums">
        {countedElsewhere
          ? null
          : !hasNextPage && !failure
            ? list.total !== null && list.total > 0
              ? `All ${fmtInt(list.total)} ${noun}`
              : `All ${count}`
            : count}
      </span>
      {failure ? (
        <span className="flex min-w-0 items-center gap-2">
          <span role="alert" className="text-[var(--x-danger)]">
            {failure.kind === 'refresh'
              ? `Could not refresh; showing what last loaded. ${failure.message}`
              : `Could not load more ${noun}. ${failure.message}`}
          </span>
          <Btn size="sm" onClick={retry}>
            Retry
          </Btn>
        </span>
      ) : hasNextPage || loadingMore ? (
        // One control in both states: it does not swap for a different
        // element, and its width is the longer label's, so nothing moves
        // when a page starts or lands.
        <Btn
          size="sm"
          variant="ghost"
          onClick={loadMore}
          disabled={loadingMore}
          aria-busy={loadingMore || undefined}
          className="min-w-32 disabled:cursor-wait disabled:opacity-100"
        >
          {loadingMore && <Spin className="h-3.5 w-3.5" />}
          {loadingMore ? 'Loading more' : 'Load more'}
        </Btn>
      ) : null}
      {live}
    </div>
  )
}

/** Start the next page this far before the end of the list is visible:
 *  about two screens of rows at desktop height, so a steady scroll
 *  rarely reaches the skeleton. */
const PRELOAD_MARGIN = '0px 0px 1200px 0px'

function useAnnouncement(list: ListWindow, noun: string): string {
  const [message, setMessage] = useState('')
  const before = useRef({ shown: list.shown, loadingMore: list.loadingMore })
  useEffect(() => {
    const was = before.current
    before.current = { shown: list.shown, loadingMore: list.loadingMore }
    if (was.loadingMore && !list.loadingMore && list.shown > was.shown) {
      const added = list.shown - was.shown
      setMessage(
        `Loaded ${fmtInt(added)} more ${noun}; ${fmtInt(list.shown)}${
          list.total !== null ? ` of ${fmtInt(list.total)}` : ''
        } shown.${list.hasNextPage ? '' : ' End of the list.'}`,
      )
    } else if (!was.loadingMore && list.loadingMore) {
      setMessage(`Loading more ${noun}.`)
    }
  }, [list.shown, list.loadingMore, list.total, list.hasNextPage, noun])
  return message
}

/**
 * The two ways an async surface fails, worded the same everywhere.
 *
 * Both were hand-rolled about ten times across the two apps, in three
 * different wrappers, with the sentence retyped each time. A reader should
 * not have to tell from the typography whether a page is broken or merely
 * waiting on a deploy, and neither should be mistaken for an empty result:
 * `EmptyText` says "there is nothing", this says "we could not find out".
 *
 * `noun` names what failed to load, lowercase and without an article:
 * "companies", "board analytics", "the pipeline". *
 * A failure says what the server said and offers Retry; a 404 means the
 * endpoint is not deployed yet and fills in on its own, so it offers none.
 */
export function LoadState({
  state,
  noun,
  detail,
  onRetry,
}: {
  state: 'missing' | 'error'
  noun: string
  /** The server's sentence, when it gave one. */
  detail?: string
  /** Read again; without it the sentence points at the page's refresh. */
  onRetry?: () => void
}) {
  return (
    // These replace a skeleton, so they are a CHANGE in a live region and
    // do announce. Without one, the only signal that a surface resolved
    // into "we could not find out" rather than into content was visual.
    <div
      role="status"
      className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm leading-relaxed text-[var(--x-slate)]"
    >
      <span>
        {state === 'missing'
          ? `The ${noun} endpoint is not deployed yet; this fills in on its own once the API rolls.`
          : `Could not load ${noun}.${detail ? ` ${detail}` : ''}${onRetry ? '' : ' Try a refresh.'}`}
      </span>
      {onRetry && (
        <Btn size="sm" onClick={onRetry}>
          Retry
        </Btn>
      )}
    </div>
  )
}

/** The sentence for a list or block with nothing in it. */
export function EmptyText({ children }: { children: ReactNode }) {
  return (
    <p
      role="status"
      className="px-4 py-8 text-center text-sm text-[var(--x-ash)]"
    >
      {children}
    </p>
  )
}
