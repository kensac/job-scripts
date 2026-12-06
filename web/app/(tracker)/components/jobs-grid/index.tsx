'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { AgGridReact } from 'ag-grid-react'
import {
  AllCommunityModule,
  ModuleRegistry,
  type CellValueChangedEvent,
  type ColumnState,
  type GridApi,
  type GridReadyEvent,
  type IDatasource,
  type IGetRowsParams,
} from 'ag-grid-community'
import { FilterX, Plus } from 'lucide-react'
import { useBoardSync } from '@/lib/jobs/tracker/use-board-sync'
import { useTracker } from '../shell'
import { ViewBar } from '@/app/admin/ui/views'
import { trackerViewStore } from '@/lib/jobs/tracker/views'
import { oneHeaderSort } from '@/lib/jobs/tracker/column-layout'
import { isTerminalStatus } from '../status-select'
import { toast } from 'sonner'
import {
  Btn,
  FooterBar,
  LiveBadge,
  Notice,
  RefreshButton,
  SortStack,
  TableSkeleton,
  TabRow,
  Toolbar,
} from '@/app/admin/ui/kit'
import { createWindowRequests } from '@/lib/jobs/tracker/window-requests'
import {
  getStats,
  getJobOptions,
  getSettings,
  listJobsWindow,
  listSources,
  patchJob,
  putSettings,
} from '@/lib/jobs/tracker/client'
import {
  JOB_STATUSES,
  TrackerApiError,
  type JobPatch,
  type JobRow,
  type TrackerSettings,
} from '@/lib/jobs/tracker/types'
import { fmtInt } from '@/app/admin/lib/format'
import { JobDetailDrawer } from '../job-detail-drawer'
import {
  boardColumns,
  catalogOf,
  DEFAULT_COL_DEF,
  LEDGER_THEME,
  sortKeyLabel,
} from './columns'
import { BoardHelp, ColumnsMenu } from './popovers'
import { SelectionBar } from './selection-bar'
import { FilterChips, FilterControls, type Picks } from './filter-controls'
import {
  NO_FILTERS,
  windowErrorDetail,
  windowRequest,
  type BoardFilters,
  type SortKey,
} from './datasource'
import { AddLinksPanel, ReportJobPanel } from '../board-panels'
import {
  readColumnFilters,
  type ColumnFilter,
  type FilterField,
} from '@/lib/jobs/tracker/column-filters'

ModuleRegistry.registerModules([AllCommunityModule])

/**
 * Lens sets derived from a status list: everything non-terminal with a
 * status is in play. Derived from the LIVE options list (canon plus
 * whatever is already in use), never from the canon constant alone: sets
 * built from a hardcoded list excluded every row wearing a status the
 * list had not heard of, so the In-play tab said 40 and showed 31.
 */
function lensSetsFrom(statuses: string[]) {
  return {
    to_apply: [''],
    in_play: statuses.filter((st) => !isTerminalStatus(st)),
    closed: statuses.filter(isTerminalStatus),
  }
}
type LensId = keyof ReturnType<typeof lensSetsFrom>

/** A wall-clock time for a freshness stamp; the date only when it is
 *  not today. */
function fmtClock(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const sameDay = d.toDateString() === new Date().toDateString()
  return d.toLocaleTimeString(undefined, {
    hour: 'numeric',
    minute: '2-digit',
    ...(sameDay ? {} : { month: 'short', day: 'numeric' }),
  })
}

/** The header sort as the grid holds it, in sortIndex order. */
function readHeaderSort(api: GridApi<JobRow> | null | undefined): SortKey[] {
  if (!api) return []
  return api
    .getColumnState()
    .filter((c) => c.sort === 'asc' || c.sort === 'desc')
    .sort((a, b) => (a.sortIndex ?? 0) - (b.sortIndex ?? 0))
    .map((c) => ({ key: c.colId, dir: c.sort as 'asc' | 'desc' }))
}

function sameSet(a: string[], b: readonly string[]): boolean {
  if (a.length !== b.length) return false
  const bs = new Set(b)
  return a.every((x) => bs.has(x))
}

/**
 * The tracker itself: an editable AG Grid over the user's applications.
 * Column layout (order, width, visibility, pinning, sort) persists per user
 * through the API. Rows arriving from link uploads render as pending until
 * the scraper fills them in. Fills the viewport; the toolbar is one row.
 */
