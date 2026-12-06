'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { toast } from 'sonner'
import type { ListedManagedBoard, ManagedBoard } from '@/app/admin/lib/api'
import {
  Btn,
  EmptyText,
  ExtLink,
  Hint,
  Ledger,
  LedgerHead,
  LoadState,
  PageHeader,
  Panel,
  quietLink,
  RefreshButton,
  RowChevron,
  Skeleton,
  sortRows,
  SubLine,
  Tag,
  taskTone,
  Td,
  Th,
  Toolbar,
  Tr,
  type SortState,
} from '@/app/admin/ui/kit'
import { fmtCost, fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import { BoardDrawer } from './board-drawer'
import { BusyLabel } from './busy-label'
import { BASE_PATH } from '@/lib/base-path'

function getSortValue(b: ListedManagedBoard, key: string): unknown {
  switch (key) {
    case 'name':
      return b.name
    case 'published':
      return b.published ? 1 : 0
    case 'jobs_on_board':
      return b.jobs_on_board
    case 'latest_run':
      return b.latest_run?.created_at ?? null
    case 'week_cost_usd':
      return b.week_cost_usd
    case 'open_feedback':
      return b.open_feedback
    default:
      return null
  }
}

/** When the newest run ended, or when it started if it has not. */
function runMoment(run: NonNullable<ListedManagedBoard['latest_run']>) {
  return run.finished_at ?? run.started_at ?? run.created_at
}

/**
 * The public boards, each run from one AI-authored filter prompt. The list
 * answers what an operator checks: is it public, how much is on it, did its
 * last run work, what did it cost this week, and has anyone said something
 * about it. The prompt, model, sources and revision live in the drawer.
 */
export default function ManagedBoardsPage() {
  const [boards, setBoards] = useState<ListedManagedBoard[] | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [refreshing, setRefreshing] = useState(false)
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState<SortState | null>(null)
  const [bootstrapping, setBootstrapping] = useState(false)

  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const rawId = searchParams.get('id')
  const editingId = rawId !== null && /^\d+$/.test(rawId) ? Number(rawId) : null
  const setEditingId = useCallback(
    (id: number | null) => {
      router.push(id === null ? pathname : `${pathname}?id=${id}`, {
        scroll: false,
      })
    },
    [router, pathname],
  )

  const load = useCallback(() => {
    setRefreshing(true)
    fetch(`${BASE_PATH}/admin/api/managed-boards`, { cache: 'no-store' })
      .then((r) => {
        if (r.status === 404) {
          setState((s) => (s === 'ok' ? s : 'missing'))
          return null
        }
        if (!r.ok) throw new Error(String(r.status))
        return r.json()
      })
      .then((d: { boards: ListedManagedBoard[] } | null) => {
        if (d === null) return
        setBoards(Array.isArray(d.boards) ? d.boards : [])
        setState('ok')
      })
      .catch(() => {
        // A refresh that fails keeps what already loaded: only the first
        // load may hand the panel over to the error surface.
        setBoards((prev) => {
          if (prev !== null) {
            toast.error(
              'Could not refresh managed boards; showing the last loaded list.',
            )
          }
          return prev
        })
        setState((s) => (s === 'ok' ? s : 'error'))
      })
      .finally(() => setRefreshing(false))
  }, [])

  useEffect(load, [load])

  const runBootstrap = useCallback(() => {
    setBootstrapping(true)
    fetch(`${BASE_PATH}/admin/api/managed-boards/bootstrap`, { method: 'POST' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: { boards: ManagedBoard[] }) => {
        const n = Array.isArray(d.boards) ? d.boards.length : 0
        toast.success(`Bootstrap ran: ${fmtInt(n)} starter board(s) present.`)
        load()
      })
      .catch(() => toast.error('Could not run bootstrap.'))
      .finally(() => setBootstrapping(false))
  }, [load])

  const filtered = useMemo(() => {
    const rows = boards ?? []
    const q = search.trim().toLowerCase()
    if (q === '') return rows
    return rows.filter(
      (b) =>
        b.name.toLowerCase().includes(q) ||
        b.slug.toLowerCase().includes(q) ||
        b.description.toLowerCase().includes(q),
    )
  }, [boards, search])

  const rows = useMemo(
    () => sortRows(filtered, sort, getSortValue),
    [filtered, sort],
  )

  // A save answers the board's definition; the list's own figures (jobs,
  // runs, spend) stay as they were until the next read.
  const onSaved = useCallback((fresh: ManagedBoard) => {
    setBoards(
      (prev) =>
        prev?.map((b) => (b.id === fresh.id ? { ...b, ...fresh } : b)) ?? prev,
    )
  }, [])

  const published = boards?.filter((b) => b.published).length ?? 0
  const bootstrap = (
    <Btn
      variant="outline"
      size="sm"
      disabled={bootstrapping}
      onClick={runBootstrap}
    >
      <BusyLabel
        busy={bootstrapping}
        idle="Create starter boards"
        active="Creating…"
      />
    </Btn>
  )

  return (
    <div>
      <PageHeader
        title="Managed boards"
        count={
          boards !== null
            ? `${fmtInt(published)} of ${fmtInt(boards.length)} public`
            : undefined
        }
        description={
          <>
            Public job boards, each run from one AI-authored filter prompt with
            no per-posting review once published.{' '}
            <Hint text="Creating starter boards adds a draft for each starter definition that has no board yet. It is safe to run again: it creates nothing that exists and reports every starter board afterward.">
              Starter boards
            </Hint>
          </>
        }
        actions={
          <>
            {bootstrap}
            <RefreshButton onClick={load} loading={refreshing} />
          </>
        }
      />

      {state === 'missing' && (
        <LoadState state="missing" noun="managed boards" />
      )}
      {state === 'error' && (
        <LoadState state="error" noun="managed boards" onRetry={load} />
      )}
      {(state === 'loading' || state === 'ok') && (
        <Panel flush>
          <Toolbar
            search={search}
            onSearch={setSearch}
            placeholder="Search name, slug, description…"
          />
          <Ledger minW={900}>
            <LedgerHead>
              <Th sortKey="name" sort={sort} onSort={setSort}>
                Board
              </Th>
              <Th sortKey="published" sort={sort} onSort={setSort}>
                State
              </Th>
              <Th
                right
                sortKey="jobs_on_board"
                sort={sort}
                onSort={setSort}
                defaultDir="desc"
                className="whitespace-nowrap"
              >
                On board
              </Th>
              <Th
                sortKey="latest_run"
                sort={sort}
                onSort={setSort}
                defaultDir="desc"
                className="whitespace-nowrap"
              >
                Latest run
              </Th>
              <Th
                right
                sortKey="week_cost_usd"
                sort={sort}
                onSort={setSort}
                defaultDir="desc"
                className="whitespace-nowrap"
              >
                Spend, 7 days
              </Th>
              <Th
                right
                sortKey="open_feedback"
                sort={sort}
                onSort={setSort}
                defaultDir="desc"
                className="whitespace-nowrap"
              >
                Open feedback
              </Th>
              <Th />
            </LedgerHead>
            <tbody>
              {state === 'loading' &&
                Array.from({ length: SKELETON_ROWS }, (_, i) => (
                  <tr
                    key={i}
                    aria-hidden
                    className="h-11 border-b border-[var(--x-hair)]"
                  >
                    {SKELETON_CELLS.map((w, c) => (
                      <td key={c} className="px-4">
                        {w && <Skeleton className={`h-3 ${w}`} />}
                      </td>
                    ))}
                  </tr>
                ))}
              {rows.map((b) => (
                <Tr
                  key={b.id}
                  label={b.name}
                  onOpen={() => setEditingId(b.id)}
                  className="align-top"
                >
                  <Td className="py-2.5">
                    <span className="block text-[var(--x-ink)]">{b.name}</span>
                    {b.description && (
                      <span className="line-clamp-2 max-w-2xl min-w-60 text-xs text-[var(--x-slate)]">
                        {b.description}
                      </span>
                    )}
                  </Td>
                  <Td className="py-2.5">
                    <Tag tone={b.published ? 'good' : 'quiet'}>
                      {b.published ? 'public' : 'draft'}
                    </Tag>
                  </Td>
                  <Td num className="py-2.5">
                    {b.published ? (
                      <span onClick={(e) => e.stopPropagation()}>
                        <ExtLink
                          href={`${BASE_PATH}/lists/${b.slug}`}
                          className={`${quietLink} tabular-nums`}
                        >
                          {fmtInt(b.jobs_on_board)}
                        </ExtLink>
                      </span>
                    ) : (
                      fmtInt(b.jobs_on_board)
                    )}
                  </Td>
                  <Td nowrap className="py-2.5">
                    {b.latest_run ? (
                      <>
                        <Tag tone={taskTone(b.latest_run.status)}>
                          {humanize(b.latest_run.status)}
                        </Tag>
                        <SubLine>
                          {fmtDateTime(runMoment(b.latest_run))}
                        </SubLine>
                      </>
                    ) : (
                      <span className="text-xs text-[var(--x-ash)]">
                        never run
                      </span>
                    )}
                  </Td>
                  <Td num className="py-2.5">
                    {b.week_cost_usd > 0 ? fmtCost(b.week_cost_usd) : ''}
                  </Td>
                  <Td num className="py-2.5">
                    {b.open_feedback > 0 && (
                      <Link
                        href={`/admin/list-feedback?list=${encodeURIComponent(b.slug)}`}
                        className={`${quietLink} tabular-nums`}
                        onClick={(e) => e.stopPropagation()}
                      >
                        {fmtInt(b.open_feedback)}
                      </Link>
                    )}
                  </Td>
                  <RowChevron />
                </Tr>
              ))}
            </tbody>
          </Ledger>
          {state === 'ok' && rows.length === 0 && (
            <EmptyText>
              {boards && boards.length > 0
                ? 'No boards match this search.'
                : 'No managed boards yet. Create the starter boards to begin.'}
            </EmptyText>
          )}
        </Panel>
      )}

      <BoardDrawer
        boardId={editingId}
        onClose={() => setEditingId(null)}
        onSaved={onSaved}
      />
    </div>
  )
}

/** The board count is small and known shape; enough rows to hold the
 *  table's height while it loads. */
const SKELETON_ROWS = 6
const SKELETON_CELLS = [
  'w-48',
  'w-14',
  'ml-auto w-10',
  'w-20',
  'ml-auto w-12',
  'ml-auto w-8',
  '',
]
