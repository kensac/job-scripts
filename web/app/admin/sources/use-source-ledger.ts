'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { toast } from 'sonner'
import type { AdminSource, AdminSourceGroup } from '@/app/admin/lib/api'
import { sortRows, type SortState, useListWindow } from '@/app/admin/ui/kit'
import { useDebouncedValue } from '@/app/admin/lib/use-debounced-value'
import { fmtInt } from '@/app/admin/lib/format'
import { useLiveFeed } from '@/hooks/useLiveFeed'
import { type TaskEvent } from '@/lib/jobs/tracker/realtime'
import {
  type DeleteBlocked,
  type IngestProgress,
  intervalLabel,
  op,
  type PendingSwitchOff,
  type SourceFields,
} from './source-ops'
import { BASE_PATH } from '@/lib/base-path'

export type TreeItem =
  | {
      type: 'group'
      kind: string
      rows: AdminSource[]
      expanded: boolean
      /** The cadence most of the format's boards share, for overrides. */
      mode: number | null
      overrides: number
    }
  | { type: 'row'; s: AdminSource; override: boolean }

/**
 * Everything the Sources tab and its drawer hold. It lives with the page,
 * not the tab, so a search, a selection or a half-typed bundle survives a
 * visit to another tab, and the ledger is read once (see ledgerShown).
 */
