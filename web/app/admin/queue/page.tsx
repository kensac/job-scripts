'use client'

import { UserFilter } from '../ui/users'
import { ViewBar } from '../ui/views'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { toast } from 'sonner'
import { Ban, Loader2 } from 'lucide-react'
import {
  ConfirmBtn,
  ConnectionFooter,
  ConnectionRows,
  fetchListJson,
  FooterBar,
  Ledger,
  LedgerHead,
  LiveBadge,
  LoadState,
  PageHeader,
  Panel,
  RefreshButton,
  SectionLabel,
  SetFilter,
  Skeleton,
  TableSkeleton,
  useConnection,
  type Connection,
  TabRow,
  Tag,
  Th,
  ToolbarRow,
} from '@/app/admin/ui/kit'
import { errorMessage, fmtInt, humanize } from '@/app/admin/lib/format'
import { useLiveFeed } from '@/hooks/useLiveFeed'
import { type TaskEvent } from '@/lib/jobs/tracker/realtime'
import { BatchesTab } from './batches-tab'
import { FailuresTab } from './failures-tab'
import { OverviewTab } from './overview-tab'
import { SUMMARY_STATUSES, SummaryMatrix, SummaryStrip } from './summary-tab'
import {
  canCancel,
  TaskRow,
  WorkersStrip,
  type QueueData,
  type QueueTask,
} from './tasks-tab'
import { BASE_PATH } from '@/lib/base-path'

/** A comma-list URL param as a set; absent is the empty set. */
function commaList(v: string | null | undefined): string[] {
  return (v ?? '')
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean)
}

/** Writes each list as a comma-list param; an empty list removes it. */
function setLists(p: URLSearchParams, values: Record<string, string[]>) {
  for (const [key, list] of Object.entries(values)) {
    if (list.length === 0) p.delete(key)
    else p.set(key, list.join(','))
  }
}

/** `${BASE_PATH}/admin/api/tasks`: a connection of tasks, with the queue's
 *  summary, vocabulary and capability echoes beside it. */
type QueueConnection = Connection<QueueTask> &
  Omit<QueueData, 'rows' | 'has_more'>

/** What the task list opens on: everything not finished well. */
const DEFAULT_STATUSES = [
  'pending',
  'waiting',
  'running',
  'awaiting_batch',
  'failed',
]
const ALL_STATUSES = 'all'

const TABS = ['tasks', 'batches', 'failures', 'summary', 'overview'] as const
type Tab = (typeof TABS)[number]

/**
 * The worker queue as a proper ledger table: one row per task, inline
 * progress, expandable detail (payload, error, retry, the tasks below it,
 * history), live row updates
 * from the event stream - no polling.
 */