export function JobsGrid() {
  const { userId } = useTracker()
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const gridApiRef = useRef<GridApi<JobRow> | null>(null)
  const layoutTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const layoutReadyRef = useRef(false)
  // The last column state this board loaded or wrote, serialised: a
  // persist that would write it again is skipped. AG Grid delivers the
  // column events of a programmatic applyColumnState asynchronously, so
  // without this the boot's own restore would arrive after the gate opened
  // and write the layout it had just read, once per visit.
  const lastLayoutRef = useRef<string | null>(null)

  const [total, setTotal] = useState<number | null>(null)
  // The board as a computed membership: when the API says how fresh the
  // rows are, the count says so too ("as of 12:40"). Absent on an API
  // that filters per request.
  const [computedAt, setComputedAt] = useState<string | null>(null)
  // The memoized datasource needs the current total to tell a first load
  // (no data yet) from a refresh of a populated board; state alone would
  // be stale inside it.
  const totalRef = useRef<number | null>(null)
  totalRef.current = total
  // Set when the board's membership may have changed under a known total
  // (a terminal task event): the next first window asks for the count
  // again without blanking the one on screen meanwhile.
  const wantTotalRef = useRef(false)
  // Whether any window has EVER loaded for the current filters. total is
  // nulled by every refresh, so it cannot discriminate a first load from
  // a failed refresh of a populated board; this ref can, because only a
  // filter change (a new dataset) clears it.
  const hadRowsRef = useRef(false)
  // A failed window fetch must surface, not shimmer: failCallback alone
  // leaves the infinite model's placeholder rows loading forever.
  const [loadError, setLoadError] = useState(false)
  const [loadErrorDetail, setLoadErrorDetail] = useState<string | null>(null)
  // A failed settings read, with the reason: the board still works, but
  // layout and filter writes stay locked (see bootSettings) and this says
  // so with a retry.
  const [prefsFailed, setPrefsFailed] = useState<string | null>(null)
  // The settings restore has landed (either way): only then may a default
  // view apply, or it would race the saved filters and lose half the time.
  const [booted, setBooted] = useState(false)
  // ?statuses= is a deep link (Stats, the admin): a default view must not
  // override what the link asked for.
  const [deepLinked] = useState(
    () =>
      typeof window !== 'undefined' &&
      new URLSearchParams(window.location.search).has('statuses'),
  )
  // The header sort as the grid holds it, for the view bar's identity
  // (a view is its filters AND its order); refreshed on every sort event.
  const [headerSort, setHeaderSort] = useState<SortKey[]>([])
  const [sourceNames, setSourceNames] = useState<string[]>([])
  // Server-generated status list (canon plus in-use); constant fallback.
  const [statusOptions, setStatusOptions] = useState<string[]>([
    ...JOB_STATUSES,
  ])
  const lenses = useMemo(() => lensSetsFrom(statusOptions), [statusOptions])
  // The grid-ready and applyLens closures need the freshest sets without
  // re-running on every options refresh.
  const lensesRef = useRef(lenses)
  const [search, setSearch] = useState('')
  const [statusFilters, setStatusFilters] = useState<string[]>([])
  // The three lenses over one board: intake, the follow-up half of the
  // search, and what is finished. Counts come from stats so the closed and
  // in-play work is visible even when the current lens hides it.
  // null while the counts load (the tab chips hold their place), undefined
  // when the read failed (no chips).
  const [lensCounts, setLensCounts] = useState<
    | {
        toApply: number
        inPlay: number
        closed: number
      }
    | null
    | undefined
  >(null)
  // Bumped by every data re-pull and status change; keys the lens-count
  // read so the counts track the board instead of its first paint.
  const [statsKey, setStatsKey] = useState(0)
  const [sourceFilter, setSourceFilter] = useState('')
  const [columnFilters, setColumnFilters] = useState<ColumnFilter[]>([])
  const [filterFields, setFilterFields] = useState<FilterField[]>([])
  // The ATS filter, by presence: null until the API counts the ATS, and
  // the control renders only then. The counts come from the list
  // response's facets when it carries them (counted under the page's
  // other filters, so "rippling (4)" under the to-apply lens is four
  // rows to apply to), and from the board-wide options otherwise.
  const [atsFilter, setAtsFilter] = useState('')
  const [atsOptions, setAtsOptions] = useState<Array<{
    ats: string
    count: number
  }> | null>(null)
  const atsFromFacetsRef = useRef(false)
  // Place and company picks with their counts, from the first window of
  // every dataset (facets), so a control offers what is on the board.
  const [picks, setPicks] = useState<Picks>({})
  const [showHidden, setShowHidden] = useState(false)
  // Latest server-side prefs blob, so saving our namespace never clobbers
  // someone else's keys in the shared jsonb.
  const prefsRef = useRef<Record<string, unknown>>({})
  const filtersTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  // The datasource closure reads this ref, so filter changes only need a
  // cache purge instead of a new datasource.
  const filtersRef = useRef<BoardFilters>(NO_FILTERS)
  const searchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [windowRequests] = useState(createWindowRequests)
  const [selectedCount, setSelectedCount] = useState(0)
  // Job detail drawer, opened from the company cell. Lives in the URL
  // (?id=) like the sibling drawers (job-scripts/jobs, companies,
  // pipeline), so a refresh keeps it open and it is linkable; a push (not
  // a replace) means browser Back closes the drawer instead of leaving
  // the page.
  const detailJobId = searchParams.get('id')
  const setDetailJobId = useCallback(
    (id: string | null) => {
      const next = new URLSearchParams(searchParams.toString())
      if (id === null) next.delete('id')
      else next.set('id', id)
      const qs = next.toString()
      router.push(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [searchParams, pathname, router],
  )
  const [uploadOpen, setUploadOpen] = useState(false)
  const [reporting, setReporting] = useState<JobRow | null>(null)
  // The served vocabulary (job-scripts #360) by presence; this list is
  // only what the modal offers before the options have answered.
  const [reportKinds, setReportKinds] = useState<
    Array<{ kind: string; label: string }>
  >([
    { kind: 'wrong_data', label: 'Details are wrong' },
    { kind: 'stale', label: 'Posting is old or stale' },
    { kind: 'closed', label: 'Posting is closed' },
    { kind: 'other', label: 'Something else' },
  ])
  // AG Grid renders client-side only; mount-gate to avoid SSR mismatch.
  const [mounted, setMounted] = useState(false)
  useEffect(() => setMounted(true), [])

  const subState = useBoardSync(userId, {
    invalidate: () => windowRequests.invalidate(),
    afterReads: (fn) => windowRequests.afterReads(fn),
    patch: (patch) => {
      for (const id of patch.ids) {
        for (const field of ['status', 'date_applied', 'hidden']) {
          if (!(field in patch)) continue
          const key = `${id}:${field}`
          patchTokenRef.current.set(
            key,
            (patchTokenRef.current.get(key) ?? 0) + 1,
          )
        }
      }
      const api = gridApiRef.current
      if (api) {
        api.forEachNode((node) => {
          const d = node.data as JobRow | undefined
          if (!d || !patch.ids.has(String(d.job_id))) return
          node.setData({
            ...d,
            ...('status' in patch
              ? { status: patch.status as JobRow['status'] }
              : {}),
            ...('date_applied' in patch
              ? { date_applied: patch.date_applied ?? null }
              : {}),
            ...('hidden' in patch ? { hidden: patch.hidden ?? d.hidden } : {}),
          })
        })
      }
    },
    refresh: () => {
      wantTotalRef.current = true
      setStatsKey((k) => k + 1)
      gridApiRef.current?.refreshInfiniteCache()
    },
  })

  // Re-pull every loaded block (drops the cache, keeps scroll position).
  const refreshData = useCallback(() => {
    windowRequests.invalidate()
    setTotal(null)
    // The datasource reads the ref, and purge fires getRows before the
    // state above renders: null it here too or the window after a filter
    // change goes out without a count.
    totalRef.current = null
    setStatsKey((k) => k + 1)
    gridApiRef.current?.purgeInfiniteCache()
  }, [windowRequests])

  // Pending extraction rows resolve via the task event above (the
  // extraction IS a task, and its terminal event refreshes the cache).
  // No re-arm timer: that is polling, and it refetches forever on a stuck
  // extraction.

  useEffect(() => {
    // One options call feeds the pill menu, the status filter, the bulk
    // set-status menu, and the sources dropdown; the old sources list is
    // the fallback for a pre-options API.
    getJobOptions()
      .then((o) => {
        if (o.statuses.length > 0) setStatusOptions(o.statuses)
        setSourceNames(o.sources)
        // The board-wide counts stand in until a list response brings
        // the lens counts; never over them.
        if (!atsFromFacetsRef.current) setAtsOptions(o.ats ?? null)
        if (o.report_kinds && o.report_kinds.length > 0)
          setReportKinds(o.report_kinds)
      })
      .catch(() => {
        // Subscribed only, like the primary path: the board can only show
        // postings from enabled sources, and a whole-catalog dropdown (~751 rows) of the
        // whole catalog offers filters that can never match a row.
        listSources()
          .then((all) =>
            setSourceNames(all.filter((x) => x.enabled).map((x) => x.name)),
          )
          .catch(() => {})
      })
    return () => {
      if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
      if (filterDropTimerRef.current) clearTimeout(filterDropTimerRef.current)
      // The debounced persist timers too: a putSettings firing after the
      // board unmounts writes against whatever page came next.
      if (layoutTimerRef.current) clearTimeout(layoutTimerRef.current)
      if (filtersTimerRef.current) clearTimeout(filtersTimerRef.current)
    }
  }, [])

  /**
   * Infinite Row Model datasource: the API sorts and filters server-side
   * (no client-side sort, no layout shift) and hands back offset windows.
   */
  const buildDatasource = useCallback(
    (): IDatasource => ({
      destroy: () => windowRequests.invalidate(),
      getRows: (p: IGetRowsParams) => {
        const { key, query } = windowRequest(
          p,
          filtersRef.current,
          sortStackRef.current,
          // The count is a second query server-side and it does not
          // change on a sort or a scroll: ask once per dataset (a filter
          // change or a refresh nulls the total), not once per window.
          p.startRow === 0 &&
            (totalRef.current === null || wantTotalRef.current),
        )
        const isCurrent = windowRequests.begin(key, p.startRow)
        listJobsWindow(query)
          .then((w) => {
            if (!isCurrent()) {
              // Release AG Grid's in-flight slot even for a retired read.
              p.failCallback()
              return
            }
            if (w.filter_fields) setFilterFields(w.filter_fields)
            if (w.total !== undefined) {
              setTotal(w.total)
              wantTotalRef.current = false
            }
            if (w.facets?.ats) {
              atsFromFacetsRef.current = true
              setAtsOptions(w.facets.ats)
            }
            if (w.facets)
              setPicks({ place: w.facets.place, company: w.facets.company })
            setComputedAt(w.board_computed_at ?? null)
            // The server's canonical filters, when echoed: the lens tabs
            // and the chips show what was applied, not what was asked
            // (a status the server normalised, a source it did not
            // know). State and the ref move together and nothing is
            // re-fetched: the rows on screen ARE the echoed filters.
            if (p.startRow === 0 && w.filters) {
              const f = filtersRef.current
              const echoedStatuses = w.filters.status?.map((s) =>
                s === 'not_applied' ? '' : s,
              )
              if (echoedStatuses && !sameSet(echoedStatuses, f.statuses)) {
                filtersRef.current = { ...f, statuses: echoedStatuses }
                setStatusFilters(echoedStatuses)
              }
              if (w.filters.source) {
                const src = w.filters.source[0] ?? ''
                if (src !== f.source) {
                  filtersRef.current = { ...filtersRef.current, source: src }
                  setSourceFilter(src)
                }
              }
              if (w.filters.ats) {
                const a = w.filters.ats[0] ?? ''
                if (a !== f.ats) {
                  filtersRef.current = { ...filtersRef.current, ats: a }
                  setAtsFilter(a)
                }
              }
            }
            if (w.sorts !== undefined) {
              setMultiSortKeys((prev) => {
                const next = w.sortable ?? []
                return prev !== null &&
                  prev.length === next.length &&
                  prev.every((k, i) => k === next[i])
                  ? prev
                  : next
              })
            }
            setLoadError(false)
            setLoadErrorDetail(null)
            hadRowsRef.current = true
            p.successCallback(
              w.rows,
              w.has_more ? undefined : w.offset + w.rows.length,
            )
          })
          .catch((error: unknown) => {
            if (!isCurrent()) {
              p.failCallback()
              return
            }
            setLoadError(true)
            setLoadErrorDetail(windowErrorDetail(error))
            // On a first-load failure the grid is replaced by the error
            // surface, so close the window as empty rather than leaving
            // placeholder rows loading forever behind it. When the board
            // already has data (a failed refresh), closing as empty would
            // wipe it behind the banner; fail the window instead so the
            // loaded rows stay.
            if (p.startRow === 0 && !hadRowsRef.current)
              p.successCallback([], 0)
            else p.failCallback()
          })
          .finally(() => windowRequests.end())
      },
    }),
    [windowRequests],
  )

  // After a status change under an active status filter, the row may no
  // longer belong in the view; re-pull the loaded blocks (scroll position
  // kept), debounced so bulk updates cause one refetch.
  const filterDropTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const scheduleFilterDrop = useCallback(() => {
    if (filtersRef.current.statuses.length === 0) return
    if (filterDropTimerRef.current) clearTimeout(filterDropTimerRef.current)
    filterDropTimerRef.current = setTimeout(() => {
      filterDropTimerRef.current = null
      setTotal(null)
      gridApiRef.current?.refreshInfiniteCache()
    }, 600)
  }, [])

  // Per-field request token: keyed by `${jobId}:${field}`, bumped on every
  // applyPatch touching that field. A response only acts on the row if its
  // fields are all still current, so a request that resolves after a newer
  // edit to the same field (whichever order they land) cannot reapply a
  // stale value over it.
  const patchTokenRef = useRef<Map<string, number>>(new Map())

  const applyPatch = useCallback(
    (jobId: string, patch: JobPatch) => {
      const id = String(jobId)
      const node = gridApiRef.current?.getRowNode(id)
      // The pre-patch values for just the touched fields, so a failure can
      // revert this row's edit alone rather than the whole cache.
      const previous = node?.data
        ? (Object.fromEntries(
            (Object.keys(patch) as Array<keyof JobRow>).map((k) => [
              k,
              node.data![k],
            ]),
          ) as JobPatch)
        : null
      if (node?.data) node.setData({ ...node.data, ...patch })
      const tokens = Object.keys(patch).map((field) => {
        const key = `${id}:${field}`
        const mine = (patchTokenRef.current.get(key) ?? 0) + 1
        patchTokenRef.current.set(key, mine)
        return { key, mine }
      })
      const isCurrent = () =>
        tokens.every(({ key, mine }) => patchTokenRef.current.get(key) === mine)
      patchJob(id, patch)
        .then((res) => {
          if (!isCurrent()) return
          // The server can fill fields on its own (setting a real status on
          // an undated row stamps today's date); reflect that instantly.
          const autofilled = res?.autofilled
          if (autofilled && Object.keys(autofilled).length > 0) {
            const fresh = gridApiRef.current?.getRowNode(id)
            if (fresh?.data) fresh.setData({ ...fresh.data, ...autofilled })
          }
          if (patch.status !== undefined) {
            scheduleFilterDrop()
            // A status change moves a row between lenses; the toolbar
            // counts must move with it.
            setStatsKey((k) => k + 1)
          }
        })
        .catch(() => {
          toast.error('that change did not save; reverting this row')
          // Scoped to this row: a global refreshData() would also revert
          // every other row's still-in-flight optimistic edit and never
          // say so. A newer edit to the same field already superseded
          // this one, so leave it alone rather than reverting past it.
          if (!isCurrent()) return
          const fresh = gridApiRef.current?.getRowNode(id)
          if (fresh?.data && previous)
            fresh.setData({ ...fresh.data, ...previous })
        })
    },
    [scheduleFilterDrop],
  )

  const onCellValueChanged = useCallback(
    (e: CellValueChangedEvent<JobRow>) => {
      const field = e.colDef.field as keyof JobPatch | undefined
      if (!field || !e.data) return
      const value = (e.newValue === '' ? null : e.newValue) as never
      applyPatch(e.data.job_id, { [field]: value })
    },
    [applyPatch],
  )

  // Persist the user's column arrangement (order, width, visibility, pinning,
  // sort) server-side, debounced so drags do not spam the API.
  const persistLayout = useCallback(() => {
    if (!layoutReadyRef.current) return
    if (layoutTimerRef.current) clearTimeout(layoutTimerRef.current)
    layoutTimerRef.current = setTimeout(() => {
      const api = gridApiRef.current
      if (!api) return
      const state = api.getColumnState()
      const key = JSON.stringify(state)
      if (key === lastLayoutRef.current) return
      lastLayoutRef.current = key
      putSettings({ column_layout: state }).catch(() => {
        if (lastLayoutRef.current === key) lastLayoutRef.current = ''
        toast.error(
          'Your column layout could not be saved. It still applies in this tab.',
          {
            id: 'board-layout-save',
          },
        )
      })
    }, 800)
  }, [])

  // Persist the toolbar filters under prefs.tracker_filters (namespaced so
  // other prefs keys survive), debounced like the column layout.
  const persistFilters = useCallback(
    (next: {
      statuses: string[]
      source: string
      ats: string
      show_hidden: boolean
      column_filters: ColumnFilter[]
    }) => {
      if (!layoutReadyRef.current) return
      if (filtersTimerRef.current) clearTimeout(filtersTimerRef.current)
      filtersTimerRef.current = setTimeout(() => {
        // Merge over a FRESH read, not the mount-time snapshot: prefs is
        // a full replace on the wire and the jsonb is shared (onboarding
        // writes its keys here too), so a stale base dropped whatever was
        // saved after this board mounted. Same fix onboarding carries.
        getSettings()
          .then((st) => {
            const fresh = (st.prefs ?? {}) as Record<string, unknown>
            const prefs = { ...fresh, tracker_filters: next }
            prefsRef.current = prefs
            return putSettings({ prefs })
          })
          .catch(() => {
            toast.error(
              'Your filters could not be saved. They still apply in this tab.',
              {
                id: 'board-filters-save',
              },
            )
          })
      }, 800)
    },
    [],
  )

  // Single path for toolbar filter changes: sync the ref the datasource
  // reads, persist (unless only the search text changed), and re-pull.
  const applyFilters = useCallback(
    (
      next: Partial<BoardFilters>,
      { persist = true }: { persist?: boolean } = {},
    ) => {
      filtersRef.current = { ...filtersRef.current, ...next }
      // A filter change is a NEW dataset: the had-rows discriminator
      // resets so a failing first window of the new view gets the
      // full-page error, not a silent failCallback.
      hadRowsRef.current = false
      if (persist) {
        const f = filtersRef.current
        persistFilters({
          statuses: f.statuses,
          source: f.source,
          ats: f.ats,
          show_hidden: f.showHidden,
          column_filters: f.columnFilters,
        })
      }
      refreshData()
    },
    [persistFilters, refreshData],
  )

  // A filter control changed: its state and the datasource move together.
  // The debounced search alone calls applyFilters, since the box keeps
  // what was typed while the read uses it trimmed.
  const setFilters = useCallback(
    (next: Partial<BoardFilters>, options?: { persist?: boolean }) => {
      if (next.statuses) setStatusFilters(next.statuses)
      if (next.source !== undefined) setSourceFilter(next.source)
      if (next.ats !== undefined) setAtsFilter(next.ats)
      if (next.showHidden !== undefined) setShowHidden(next.showHidden)
      if (next.search !== undefined) setSearch(next.search)
      if (next.columnFilters) setColumnFilters(next.columnFilters)
      applyFilters(next, options)
    },
    [applyFilters],
  )

  // Lens counts, re-read whenever the board's data is re-pulled or a
  // status change moves a row between lenses (statsKey bumps at both).
  useEffect(() => {
    let current = true
    getStats()
      .then((st) => {
        if (!current) return
        const c = { toApply: 0, inPlay: 0, closed: 0 }
        for (const b of st.by_status) {
          if (!b.status) c.toApply += b.count
          else if (isTerminalStatus(b.status)) c.closed += b.count
          else c.inPlay += b.count
        }
        setLensCounts(c)
      })
      .catch(() => {
        if (current) setLensCounts(undefined)
      })
    return () => {
      current = false
    }
  }, [statsKey])

  const applyLens = useCallback(
    (id: LensId) => {
      setFilters({ statuses: [...lensesRef.current[id]] })
      if (id === 'in_play') {
        // The follow-up view reads oldest-wait-first.
        gridApiRef.current?.applyColumnState({
          state: [{ colId: 'date_applied', sort: 'asc' }],
          defaultState: { sort: null },
        })
      }
    },
    [setFilters],
  )

  // When the live options arrive after a lens was applied from the canon
  // fallback (the default In-play view races the options fetch), re-apply
  // the lens over the true list so in-use statuses are not silently
  // excluded from the view that claims to hold them.
  useEffect(() => {
    const prev = lensesRef.current
    lensesRef.current = lenses
    for (const id of ['in_play', 'closed'] as const) {
      if (
        !sameSet(prev[id], lenses[id]) &&
        sameSet(filtersRef.current.statuses, prev[id])
      ) {
        // Derived, not chosen: the lens moved under the filter, so the
        // filter follows without a write (a write per visit, otherwise).
        setFilters({ statuses: [...lenses[id]] }, { persist: false })
      }
    }
  }, [lenses, setFilters])

  const activeLens: LensId | null = sameSet(statusFilters, lenses.to_apply)
    ? 'to_apply'
    : sameSet(statusFilters, lenses.in_play)
      ? 'in_play'
      : sameSet(statusFilters, lenses.closed)
        ? 'closed'
        : null

  // The saved-state bootstrap, callable again from the banner's Retry: a
  // failed read must not flip the write gate (persisting AG Grid defaults
  // over an unread baseline is how a layout dies), and must not eat the
  // ?statuses= deep link either.
  const bootSettings = useCallback((api: GridApi<JobRow>) => {
    const applyStatusDefaults = () => {
      // Deep links (?statuses=A,B) override the saved filter set: Stats
      // and the admin link here expecting exactly those rows.
      const urlStatuses = new URLSearchParams(window.location.search).get(
        'statuses',
      )
      if (urlStatuses !== null) {
        const statuses = urlStatuses
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean)
          .map((s) => (s === 'not_applied' ? '' : s))
        setStatusFilters(statuses)
        filtersRef.current = { ...filtersRef.current, statuses }
      } else {
        // No deep link: open on the To-apply lens, the intake half of the
        // search (the maintainer, 2026-09-08; it opened on In play before,
        // which they reached less often than the queue of postings to
        // apply to).
        // The saved status filter does not win here, since a saved filter
        // once trapped the board on one lens forever; the dropdown and the
        // lens buttons still handle any combination per session. The
        // In-play lens keeps its oldest-wait-first sort when chosen.
        const statuses = [...lensesRef.current.to_apply]
        setStatusFilters(statuses)
        filtersRef.current = { ...filtersRef.current, statuses }
      }
    }
    const restore = (settings: TrackerSettings) => {
      if (settings.column_layout) {
        api.applyColumnState({
          state: oneHeaderSort(
            settings.column_layout as ColumnState[],
          ) as never,
          applyOrder: true,
        })
        lastLayoutRef.current = JSON.stringify(api.getColumnState())
      }
      prefsRef.current = (settings.prefs ?? {}) as Record<string, unknown>
      const tf = prefsRef.current.tracker_filters as
        | {
            statuses?: unknown
            source?: unknown
            ats?: unknown
            show_hidden?: unknown
            column_filters?: unknown
          }
        | undefined
      if (tf) {
        const statuses = Array.isArray(tf.statuses)
          ? tf.statuses.filter((x): x is string => typeof x === 'string')
          : []
        const source = typeof tf.source === 'string' ? tf.source : ''
        const ats = typeof tf.ats === 'string' ? tf.ats : ''
        const restoredColumns = readColumnFilters(tf.column_filters ?? [])
        setColumnFilters(restoredColumns)
        const showHiddenSaved =
          typeof tf.show_hidden === 'boolean' ? tf.show_hidden : false
        setStatusFilters(statuses)
        setSourceFilter(source)
        setAtsFilter(ats)
        setShowHidden(showHiddenSaved)
        filtersRef.current = {
          ...filtersRef.current,
          statuses,
          source,
          ats,
          showHidden: showHiddenSaved,
          columnFilters: restoredColumns,
        }
      }
      applyStatusDefaults()
      setHeaderSort(readHeaderSort(api))
      // Writes unlock ONLY on a successful read: persisting over a
      // baseline nobody read would silently overwrite the saved layout
      // and the shared prefs jsonb.
      layoutReadyRef.current = true
      setPrefsFailed(null)
      setBooted(true)
    }
    // One quiet retry for a blip (a dropped connection, an edge in front
    // of the API answering for it): the banner is for a read that fails
    // twice. Whatever failed is logged with its reason, because a banner
    // that says only 'could not load' had everyone chasing the API when
    // the API had answered.
    const attempt = (n: number): Promise<void> =>
      getSettings()
        .then(restore)
        .catch((err: unknown) => {
          const e = err as Partial<TrackerApiError> & { message?: string }
          const transient =
            !(err instanceof TrackerApiError) ||
            e.code === 'NETWORK' ||
            (e.status ?? 0) >= 500 ||
            (e.code ?? '').startsWith('BLOCKED_')
          if (n === 0 && transient) {
            return new Promise<void>((r) => setTimeout(r, 1500)).then(() =>
              attempt(1),
            )
          }
          console.error(
            `board: settings restore failed (${e.code ?? (err as Error)?.name ?? 'error'} ${e.status ?? ''})`,
            err,
          )
          applyStatusDefaults()
          setHeaderSort(readHeaderSort(api))
          setPrefsFailed(e.message ?? 'unknown error')
          setBooted(true)
        })
    return attempt(0)
  }, [])

  const onGridReady = useCallback(
    (e: GridReadyEvent<JobRow>) => {
      gridApiRef.current = e.api
      void bootSettings(e.api).finally(() => {
        // Attach the datasource only after prefs restore, so the very
        // first fetch already carries the user's saved filters.
        e.api.setGridOption('datasource', buildDatasource())
      })
    },
    [bootSettings, buildDatasource],
  )

  // Reset means "what the next load would show": clear the saved layout,
  // then apply whatever GET /user/settings serves for an account with
  // none (job-scripts #475 serves the site default there). On an API
  // that serves nothing, AG Grid's own all-columns state stands in, as
  // before. Applying the served state also updates lastLayoutRef, so the
  // column-change handler does not write the default back as a saved
  // layout.
  const resetColumns = useCallback(() => {
    const api = gridApiRef.current
    if (!api) return
    const fallback = () => {
      api.resetColumnState()
      lastLayoutRef.current = null
    }
    putSettings({ column_layout: null })
      .then(() => getSettings())
      .then((st) => {
        if (st.column_layout) {
          api.applyColumnState({
            state: oneHeaderSort(st.column_layout as ColumnState[]) as never,
            applyOrder: true,
          })
          lastLayoutRef.current = JSON.stringify(api.getColumnState())
        } else {
          fallback()
        }
      })
      .catch(fallback)
      .finally(() => {
        setHeaderSort(readHeaderSort(api))
        toast('Columns reset to the default layout.')
      })
  }, [])

  // Multi-column sorting, by presence: a response echoing `sorts` proves
  // the API takes comma-separated sort keys, and `sortable` is the
  // whitelist the stacking control offers (it can include keys that are
  // not rendered columns, like date_posted). The stack, when non-empty,
  // wins over header clicks; a header click clears it back to
  // single-sort so the newest gesture always decides.
  const [multiSortKeys, setMultiSortKeys] = useState<string[] | null>(null)
  const [sortStack, setSortStack] = useState<SortKey[]>([])
  const sortStackRef = useRef(sortStack)
  sortStackRef.current = sortStack
  const applySortStack = useCallback(
    (next: SortKey[]) => {
      setSortStack(next)
      sortStackRef.current = next
      if (next.length > 0) {
        // The stack owns ordering now; clear header chevrons so the grid
        // does not claim a sort it is not driving.
        clearingHeaderSortRef.current = true
        gridApiRef.current?.applyColumnState({ defaultState: { sort: null } })
      }
      refreshData()
    },
    [refreshData],
  )
  // Distinguishes our own chevron-clearing from a user's header click in
  // onSortChanged.
  const clearingHeaderSortRef = useRef(false)

  const columnDefs = useMemo(
    () =>
      boardColumns({ applyPatch, statusOptions, setDetailJobId, setReporting }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [applyPatch, statusOptions],
  )

  const columnCatalog = useMemo(() => catalogOf(columnDefs), [columnDefs])

  const filters: BoardFilters = {
    statuses: statusFilters,
    source: sourceFilter,
    ats: atsFilter,
    showHidden,
    columnFilters,
    search,
  }

  const clearSearch = () => {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
    setFilters({ search: '' }, { persist: false })
  }

  const clearAllFilters = () => {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
    setFilters(NO_FILTERS)
  }

  const anyFilter =
    statusFilters.length > 0 ||
    sourceFilter !== '' ||
    atsFilter !== '' ||
    showHidden ||
    columnFilters.length > 0 ||
    search !== ''
  // Nothing in any lens: the board itself is empty, whatever narrows the
  // view. A new person's board opens on the To apply lens, which is a
  // filter, so without this they were told the board "still has jobs on
  // it" before it had held one.
  const boardEmpty =
    lensCounts != null &&
    lensCounts.toApply + lensCounts.inPlay + lensCounts.closed === 0

  return (
    <div className="flex h-[calc(100dvh-2.5rem)] min-h-[480px] flex-col overflow-hidden rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)]">
      <div className="border-b border-[var(--x-hair)] px-4 pt-2">
        <TabRow
          tabs={[
            {
              label: 'To apply',
              count: lensCounts === null ? null : lensCounts?.toApply,
              active: activeLens === 'to_apply',
              onClick: () => applyLens('to_apply'),
            },
            {
              label: 'In play',
              count: lensCounts === null ? null : lensCounts?.inPlay,
              active: activeLens === 'in_play',
              onClick: () => applyLens('in_play'),
            },
            {
              label: 'Closed out',
              count: lensCounts === null ? null : lensCounts?.closed,
              active: activeLens === 'closed',
              onClick: () => applyLens('closed'),
            },
          ]}
        />
      </div>
      <Toolbar
        search={search}
        onSearch={(text) => {
          setSearch(text)
          // Server-side search; debounce so we query once per pause.
          if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
          searchTimerRef.current = setTimeout(() => {
            applyFilters({ search: text.trim() }, { persist: false })
          }, 300)
        }}
        placeholder="Search company, role or link…"
        filterCount={
          statusFilters.length +
          Number(Boolean(sourceFilter)) +
          Number(Boolean(atsFilter)) +
          Number(showHidden) +
          columnFilters.length
        }
        filters={
          <FilterControls
            picks={picks}
            filters={filters}
            setFilters={setFilters}
            statusOptions={statusOptions}
            sourceNames={sourceNames}
            atsOptions={atsOptions}
            filterFields={filterFields}
          />
        }
      >
        {/* Until the first window says whether multi-sort exists, an
            invisible stack holds its slot so the toolbar does not reflow
            when it lands. */}
        {multiSortKeys === null ? (
          <span className="invisible" aria-hidden>
            <SortStack
              value={[]}
              onChange={() => {}}
              options={[{ value: '', label: '' }]}
            />
          </span>
        ) : (
          multiSortKeys.length > 0 && (
            <SortStack
              value={sortStack}
              onChange={applySortStack}
              options={multiSortKeys.map((k) => ({
                value: k,
                label: sortKeyLabel(columnCatalog, k),
              }))}
            />
          )
        )}
        <LiveBadge live={subState === 'live'} />
        <RefreshButton onClick={refreshData} />
        {/* Held invisible until the saved filters restore: they almost
            always set one, and the button arriving then moved the row. */}
        {(anyFilter || !booted) && (
          <Btn
            variant="ghost"
            className={booted ? undefined : 'invisible'}
            aria-hidden={!booted || undefined}
            aria-label="Clear all board filters"
            title="Clear the search and every filter above"
            onClick={clearAllFilters}
          >
            <FilterX className="h-3.5 w-3.5" strokeWidth={1.5} />
          </Btn>
        )}
        <ColumnsMenu
          gridApiRef={gridApiRef}
          columnCatalog={columnCatalog}
          resetColumns={resetColumns}
        />
        <Btn variant="primary" onClick={() => setUploadOpen((v) => !v)}>
          <Plus className="h-3.5 w-3.5" strokeWidth={1.5} /> Add jobs
        </Btn>
      </Toolbar>
      <FilterChips
        filters={filters}
        setFilters={setFilters}
        clearSearch={clearSearch}
        filterFields={filterFields}
      />
      {/* Saved views: a named set of the toolbar's filters, kept with the
          account. The lens tabs above are the fixed views; this holds the
          ones a person makes ("only Google, not applied"). */}
      <ViewBar
        surface="board"
        store={trackerViewStore}
        pristine={booted && !deepLinked}
        current={{
          statuses: statusFilters.map((st) => st || 'not_applied').join(','),
          source: sourceFilter,
          ats: atsFilter,
          hidden: showHidden ? 'true' : '',
          q: search,
          column_filters: columnFilters.length
            ? JSON.stringify(columnFilters)
            : '',
          sort: (sortStack.length > 0 ? sortStack : headerSort)
            .map((x) => x.key)
            .join(','),
          dir: (sortStack.length > 0 ? sortStack : headerSort)
            .map((x) => x.dir)
            .join(','),
        }}
        // The column layout travels with a view (order, width, visibility,
        // pinning) but is not what makes one active: it is read at save.
        snapshot={() => {
          const api = gridApiRef.current
          return api
            ? { columns: JSON.stringify(api.getColumnState()) }
            : ({} as Record<string, string>)
        }}
        onApply={(p) => {
          let restoredColumns: ColumnFilter[]
          try {
            restoredColumns = readColumnFilters(p.column_filters || [])
          } catch {
            toast.error('This view contains invalid column filters.')
            return
          }
          const api = gridApiRef.current
          const keys = (p.sort ?? '')
            .split(',')
            .map((x) => x.trim())
            .filter(Boolean)
          const dirs = (p.dir ?? '').split(',').map((x) => x.trim())
          const order = keys.map((key, i) => ({
            key,
            dir: dirs[i] === 'asc' ? ('asc' as const) : ('desc' as const),
          }))
          if (api && p.columns) {
            try {
              const state = JSON.parse(p.columns) as unknown
              if (Array.isArray(state)) {
                api.applyColumnState({
                  state: oneHeaderSort(state as ColumnState[]) as never,
                  applyOrder: true,
                })
              }
            } catch {
              // A payload this build cannot read: the filters still apply.
            }
          }
          if (order.length > 1 && multiSortKeys && multiSortKeys.length > 0) {
            applySortStack(order)
          } else if (api) {
            if (sortStackRef.current.length > 0) {
              setSortStack([])
              sortStackRef.current = []
            }
            // A view with no order restores the board's default order.
            api.applyColumnState({
              state:
                order.length > 0
                  ? [{ colId: order[0].key, sort: order[0].dir }]
                  : [],
              defaultState: { sort: null },
            })
          }
          const statuses = (p.statuses ?? '')
            .split(',')
            .map((x) => x.trim())
            .filter(Boolean)
            .map((x) => (x === 'not_applied' ? '' : x))
          setFilters({
            columnFilters: restoredColumns,
            statuses,
            source: p.source ?? '',
            ats: p.ats ?? '',
            showHidden: p.hidden === 'true',
            search: p.q ?? '',
          })
        }}
      />

      {uploadOpen && (
        <AddLinksPanel
          onClose={() => setUploadOpen(false)}
          onQueued={refreshData}
        />
      )}

      {reporting && (
        <ReportJobPanel
          key={reporting.job_id}
          job={reporting}
          kinds={reportKinds}
          onClose={() => setReporting(null)}
        />
      )}

      <SelectionBar
        gridApiRef={gridApiRef}
        selectedCount={selectedCount}
        showHidden={showHidden}
        statusOptions={statusOptions}
        applyPatch={applyPatch}
        refreshData={refreshData}
      />

      {prefsFailed !== null && (
        <Notice
          tone="warn"
          className="rounded-none border-x-0 border-t-0"
          actions={
            <Btn
              variant="outline"
              onClick={() => {
                const api = gridApiRef.current
                if (api) void bootSettings(api).then(() => refreshData())
              }}
            >
              Retry
            </Btn>
          }
        >
          Could not load your saved layout and filters ({prefsFailed}); changes
          to them will not save until this succeeds.
        </Notice>
      )}
      {loadError && total !== null && (
        <Notice
          tone="quiet"
          className="rounded-none border-x-0 border-t-0 px-4"
          actions={
            <Btn
              variant="outline"
              onClick={() => {
                setLoadError(false)
                refreshData()
              }}
            >
              Retry
            </Btn>
          }
        >
          {loadErrorDetail ?? 'Could not load part of your applications.'}
        </Notice>
      )}

      <div className="relative min-h-0 flex-1">
        {/* An empty board is the FIRST thing a new person sees on the
            tracker's main page, and it fell through to AG Grid's own "No
            Rows To Show", which says nothing about what this surface is
            for and offers no way forward. It also could not tell the two
            empties apart: nothing tracked yet, and nothing matching the
            filters, want opposite next actions. Every sibling list
            (pipeline, mail, conversations) already distinguishes them. */}
        {total === 0 && !loadError && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-[var(--x-card)] p-8">
            <div className="max-w-sm text-center">
              {anyFilter && !boardEmpty ? (
                <>
                  <p className="text-sm text-[var(--x-ink)]">
                    No jobs match these filters.
                  </p>
                  <p className="mt-1 text-xs text-[var(--x-slate)]">
                    Your board still has jobs on it; this view is just narrowed
                    to nothing.
                  </p>
                  <Btn
                    variant="primary"
                    className="mt-3"
                    onClick={clearAllFilters}
                  >
                    Clear filters
                  </Btn>
                </>
              ) : (
                <>
                  <p className="text-sm text-[var(--x-ink)]">
                    Nothing on your board yet.
                  </p>
                  <p className="mt-1 text-xs text-[var(--x-slate)]">
                    Jobs arrive here once you subscribe to a few boards and
                    write a filter that says what you are looking for. You can
                    also paste links to add them yourself.
                  </p>
                  <div className="mt-3 flex flex-wrap justify-center gap-2">
                    <Btn variant="primary" href="/sources">
                      Choose boards
                    </Btn>
                    <Btn variant="outline" href="/filters">
                      Write a filter
                    </Btn>
                  </div>
                </>
              )}
            </div>
          </div>
        )}
        {!booted && !loadError && (
          <div className="absolute inset-0 overflow-hidden">
            <TableSkeleton rows={12} cols={6} />
          </div>
        )}
        {loadError && total === null ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 py-16">
            <p className="text-sm text-[var(--x-slate)]">
              {loadErrorDetail ??
                'Could not load your applications; try a refresh.'}
            </p>
            <Btn
              variant="outline"
              onClick={() => {
                setLoadError(false)
                refreshData()
              }}
            >
              Retry
            </Btn>
          </div>
        ) : (
          mounted && (
            <AgGridReact<JobRow>
              // Hidden, not unmounted, until the saved layout is applied:
              // the grid has to exist to fetch it (onGridReady), and shown
              // early its headers jumped from the default order and widths
              // to the saved ones on every load.
              className={booted ? undefined : 'invisible'}
              theme={LEDGER_THEME}
              rowModelType="infinite"
              rowHeight={40}
              headerHeight={36}
              cacheBlockSize={300}
              maxBlocksInCache={20}
              infiniteInitialRowCount={50}
              columnDefs={columnDefs}
              defaultColDef={DEFAULT_COL_DEF}
              getRowId={(p) => String(p.data.job_id)}
              onGridReady={onGridReady}
              onCellValueChanged={onCellValueChanged}
              // Enter opens the row, as on the kit's Tr. Only on a cell
              // that does not edit, and only the cell's own key press: a
              // control inside a cell (the status select, a link) and an
              // editor handle their own keys.
              onCellKeyDown={(e) => {
                const ev = e.event as KeyboardEvent | null | undefined
                if (ev?.key !== 'Enter' || !e.data) return
                if (!(ev.target as HTMLElement).classList.contains('ag-cell'))
                  return
                if (!('column' in e) || e.column.isCellEditable(e.node)) return
                setDetailJobId(e.data.job_id)
              }}
              // One header sort: the datasource sends only the first, and
              // a longer order is the Sort by stack's job.
              suppressMultiSort
              onSortChanged={(e) => {
                setHeaderSort(readHeaderSort(e.api))
                // Our own chevron-clearing fires this too; only a real
                // header click may dissolve the stack back to single-sort.
                // Either way the column layout persist (the original
                // binding of this event) still runs.
                if (clearingHeaderSortRef.current) {
                  clearingHeaderSortRef.current = false
                  persistLayout()
                  return
                }
                if (sortStackRef.current.length > 0) {
                  setSortStack([])
                  sortStackRef.current = []
                }
                persistLayout()
              }}
              onSelectionChanged={(e) =>
                setSelectedCount(e.api.getSelectedNodes().length)
              }
              onColumnMoved={persistLayout}
              onColumnResized={(e) => e.finished && persistLayout()}
              onColumnVisible={persistLayout}
              onColumnPinned={persistLayout}
              singleClickEdit
              rowSelection={{
                // Sheets-style: no checkbox column. Click selects the row,
                // shift-click extends the range, cmd/ctrl-click toggles.
                mode: 'multiRow',
                checkboxes: false,
                headerCheckbox: false,
                enableClickSelection: true,
                enableSelectionWithoutKeys: false,
              }}
              rowClassRules={{
                'opacity-50 italic': (p) => Boolean(p.data?.pending),
                'opacity-40': (p) => Boolean(p.data?.hidden),
              }}
            />
          )
        )}
      </div>

      <JobDetailDrawer
        jobId={detailJobId}
        onClose={() => setDetailJobId(null)}
        onRowPatched={(id, patch) => {
          const node = gridApiRef.current?.getRowNode(id)
          if (node?.data) node.setData({ ...node.data, ...patch })
        }}
      />

      <FooterBar
        left={
          <span className="flex items-center gap-2">
            <BoardHelp />
          </span>
        }
        right={
          total !== null
            ? `${fmtInt(total)} job${total === 1 ? '' : 's'}${
                computedAt ? ` as of ${fmtClock(computedAt)}` : ''
              }`
            : ''
        }
      />
    </div>
  )
}