export function useSourceLedger(tab: string) {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const [sources, setSources] = useState<AdminSource[] | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [sort, setSort] = useState<SortState | null>(null)
  const [bundles, setBundles] = useState<AdminSourceGroup[]>([])
  const [adminShape, setAdminShape] = useState(true)
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState<AdminSource | 'new' | null>(null)
  // True when the drawer was opened BY an off-flip on a subscribed board,
  // so it opens with the off-confirm armed instead of eating the gesture.
  const [editingArmedOff, setEditingArmedOff] = useState(false)
  // A cadence choice is STAGED, not committed: a Menu selection does not
  // read as a committing gesture, and committing one re-schedules a whole
  // format's pulls.
  const [pendingCadence, setPendingCadence] = useState<{
    key: string
    selector: Record<string, unknown>
    hours: number
    label: string
    count: number
  } | null>(null)
  const [deleteBlocked, setDeleteBlocked] = useState<DeleteBlocked | null>(null)
  // A stale refusal must not follow the drawer to another source.
  useEffect(() => setDeleteBlocked(null), [editing])
  const [grpName, setGrpName] = useState('')
  const [grpMembers, setGrpMembers] = useState('')
  const [grpDescription, setGrpDescription] = useState('')
  /** Non-null while editing a bundle's members through the picker; the
   *  CSV input is only the create path. */
  const [grpPicker, setGrpPicker] = useState<string[] | null>(null)
  const [grpAdd, setGrpAdd] = useState('')
  const [ingestTasks, setIngestTasks] = useState<IngestProgress[] | null>(null)
  const [pendingOff, setPendingOff] = useState<PendingSwitchOff | null>(null)
  const [search, setSearch] = useState('')
  // 751 rows re-filtered per keystroke was the audit's benchmark of
  // waste; the pause matches every other list search in the pane.
  const debouncedSearch = useDebouncedValue(search, 250)
  // In the URL like the kind filter: half the filter set being shareable
  // and half not was its own small lie about what a link carries.
  const bundleFilter = searchParams.get('bundle')
  const [deepLinked] = useState(() =>
    ['kind', 'state', 'bundle', 'tab'].some((k) => searchParams.has(k)),
  )
  const stateFilter = searchParams.get('state')
  /** Row selection for bulk switch writes; names, since names are the id. */
  const [selected, setSelected] = useState<Set<string>>(new Set())

  // Resolves with the rows it loaded (null when the load failed), so a
  // write that just succeeded can point the open drawer at the row the
  // API actually holds instead of at the object it was opened with.
  const load = useCallback(() => {
    setLoadFailed(false)
    return fetch(`${BASE_PATH}/admin/api/admin-sources`, { cache: 'no-store' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then(
        (d: {
          sources: AdminSource[]
          adminShape: boolean
          groups?: AdminSourceGroup[]
        }) => {
          const rows = Array.isArray(d.sources) ? d.sources : []
          setSources(rows)
          setAdminShape(Boolean(d.adminShape))
          setBundles(Array.isArray(d.groups) ? d.groups : [])
          return rows
        },
      )
      .catch(() => {
        // NOT setSources([]): an empty array renders "No sources yet. Add
        // one from the header." over a 751-board catalog, a failure
        // dressed as an achievement, with only an expiring toast saying
        // otherwise. The failure stays a failure on screen.
        setLoadFailed(true)
        return null
      })
  }, [])
  /** After a re-read, the open drawer follows its row: the object it was
   *  opened with predates whatever the read brought (a pull in flight,
   *  a finished one). */
  const repoint = useCallback((rows: AdminSource[] | null) => {
    if (!rows) return
    setEditing((prev) =>
      prev && prev !== 'new'
        ? (rows.find((r) => r.name === prev.name) ?? prev)
        : prev,
    )
  }, [])

  // The ledger is 4.4 MB at 8,375 sources and only the Sources tab shows it,
  // so it loads the first time that tab is open, never under the other tabs,
  // and a finished pull re-reads it only once it has loaded.
  const ledgerShown = tab === 'sources'
  const ledgerRequested = useRef(false)

  // Progress for a manual pull, from the task feed every other admin page
  // listens to, so each bar moves past 'running'. Read from onEvent, which
  // sees every event: the feed's `data` is only the latest, so of several
  // events landing before a render all but the last were lost, and a bar
  // whose `done` was among them never finished.
  const reloadTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const feed = useLiveFeed<TaskEvent>('admin', {
    onEvent: ({ task: t }) => {
      if (t.kind !== 'ingest_source') return
      setIngestTasks(
        (prev) =>
          prev?.map((x) =>
            x.task_id === t.id
              ? {
                  ...x,
                  status: t.status,
                  done: t.progress?.done ?? x.done,
                  total: t.progress?.total ?? x.total,
                  error: t.error ?? x.error,
                }
              : x,
          ) ?? prev,
      )
      // A terminal pull event names its board (task.source): the list
      // re-reads so that row's task clears and its last-pull facts update.
      // Debounced by ref: a fleet finishing 700 pulls must not mean 700
      // reads.
      if (!t.source || !ledgerRequested.current) return
      if (
        t.status !== 'done' &&
        t.status !== 'failed' &&
        t.status !== 'cancelled'
      )
        return
      if (reloadTimer.current) clearTimeout(reloadTimer.current)
      reloadTimer.current = setTimeout(() => {
        reloadTimer.current = null
        void load().then(repoint)
      }, 4000)
    },
  })
  const feedLive = feed.state === 'live'

  useEffect(() => {
    if (!ledgerShown || ledgerRequested.current) return
    ledgerRequested.current = true
    void load()
  }, [load, ledgerShown])

  // Dashboard rich links land on ?src=<name>: open that source's drawer.
  // Consumed once per value: keying the open on `sources` alone re-opened
  // the drawer on every catalog reload, so closing it survived only until
  // the next save's refresh. A name that resolves to nothing says so
  // instead of silently doing nothing.
  const srcParam = searchParams.get('src')
  const handledSrc = useRef<string | null>(null)
  useEffect(() => {
    if (!srcParam || sources === null) return
    if (handledSrc.current === srcParam) return
    handledSrc.current = srcParam
    const found = sources.find((s) => s.name === srcParam)
    if (found) {
      setEditingArmedOff(false)
      setEditing(found)
    } else toast.error(`no source named ${srcParam} in this catalog`)
  }, [srcParam, sources])

  /**
   * One source write. Resolves with whether the API took it, because
   * every caller that changes local state has to know: a value kept on
   * screen over a refusal is a rejected edit sitting in the list behind
   * an error toast that expires, which is the whole bug.
   */
  const patchSource = useCallback(
    async (name: string, patch: Record<string, unknown>): Promise<boolean> => {
      try {
        await op({ op: 'patch', name, ...patch })
        toast.success(`Saved ${name}.`)
        return true
      } catch (e) {
        toast.error(`could not save the source: ${(e as Error).message}`)
        return false
      }
    },
    [],
  )

  const toggleActive = useCallback(
    (src: AdminSource, active: boolean) => {
      const show = (v: boolean) => {
        setSources(
          (prev) =>
            prev?.map((x) => (x.name === src.name ? { ...x, active: v } : x)) ??
            prev,
        )
        setEditing((prev) =>
          prev !== null && prev !== 'new' && prev.name === src.name
            ? { ...prev, active: v }
            : prev,
        )
      }
      // The flip stays optimistic, because a switch has to answer the
      // finger that moved it, but a refusal puts it back: a switch left
      // showing a state the API rejected is the same lost write as a
      // rejected field left sitting in the row.
      show(active)
      void patchSource(src.name, { active }).then((ok) => {
        if (!ok) show(!active)
      })
    },
    [patchSource],
  )

  // The kind filter lives in the URL so "just the workday boards" is a
  // shareable view, like ?src= and ?tab= already are.
  const kindFilter = searchParams.get('kind')
  const setUrlFilter = useCallback(
    (key: string, v: string | null) => {
      const q = new URLSearchParams(searchParams.toString())
      if (v === null) q.delete(key)
      else q.set(key, v)
      const qs = q.toString()
      router.push(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [searchParams, pathname, router],
  )
  const setUrlFilters = useCallback(
    (values: Record<string, string | null>) => {
      const q = new URLSearchParams(searchParams.toString())
      for (const [key, v] of Object.entries(values)) {
        if (v === null || v === '') q.delete(key)
        else q.set(key, v)
      }
      const qs = q.toString()
      router.push(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [searchParams, pathname, router],
  )
  const setKindFilter = useCallback(
    (k: string | null) => setUrlFilter('kind', k),
    [setUrlFilter],
  )
  const setBundleFilter = useCallback(
    (v: string | null) => setUrlFilter('bundle', v),
    [setUrlFilter],
  )
  const setStateFilter = useCallback(
    (v: string | null) => setUrlFilter('state', v),
    [setUrlFilter],
  )

  /**
   * One write for a whole category. The toast reports selected AND
   * changed, because they differ whenever a row was already in the
   * asked-for state, and "12 switched off" about 9 writes is the same
   * claimed-a-write-that-did-not-happen bug #345 was busy avoiding.
   */
  const switchCategory = useCallback(
    (
      selector: { kind?: string; group?: string; names?: string[] },
      set: { active?: boolean; ingest_interval_hours?: number },
    ) => {
      setBusy(true)
      setPendingOff(null)
      op({ op: 'switch', ...set, ...selector })
        .then((d) => {
          // A names-write consumed the selection; keeping it checked
          // offers a second write against rows that may have moved.
          if (selector.names) setSelected(new Set())
          const r = d as { selected?: string[]; changed?: string[] }
          const selected = Array.isArray(r.selected) ? r.selected.length : 0
          const changed = Array.isArray(r.changed) ? r.changed.length : 0
          // Both numbers, always: a row already at the asked-for values
          // was not changed, and saying otherwise claims a write that
          // did not happen.
          const did =
            set.active !== undefined
              ? `switched ${set.active ? 'on' : 'off'}`
              : `set to ${intervalLabel(set.ingest_interval_hours ?? 1)} pulls`
          toast.success(
            `${fmtInt(selected)} selected, ${fmtInt(changed)} ${did}.`,
          )
          load()
        })
        .catch((e: Error) => toast.error(`could not switch: ${e.message}`))
        .finally(() => setBusy(false))
    },
    [load],
  )

  /** Commits a staged cadence choice and clears it. */
  const applyCadence = useCallback(
    (pending: NonNullable<typeof pendingCadence>) => {
      switchCategory(pending.selector, {
        ingest_interval_hours: pending.hours,
      })
      setPendingCadence(null)
    },
    [switchCategory],
  )

  const pull = useCallback(
    (names?: string[]) => {
      setBusy(true)
      const skippedSentence = (skipped: Array<{ source: string }>) =>
        skipped.length === 0
          ? ''
          : ` ${skipped.length === 1 ? `${skipped[0].source} is` : `${fmtInt(skipped.length)} are`} already pulling and ${skipped.length === 1 ? 'was' : 'were'} left alone.`
      op({ op: 'ingest', sources: names })
        .then((d) => {
          const r = d as {
            tasks?: Array<{ source: string; task_id: string }>
            in_flight?: Array<{ source: string; task_id: string }>
          }
          const tasks = (r.tasks ?? []).map((t) => ({
            ...t,
            status: 'running',
            done: 0,
            total: 0,
          }))
          setIngestTasks(tasks)
          const skipped = r.in_flight ?? []
          toast.success(
            (tasks.length > 0
              ? `Pulling ${tasks.length} source${tasks.length === 1 ? '' : 's'}.`
              : 'Nothing to pull.') + skippedSentence(skipped),
          )
          // The rows' task fields are the server's word; re-read them,
          // and point an open drawer at its fresh row so Pull now reads
          // the pull it just started.
          void load().then(repoint)
        })
        .catch(
          (
            e: Error & { status?: number; detail?: { in_flight?: unknown } },
          ) => {
            // 409 IN_PROGRESS: every board named already has a pull in
            // flight; that is a fact, not a failure.
            if (e.status === 409) {
              const skipped = Array.isArray(e.detail?.in_flight)
                ? (e.detail!.in_flight as Array<{ source: string }>)
                : []
              toast(
                skipped.length === 1
                  ? `${skipped[0].source} is already pulling; it finishes on its own.`
                  : `${skipped.length > 0 ? fmtInt(skipped.length) : 'Those'} boards are already pulling; they finish on their own.`,
              )
              void load().then(repoint)
              return
            }
            toast.error('could not start the pull')
          },
        )
        .finally(() => setBusy(false))
    },
    [load, repoint],
  )

  const deleteSource = useCallback(
    (name: string, force: boolean) => {
      setBusy(true)
      fetch(`${BASE_PATH}/admin/api/admin-sources`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ op: 'delete', name, force }),
      })
        .then(async (res) => {
          const d = (await res.json().catch(() => null)) as {
            blocked?: DeleteBlocked
          } | null
          if (res.status === 409 && d?.blocked) {
            // The refusal is the guard working: show what would be orphaned.
            setDeleteBlocked(d.blocked)
            return
          }
          if (!res.ok) {
            toast.error(
              res.status === 404
                ? 'the API does not support deleting sources yet'
                : 'could not delete the source',
            )
            return
          }
          toast.success(`Deleted ${name}.`)
          setEditing(null)
          load()
        })
        .catch(() => toast.error('could not delete the source'))
        .finally(() => setBusy(false))
    },
    [load],
  )

  const deleteBundle = useCallback(
    (name: string) => {
      op({ op: 'group_delete', name })
        .then(() => {
          toast.success(`Deleted bundle ${name}.`)
          load()
        })
        .catch(() => toast.error('could not delete the bundle'))
    },
    [load],
  )

  const saveFromDrawer = useCallback(
    (name: string, patch: SourceFields, isNew: boolean) => {
      if (isNew) {
        setBusy(true)
        op({ op: 'create', name, ...patch })
          .then(() => {
            toast.success('Source added.')
            setEditing(null)
            load()
          })
          .catch((e: Error) =>
            toast.error(`could not add the source: ${e.message}`),
          )
          .finally(() => setBusy(false))
      } else {
        // Nothing is merged ahead of the answer. The API refuses saves it
        // cannot ingest (a Lever board with no company comes back
        // COMPANY_REQUIRED, a pattern that will not compile comes back the
        // regex engine's complaint), and a merge written before that
        // answer leaves the rejected value sitting in the row while the
        // only sign it did not take is a toast that expires. The row
        // changes when the API says it changed.
        setBusy(true)
        patchSource(name, patch)
          .then((ok) => {
            if (!ok) return undefined
            return load().then((rows) => {
              // Re-point the drawer at the row the API holds: the object
              // it was opened with still carries the old values, so the
              // fields would read dirty against a save that landed.
              const fresh = rows?.find((s) => s.name === name)
              if (fresh) setEditing(fresh)
            })
          })
          .finally(() => setBusy(false))
      }
    },
    [load, patchSource],
  )

  // The category rows, derived from the list already loaded. `kind` and
  // the switch endpoint ship in the same API change, so kind being absent
  // everywhere is the feature-detect: none of the category UI renders on a
  // deployment that could not honour its writes. Memoised: these were
  // full-array scans on every render, which the audit flagged once the
  // array stopped being 16 long.
  const { kindMap, kinds, hasKinds, hasIntervals, hasLastNew, byName } =
    useMemo(() => {
      const rows = sources ?? []
      const kindMap = new Map<
        string,
        {
          total: number
          active: number
          subscriptions: number
          intervals: Set<number>
        }
      >()
      for (const s of rows) {
        if (!s.kind) continue
        const e = kindMap.get(s.kind) ?? {
          total: 0,
          active: 0,
          subscriptions: 0,
          intervals: new Set<number>(),
        }
        e.total += 1
        if (s.active) {
          e.active += 1
          // Only active rows lose anything by an off: the rest are reported
          // as selected-not-changed by the endpoint itself.
          e.subscriptions += s.subscribers ?? 0
        }
        if (typeof s.ingest_interval_hours === 'number') {
          e.intervals.add(s.ingest_interval_hours)
        }
        kindMap.set(s.kind, e)
      }
      return {
        kindMap,
        kinds: [...kindMap.entries()].sort((a, b) => b[1].total - a[1].total),
        hasKinds: kindMap.size > 0,
        // Interval controls feature-detect separately from kind: the two
        // ship in different API changes, and an editor against a deployment
        // that would drop the write is the lost-write bug again.
        hasIntervals: rows.some(
          (s) => typeof s.ingest_interval_hours === 'number',
        ),
        // The KEY, not the value: null means "never produced a posting",
        // which is the signal, while an absent key is an API predating it.
        hasLastNew: rows.some((s) => 'last_new_posting_at' in s),
        byName: new Map(rows.map((s) => [s.name, s])),
      }
    }, [sources])

  const bundleStates = useMemo(() => {
    const out = new Map<
      string,
      { active: number; subscriptions: number; intervals: Set<number> }
    >()
    for (const b of bundles) {
      let active = 0
      let subscriptions = 0
      const intervals = new Set<number>()
      for (const m of b.members) {
        const s = byName.get(m)
        if (s?.active) {
          active += 1
          subscriptions += s.subscribers ?? 0
        }
        if (typeof s?.ingest_interval_hours === 'number') {
          intervals.add(s.ingest_interval_hours)
        }
      }
      out.set(b.name, { active, subscriptions, intervals })
    }
    return out
  }, [bundles, byName])
  const bundleState = (b: AdminSourceGroup) =>
    bundleStates.get(b.name) ?? {
      active: 0,
      subscriptions: 0,
      intervals: new Set<number>(),
    }

  // Every filter composes; the search matches everything a row shows.
  // Client-side on purpose: the endpoint returns the whole catalog in one
  // response, so the full set is already here and slicing it locally
  // misstates nothing.
  const q = debouncedSearch.trim().toLowerCase()
  const visible = useMemo(() => {
    if (sources === null) return null
    let rows = sources
    if (kindFilter !== null) rows = rows.filter((s) => s.kind === kindFilter)
    if (stateFilter === 'on') rows = rows.filter((s) => s.active)
    if (stateFilter === 'off') rows = rows.filter((s) => !s.active)
    if (bundleFilter !== null) {
      const members = new Set(
        bundles.find((b) => b.name === bundleFilter)?.members ?? [],
      )
      rows = rows.filter((s) => members.has(s.name))
    }
    if (q !== '') {
      rows = rows.filter(
        (s) =>
          s.name.toLowerCase().includes(q) ||
          (s.company?.toLowerCase().includes(q) ?? false) ||
          (s.description?.toLowerCase().includes(q) ?? false) ||
          (s.listings_url?.toLowerCase().includes(q) ?? false),
      )
    }
    return rows
  }, [sources, kindFilter, stateFilter, bundleFilter, bundles, q])

  const filtered =
    kindFilter !== null ||
    stateFilter !== null ||
    bundleFilter !== null ||
    q !== ''

  // Sorted once per change, not re-sorted (751 allocations) per render
  // from inside the JSX.
  const sortedVisible = useMemo(
    () =>
      visible === null
        ? []
        : sortRows(visible, sort, (r, key) =>
            key === 'last_pull'
              ? (r.last_ingest_at ?? null)
              : (r[key as keyof AdminSource] ?? null),
          ),
    [visible, sort],
  )

  /**
   * The catalog as a tree: one collapsible section per board format, the
   * format's verbs and cadence on its row, the sources beneath. A flat
   * 751-row ledger under a separate formats panel was two views of one
   * structure (think of it like the output of tree). Sections start
   * collapsed; a search or filter opens the sections it hits.
   */
  const [openKinds, setOpenKinds] = useState<Set<string>>(new Set())
  const toggleKind = (kind: string) =>
    setOpenKinds((prev) => {
      const next = new Set(prev)
      if (next.has(kind)) next.delete(kind)
      else next.add(kind)
      return next
    })
  const treeRows = useMemo<TreeItem[]>(() => {
    if (!hasKinds)
      return sortedVisible.map((s) => ({ type: 'row', s, override: false }))
    const groups = new Map<string, AdminSource[]>()
    for (const s of sortedVisible) {
      const k = s.kind ?? 'other'
      groups.set(k, [...(groups.get(k) ?? []), s])
    }
    const order = [...kinds.map(([k]) => k), 'other'].filter((k) =>
      groups.has(k),
    )
    const out: TreeItem[] = []
    for (const kind of order) {
      const rows = groups.get(kind) ?? []
      // The cadence most boards of this format use, over the whole catalog
      // and not the filtered slice, so an override stays an override under
      // a search.
      const counts = new Map<number, number>()
      for (const x of sources ?? []) {
        if ((x.kind ?? 'other') !== kind) continue
        if (typeof x.ingest_interval_hours === 'number')
          counts.set(
            x.ingest_interval_hours,
            (counts.get(x.ingest_interval_hours) ?? 0) + 1,
          )
      }
      const mode =
        counts.size > 1
          ? [...counts.entries()].sort((a, b) => b[1] - a[1])[0][0]
          : null
      const overrides =
        mode === null
          ? 0
          : (sources ?? []).filter(
              (x) =>
                (x.kind ?? 'other') === kind &&
                typeof x.ingest_interval_hours === 'number' &&
                x.ingest_interval_hours !== mode,
            ).length
      const expanded = openKinds.has(kind) || (filtered && rows.length <= 60)
      out.push({ type: 'group', kind, rows, expanded, mode, overrides })
      if (expanded) {
        for (const s of rows) {
          out.push({
            type: 'row',
            s,
            override:
              mode !== null &&
              typeof s.ingest_interval_hours === 'number' &&
              s.ingest_interval_hours !== mode,
          })
        }
      }
    }
    return out
  }, [sortedVisible, hasKinds, kinds, sources, openKinds, filtered])
  const treeWindow = useListWindow(treeRows)
  const colCount =
    5 +
    (adminShape ? 2 : 0) +
    (hasKinds ? 1 : 0) +
    (hasIntervals ? 1 : 0) +
    (hasLastNew ? 1 : 0)

  // The Band's five passes over the catalog, once per catalog change
  // instead of once per render each.
  const bandCounts = useMemo(() => {
    if (sources === null) return null
    const fresh = (x: AdminSource) =>
      x.last_ingest_at != null &&
      Date.now() - new Date(x.last_ingest_at).getTime() < 24 * 3600_000
    return {
      active: sources.filter((x) => x.active).length,
      pulledOk: sources.filter(
        (x) => x.active && x.last_ingest_status === 'done' && fresh(x),
      ).length,
      staleOrFailing: sources.filter(
        (x) => x.active && (x.last_ingest_status === 'failed' || !fresh(x)),
      ).length,
      anyFailing: sources.some(
        (x) => x.active && x.last_ingest_status === 'failed',
      ),
      disabled: sources.filter((x) => !x.active).length,
    }
  }, [sources])

  const toggleSelected = useCallback((name: string) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      return next
    })
  }, [])

  return {
    sources,
    loadFailed,
    sort,
    setSort,
    bundles,
    adminShape,
    busy,
    setBusy,
    editing,
    setEditing,
    editingArmedOff,
    setEditingArmedOff,
    pendingCadence,
    setPendingCadence,
    deleteBlocked,
    setDeleteBlocked,
    grpName,
    setGrpName,
    grpMembers,
    setGrpMembers,
    grpDescription,
    setGrpDescription,
    grpPicker,
    setGrpPicker,
    grpAdd,
    setGrpAdd,
    ingestTasks,
    pendingOff,
    setPendingOff,
    search,
    setSearch,
    deepLinked,
    bundleFilter,
    stateFilter,
    kindFilter,
    selected,
    setSelected,
    feedLive,
    load,
    toggleActive,
    setUrlFilters,
    setKindFilter,
    setBundleFilter,
    setStateFilter,
    switchCategory,
    applyCadence,
    pull,
    deleteSource,
    deleteBundle,
    saveFromDrawer,
    kindMap,
    kinds,
    hasKinds,
    hasIntervals,
    hasLastNew,
    byName,
    bundleState,
    visible,
    filtered,
    openKinds,
    setOpenKinds,
    toggleKind,
    treeWindow,
    colCount,
    bandCounts,
    toggleSelected,
  }
}

export type SourceLedger = ReturnType<typeof useSourceLedger>