export default function QueuePage() {
  // Sent as comma lists once the API has echoed `filters`; until then the
  // controls are single-select (an older API would read "a,b" as one
  // literal status).
  const [listFilters, setListFilters] = useState(false)
  // Names for the source filter, fetched once: ~90% of the queue is
  // per-source ingest tasks now, and cutting to one board needs a name.
  const [sourceNames, setSourceNames] = useState<string[]>([])
  const [sourceNamesFailed, setSourceNamesFailed] = useState(false)
  useEffect(() => {
    // The names shape: a picker needs the vocabulary, not 751 rows of
    // pull state.
    fetch(`${BASE_PATH}/admin/api/admin-sources?only=names`, {
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d: { names?: string[] }) => {
        setSourceNames(Array.isArray(d.names) ? d.names : [])
        setSourceNamesFailed(false)
      })
      // A swallowed failure made the whole Source menu vanish with
      // nothing said; the render notes the loss instead.
      .catch(() => setSourceNamesFailed(true))
  }, [])
  const searchParams = useSearchParams()
  const pathname = usePathname()
  const router = useRouter()
  const [deepLinked] = useState(() =>
    ['status', 'kind', 'source', 'worker', 'user'].some((k) =>
      searchParams.has(k),
    ),
  )
  // The filters live in the URL too (?status=&kind=&source=&worker=, each
  // a comma list): a view of one worker's tasks or one kind's failures is
  // linkable, which is what the dashboard's health alerts need, and Back
  // undoes a filter instead of leaving the page.
  //
  // With no status in the URL the list opens on what is not finished well:
  // waiting, held and failed tasks. Done tasks are over 99% of the queue
  // (production, 2026-11-29), so an unfiltered list opened on noise.
  // `status=all` is the explicit "every status", since an absent param now
  // means this default.
  const status = useMemo(() => {
    const raw = searchParams.get('status')
    if (raw === null) return DEFAULT_STATUSES
    if (raw === ALL_STATUSES) return []
    return commaList(raw)
  }, [searchParams])
  const kind = useMemo(
    () => commaList(searchParams.get('kind')),
    [searchParams],
  )
  const source = useMemo(
    () => commaList(searchParams.get('source')),
    [searchParams],
  )
  const worker = useMemo(
    () => commaList(searchParams.get('worker')),
    [searchParams],
  )
  // User scoping (job-scripts #362): this is a multi-user application and
  // every admin list narrows to one or more accounts the same way.
  const user = useMemo(
    () => commaList(searchParams.get('user')),
    [searchParams],
  )
  const [filterable, setFilterable] = useState<string[] | null>(null)

  // The task list. The cursor is the id of the last row SHOWN, not the
  // last row a page returned: live events prepend rows and evict the
  // oldest past a cap, and continuing from a row no longer on screen
  // would leave a gap. Ids only fall going down the list, so reading
  // before the last shown id never repeats or skips a task.
  const lastShownId = useRef<string | null>(null)
  const listQuery = JSON.stringify([status, kind, source, worker, user])
  const list = useConnection<QueueTask, QueueConnection>({
    query: listQuery,
    nodeKey: (t) => t.id,
    fetchPage: (after, first, signal) => {
      const q = new URLSearchParams({ first: String(first) })
      const cursor = after === null ? null : (lastShownId.current ?? after)
      if (cursor) q.set('after', cursor)
      if (status.length > 0) q.set('status', status.join(','))
      if (kind.length > 0) q.set('kind', kind.join(','))
      if (source.length > 0) q.set('source', source.join(','))
      if (worker.length > 0) q.set('worker', worker.join(','))
      if (user.length > 0) q.set('user', user.join(','))
      return fetchListJson(`${BASE_PATH}/admin/api/tasks?${q}`, signal)
    },
  })
  const rows = list.nodes
  lastShownId.current = rows.at(-1)?.id ?? null
  // The summary and vocabulary ride beside the rows; null until a
  // response has answered.
  const data = list.page
  // The capability echoes stay once seen.
  useEffect(() => {
    if (!data) return
    if (data.filters !== undefined) setListFilters(true)
    if (Array.isArray(data.filterable)) setFilterable(data.filterable)
  }, [data])
  const setUrlSets = useCallback(
    (values: Record<string, string[]>) => {
      const p = new URLSearchParams(searchParams.toString())
      setLists(p, values)
      router.replace(`${pathname}${p.size ? `?${p}` : ''}`, {
        scroll: false,
      })
    },
    [searchParams, pathname, router],
  )
  const setStatus = useCallback(
    (v: string[]) => setUrlSets({ status: v.length ? v : [ALL_STATUSES] }),
    [setUrlSets],
  )
  const setKind = useCallback(
    (v: string[]) => setUrlSets({ kind: v }),
    [setUrlSets],
  )
  const setSource = useCallback(
    (v: string[]) => setUrlSets({ source: v }),
    [setUrlSets],
  )
  const setWorker = useCallback(
    (v: string[]) => setUrlSets({ worker: v }),
    [setUrlSets],
  )
  const setUser = useCallback(
    (v: string[]) => setUrlSets({ user: v }),
    [setUrlSets],
  )
  // The tab lives in the URL, like the sibling pages: local-only state
  // meant a shared or refreshed link lost the tab and Back did nothing.
  const urlTab = searchParams.get('tab')
  const tab: Tab = TABS.find((t) => t === urlTab) ?? 'tasks'
  // Takes the filters to land with: a handler that called setKind and then
  // setTab built both URLs from the same searchParams, so the last call
  // dropped the filter the first one set.
  const setTab = useCallback(
    (next: Tab, filters: Record<string, string[]> = {}) => {
      const p = new URLSearchParams(searchParams.toString())
      setLists(p, filters)
      if (next === 'tasks') p.delete('tab')
      else p.set('tab', next)
      router.push(`${pathname}${p.size ? `?${p}` : ''}`, { scroll: false })
    },
    [searchParams, pathname, router],
  )
  // Bumped (debounced) on live task events and manual refresh so the
  // workers strip and batches tab refetch without polling.
  const [liveTick, setLiveTick] = useState(0)
  const tickTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const bumpTick = useCallback(() => {
    if (tickTimerRef.current) return
    tickTimerRef.current = setTimeout(() => {
      tickTimerRef.current = null
      setLiveTick((t) => t + 1)
    }, 3000)
  }, [])
  useEffect(() => {
    return () => {
      if (tickTimerRef.current) clearTimeout(tickTimerRef.current)
    }
  }, [])
  const [openId, setOpenId] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [cancelling, setCancelling] = useState(false)
  // A selection belongs to the rows it was made on: a new filter or a
  // reload clears it.
  const listRefresh = list.refresh
  const refresh = useCallback(() => {
    setSelected(new Set())
    listRefresh()
  }, [listRefresh])
  useEffect(() => setSelected(new Set()), [listQuery])

  // Resolve payload.user_id to a human in the expanded detail. Degrades to
  // the raw id if the users endpoint is not deployed.
  const [userNames, setUserNames] = useState<Map<string, string>>(new Map())
  // The ids the loaded rows carry, looked up in one request (ids= on the
  // users endpoint, built for this). Walking every page of users to name
  // a handful of ids was the shape that gets slow with more users.
  const wantedIds = useMemo(() => {
    const ids = new Set<string>()
    for (const t of rows) {
      const v = t.payload?.user_id
      if (typeof v === 'number' || typeof v === 'string') ids.add(String(v))
    }
    return [...ids].sort().join(',')
  }, [rows])
  useEffect(() => {
    if (!wantedIds) return
    let cancelled = false
    fetch(`${BASE_PATH}/admin/api/users?ids=${encodeURIComponent(wantedIds)}`, {
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(
        (d: {
          nodes?: Array<{
            id: number
            email: string | null
            name: string | null
          }>
        }) => {
          if (cancelled) return
          setUserNames((prev) => {
            const m = new Map(prev)
            for (const u of d.nodes ?? []) {
              m.set(String(u.id), u.name || u.email || `#${u.id}`)
            }
            return m
          })
        },
      )
      // Degrades to the raw id in the detail, as before.
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [wantedIds])

  // Live task events upsert rows in place; no polling anywhere. Each one
  // is taken as it arrives: the feed's `data` is only the latest, so of
  // several events landing before a render all but the last were lost.
  const applyTaskEvent = ({ task: t }: TaskEvent) => {
    bumpTick()
    if (list.status !== 'ready') return
    list.update((prev) => {
      const existing = prev.find((r) => r.id === t.id)
      // The event names no worker (api.events.TASK_EVENT_COLUMNS), so a
      // loaded row keeps the one the server gave it. Reading the absence
      // as "no worker" blanked the column on every tick and, under a
      // worker filter, dropped the row.
      const taskWorker = t.worker ?? existing?.worker ?? null
      const matchesFilter =
        (status.length === 0 || status.includes(t.status)) &&
        (kind.length === 0 || kind.includes(t.kind)) &&
        // Every filter the request sends, or with one board or one person
        // selected the rest of the fleet's events would prepend as though
        // the server sent them.
        (source.length === 0 || source.includes(t.source ?? '')) &&
        (worker.length === 0 || worker.includes(taskWorker ?? '')) &&
        (user.length === 0 || user.includes(String(t.user_id ?? '')))
      const row: QueueTask = {
        id: t.id,
        kind: t.kind,
        worker: taskWorker,
        payload: t.source ? { source: t.source } : null,
        status: t.status,
        attempts: t.attempts,
        progress: t.progress,
        error: t.error,
        created_at: t.created_at,
        started_at: t.started_at,
        finished_at: t.finished_at,
      }
      // Merge, never replace: the event carries at most a source, while
      // the loaded payload holds fields like parent_id that the chunk
      // grouping is built from. Overwriting it made a chunk row jump out
      // of its parent's grouping the moment the worker ticked it.
      if (existing?.payload) {
        row.payload = { ...existing.payload, ...(row.payload ?? {}) }
      }
      const without = prev.filter((r) => r.id !== t.id)
      // Evict past 400 rows: at hundreds of hourly ingests, a tab left
      // open otherwise accumulates thousands of rows in a table that is
      // not virtualised. Loading more still walks history on demand,
      // from the last row shown.
      return matchesFilter ? [row, ...without].slice(0, 400) : without
    })
  }
  const feed = useLiveFeed<TaskEvent>('admin', { onEvent: applyTaskEvent })
  const live = feed.state === 'live'
  const liveGaps = feed.gaps
  // The feed came back without the gap replayed: rows upserted from
  // events are behind by whatever happened meanwhile, so reload the list
  // (through a ref: refresh's identity may change, and this must fire on
  // a gap only).
  const gapReloadRef = useRef(refresh)
  gapReloadRef.current = refresh
  useEffect(() => {
    if (liveGaps === 0) return
    bumpTick()
    gapReloadRef.current()
  }, [liveGaps, bumpTick])

  // A task below a loaded parent is read in that parent's detail, from the
  // server (TaskTree), so it is not listed twice; one whose parent is not
  // loaded stays at the top level. Compared as text: the API serves ids as
  // numbers, whatever QueueTask says.
  const loadedIds = new Set(rows.map((t) => String(t.id)))
  const parents = rows.filter((t) => {
    const parent = t.payload?.parent_id
    return !(
      (typeof parent === 'string' || typeof parent === 'number') &&
      loadedIds.has(String(parent))
    )
  })

  const cancellableIds = useMemo(
    () => rows.filter(canCancel).map((t) => t.id),
    [rows],
  )
  const allSelected =
    cancellableIds.length > 0 && cancellableIds.every((id) => selected.has(id))

  const toggleId = useCallback((id: string) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  const toggleAll = useCallback(() => {
    setSelected((prev) => {
      const next = new Set(prev)
      const every = cancellableIds.every((id) => next.has(id))
      if (every) cancellableIds.forEach((id) => next.delete(id))
      else cancellableIds.forEach((id) => next.add(id))
      return next
    })
  }, [cancellableIds])

  const cancelSelected = useCallback(async () => {
    const ids = [...selected].map(Number).filter(Number.isInteger)
    if (ids.length === 0 || cancelling) return
    setCancelling(true)
    try {
      const res = await fetch(`${BASE_PATH}/admin/api/tasks`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ ids }),
      })
      if (!res.ok) throw new Error(String(res.status))
      const d = (await res.json()) as {
        cancelled?: number[]
        capped_from?: number
      }
      const done = new Set((d.cancelled ?? []).map(String))
      // The route takes up to 500 ids per request (f73e465); a larger
      // selection is chunked, and capped_from reports any truncation.
      // A destructive write reports its outcome, capped or not: silence
      // reads as a button that does nothing when the optimistic rewrite is
      // subtle.
      if (typeof d.capped_from === 'number') {
        toast(
          `Cancelled ${fmtInt(done.size)} of ${fmtInt(d.capped_from)} selected; run it again for the rest.`,
        )
      } else {
        toast.success(
          `Cancelled ${fmtInt(done.size)} task${done.size === 1 ? '' : 's'}.`,
        )
      }
      // Events will confirm; update optimistically so the table reacts now.
      list.update((prev) =>
        prev.map((t) =>
          done.has(t.id)
            ? {
                ...t,
                status: 'cancelled',
                error: 'cancelled by admin',
                finished_at: new Date().toISOString(),
              }
            : t,
        ),
      )
      setSelected(new Set())
    } catch {
      // The rows sat unchanged with zero feedback, reading as a button
      // that does nothing; a failed destructive write says so.
      toast.error('Could not cancel those tasks; nothing changed.')
    } finally {
      setCancelling(false)
    }
  }, [selected, cancelling, list])

  const cancelByFilter = useCallback(async () => {
    if (cancelling || (!kind && !source)) return
    setCancelling(true)
    try {
      const res = await fetch(`${BASE_PATH}/admin/api/tasks`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        // The cancel selector takes one value per field; the footer only
        // offers this while each filter holds at most one.
        body: JSON.stringify({
          ...(kind.length === 1 ? { kind: kind[0] } : {}),
          ...(source.length === 1 ? { source: source[0] } : {}),
          // A concrete status travels; none (all statuses) is omitted and
          // the server sweeps its whole cancellable set.
          ...(status.length === 1 ? { status: status[0] } : {}),
        }),
      })
      const d = (await res.json().catch(() => null)) as {
        cancelled?: number[]
        error?: unknown
      } | null
      if (!res.ok) {
        throw new Error(errorMessage(d) ?? 'could not cancel by filter')
      }
      toast.success(
        `Cancelled ${fmtInt((d?.cancelled ?? []).length)} matching task${(d?.cancelled ?? []).length === 1 ? '' : 's'}.`,
      )
      refresh()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'could not cancel')
    } finally {
      setCancelling(false)
    }
  }, [cancelling, kind, source, status, refresh])

  const kinds = [...new Set(data?.summary.map((s) => s.kind) ?? [])].sort()
  // Every status the API declares, not only those in the current
  // selection's summary: under the default filter the summary holds no
  // done tasks, and a menu built from it could not offer them.
  const statuses = [
    ...new Set([
      ...(data?.statuses ?? SUMMARY_STATUSES),
      ...(data?.summary.map((s) => s.status) ?? []),
    ]),
  ]

  return (
    <div>
      <PageHeader
        title="Queue"
        description="Worker tasks and where they fail. Opens on what is waiting, running or failed; rows update live from the event stream."
        actions={
          <>
            <LiveBadge live={live} />
            <RefreshButton
              onClick={() => {
                refresh()
                setLiveTick((t) => t + 1)
              }}
              loading={list.refreshing}
            />
          </>
        }
      />

      <Panel flush>
        <div className="px-3 pt-2">
          <TabRow
            tabs={[
              {
                label: 'Overview',
                active: tab === 'overview',
                onClick: () => setTab('overview'),
              },
              {
                // No count chip: rows are an evicted client buffer plus
                // load-more, a number about this tab's memory, not queue
                // depth; the footer already says how many are SHOWN.
                label: 'Tasks',
                active: tab === 'tasks',
                onClick: () => setTab('tasks'),
              },
              {
                label: 'Batches',
                active: tab === 'batches',
                onClick: () => setTab('batches'),
              },
              {
                label: 'Worker failures',
                active: tab === 'failures',
                onClick: () => setTab('failures'),
              },
              {
                label: 'Summary',
                active: tab === 'summary',
                onClick: () => setTab('summary'),
              },
            ]}
          />
        </div>

        {tab === 'overview' ? (
          <OverviewTab tick={liveTick} />
        ) : tab === 'failures' ? (
          <FailuresTab />
        ) : tab === 'batches' ? (
          <BatchesTab
            user={user}
            tick={liveTick}
            onOpenTask={(taskId) => {
              setTab('tasks')
              setOpenId(taskId)
            }}
          />
        ) : tab === 'summary' ? (
          data === null ? (
            list.status === 'loading' ? (
              <TableSkeleton rows={10} cols={6} />
            ) : (
              <div className="p-4">
                <LoadState
                  state={list.status === 'missing' ? 'missing' : 'error'}
                  noun="the queue"
                  detail={list.failure?.message}
                  onRetry={list.status === 'error' ? list.retry : undefined}
                />
              </div>
            )
          ) : (
            <SummaryMatrix
              summary={data.summary}
              statuses={data.statuses ?? SUMMARY_STATUSES}
              onPick={(kind, status) =>
                setTab('tasks', {
                  kind: [kind],
                  status: status ? [status] : [ALL_STATUSES],
                })
              }
            />
          )
        ) : (
          <>
            <WorkersStrip tick={liveTick} />
            {data === null && list.status === 'loading' && (
              <div className="border-b border-[var(--x-hair)] px-4 py-2">
                <Skeleton className="h-5 w-72" />
              </div>
            )}
            {data !== null && (
              <SummaryStrip
                summary={data.summary}
                statuses={data.statuses ?? SUMMARY_STATUSES}
                onPickStatus={(status) =>
                  setUrlSets({ kind: [], status: [status] })
                }
                onBreakdown={() => setTab('summary')}
              />
            )}
            <ViewBar
              surface="admin-queue"
              current={{
                status: status.join(','),
                kind: kind.join(','),
                source: source.join(','),
                worker: worker.join(','),
                user: user.join(','),
              }}
              pristine={!deepLinked}
              onApply={(p) => {
                // A view saved with no status meant every status.
                setUrlSets({
                  status: p.status ? commaList(p.status) : [ALL_STATUSES],
                  kind: commaList(p.kind),
                  source: commaList(p.source),
                  worker: commaList(p.worker),
                  user: commaList(p.user),
                })
              }}
            />
            <ToolbarRow className="gap-1.5">
              <SectionLabel>Tasks</SectionLabel>
              <span className="ml-auto flex flex-wrap gap-1.5">
                {/* The worker filter arrives by link (a health alert about
                    a worker); there is no picker for it, so it shows as
                    the chip that clears it. */}
                {worker.length > 0 && (
                  <Tag tone="neutral" onClick={() => setWorker([])}>
                    worker {worker.join(', ')} ×
                  </Tag>
                )}
                <UserFilter
                  filterable={filterable}
                  values={user}
                  onChange={setUser}
                />
                <SetFilter
                  multi={listFilters}
                  values={status}
                  onChange={setStatus}
                  placeholder="All statuses"
                  label="Status"
                  options={statuses.map((s) => ({
                    value: s,
                    label: humanize(s),
                  }))}
                />
                <SetFilter
                  multi={listFilters}
                  values={kind}
                  onChange={setKind}
                  placeholder="All kinds"
                  label="Task kind"
                  options={kinds.map((k) => ({
                    value: k,
                    label: humanize(k),
                  }))}
                />
                {sourceNames.length > 0 && (
                  <SetFilter
                    multi={listFilters}
                    values={source}
                    onChange={setSource}
                    placeholder="All sources"
                    label="Source"
                    options={sourceNames.map((s) => ({ value: s, label: s }))}
                  />
                )}
                {sourceNamesFailed && sourceNames.length === 0 && (
                  <span className="text-xs text-[var(--x-danger)]">
                    source filter unavailable (catalog read failed)
                  </span>
                )}
              </span>
            </ToolbarRow>

            <Ledger minW={860} busy={list.switching}>
              <LedgerHead>
                <th className="w-10 px-3">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onChange={toggleAll}
                    disabled={cancellableIds.length === 0}
                    aria-label="Select all cancellable tasks"
                  />
                </th>
                <td className="w-8" />
                <Th>Id</Th>
                <Th>Kind</Th>
                <Th>Worker</Th>
                <Th>Status</Th>
                <Th>Progress</Th>
                <Th right>Att.</Th>
                <Th right>Queued</Th>
                <Th right>Duration</Th>
              </LedgerHead>
              <tbody>
                {parents.map((t) => (
                  <TaskRow
                    key={t.id}
                    t={t}
                    open={openId === t.id}
                    onToggleOpen={() =>
                      setOpenId(openId === t.id ? null : t.id)
                    }
                    selected={selected.has(t.id)}
                    onToggleSelect={() => toggleId(t.id)}
                    userNames={userNames}
                  />
                ))}
                <ConnectionRows
                  list={list}
                  cells={[
                    'short',
                    'chevron',
                    'short',
                    'text',
                    'short',
                    'tag',
                    'text',
                    'num',
                    'num',
                    'num',
                  ]}
                />
              </tbody>
            </Ledger>
            <ConnectionFooter
              list={list}
              noun="tasks"
              empty={`Queue is empty${
                status.length + kind.length + source.length + worker.length > 0
                  ? ' for this filter'
                  : ''
              }. Workers are all caught up.`}
            />
            <FooterBar
              left={
                selected.size > 0 ? (
                  <span className="flex items-center gap-2">
                    {fmtInt(selected.size)} selected
                    <ConfirmBtn
                      variant="outline"
                      className="text-[var(--x-danger)]"
                      disabled={cancelling}
                      confirm={`Really cancel ${fmtInt(selected.size)}?`}
                      onConfirm={() => void cancelSelected()}
                    >
                      {cancelling ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Ban className="h-3.5 w-3.5" strokeWidth={1.5} />
                      )}
                      {`Cancel ${fmtInt(selected.size)}`}
                    </ConfirmBtn>
                  </span>
                ) : kind.length + source.length > 0 &&
                  kind.length <= 1 &&
                  source.length <= 1 &&
                  status.length <= 1 ? (
                  <span className="flex flex-wrap items-center gap-2">
                    <span>
                      Select pending or running tasks to cancel them, or
                    </span>
                    {/* Selector cancel: ONE call sweeps everything the
                        filter matches, loaded pages or not, which is what
                        select-all actually means under a filter. The
                        confirm says so; the server enumerates what it
                        cancelled. */}
                    <ConfirmBtn
                      variant="outline"
                      className="text-[var(--x-danger)]"
                      disabled={cancelling}
                      confirm="Everything matching, loaded or not?"
                      onConfirm={() => void cancelByFilter()}
                    >
                      <Ban className="h-3.5 w-3.5" strokeWidth={1.5} />
                      cancel everything matching this filter
                    </ConfirmBtn>
                  </span>
                ) : kind.length + source.length > 0 ? (
                  // The selector cancel takes one value per field; a
                  // multi-select filter has no honest selector to send.
                  'Select pending or running tasks to cancel them (cancel-by-filter needs one kind and one source)'
                ) : (
                  'Select pending or running tasks to cancel them'
                )
              }
            />
          </>
        )}
      </Panel>
    </div>
  )
}
