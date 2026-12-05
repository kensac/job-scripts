'use client'

import { useCallback, useEffect, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { useDebouncedValue } from '../lib/use-debounced-value'
import {
  ActiveFilters,
  ConnectionFooter,
  ConnectionRows,
  fetchListJson,
  Ledger,
  LedgerHead,
  Menu,
  MultiMenu,
  PageHeader,
  Panel,
  RefreshButton,
  RowChevron,
  TabRow,
  Tag,
  Td,
  Th,
  Toolbar,
  Tr,
  useConnection,
  type SortState,
} from '../ui/kit'
import { ColumnFilterEditor } from '../ui/column-filter-editor'
import { useAdminUsers } from '../ui/users'
import { JobDrawer } from '../components/job-drawer'
import { fmtAge, fmtDay, fmtInt } from '../lib/format'
import type { CatalogPage, CatalogPosting } from '../lib/api'
import {
  columnFilterLabel,
  readColumnFilters,
  type ColumnFilter,
  type FilterField,
} from '@/lib/jobs/tracker/column-filters'
import { BASE_PATH } from '@/lib/base-path'

type OnBoard = 'all' | 'on' | 'off'

/** What a reader needs first about a posting: is it still up, and has
 * anything looked. Unlisted wins: a source dropping it outranks a stale
 * "open" from an earlier verification. */
function status(row: CatalogPosting) {
  if (!row.available) return <Tag tone="danger">unlisted</Tag>
  if (row.closed === 'closed') return <Tag tone="danger">closed</Tag>
  if (row.closed === 'open') return <Tag tone="good">open</Tag>
  return <Tag tone="quiet">unchecked</Tag>
}

function commaList(value: string | null): string[] {
  return (value ?? '')
    .split(',')
    .map((v) => v.trim())
    .filter(Boolean)
}

/**
 * Every posting in the catalog, checked or not (GET /admin/jobs/catalog).
 * Jobs is the verdict ledger's view and never lists a posting nothing has
 * checked, which is most of the catalog; this is the page for "which open
 * Ramp postings are older than 30 days" and "why is this not on their
 * board".
 */
export default function CatalogPage() {
  const params = useSearchParams()
  const router = useRouter()
  const pathname = usePathname()
  const [search, setSearch] = useState(() => params.get('q') ?? '')
  const debouncedSearch = useDebouncedValue(search, 300)
  const [sources, setSources] = useState<string[]>(() =>
    commaList(params.get('sources')),
  )
  const [sourceNames, setSourceNames] = useState<string[]>([])
  const [boardUser, setBoardUser] = useState<string | null>(() =>
    params.get('user'),
  )
  const [onBoard, setOnBoard] = useState<OnBoard>('all')
  const [rules, setRules] = useState<ColumnFilter[]>(() => {
    try {
      return readColumnFilters(JSON.parse(params.get('filters') ?? '[]'))
    } catch {
      return []
    }
  })
  const [fields, setFields] = useState<FilterField[]>([])
  const [showConditions, setShowConditions] = useState(rules.length > 0)
  const [sorts, setSorts] = useState<SortState[]>([
    { key: 'added_at', dir: 'desc' },
  ])
  const sort = sorts[0] ?? null
  const onSort = (s: SortState | null) => setSorts(s ? [s] : [])
  const [total, setTotal] = useState<number | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const { users } = useAdminUsers()

  const selectedUrl = params.get('job')
  const setSelectedUrl = useCallback(
    (url: string | null) => {
      const p = new URLSearchParams(params.toString())
      if (url === null) p.delete('job')
      else p.set('job', url)
      router.push(`${pathname}${p.size ? `?${p}` : ''}`, { scroll: false })
    },
    [router, pathname, params],
  )

  useEffect(() => {
    const controller = new AbortController()
    fetch(`${BASE_PATH}/admin/api/admin-sources?only=names`, {
      cache: 'no-store',
      signal: controller.signal,
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (Array.isArray(d?.names)) setSourceNames(d.names)
      })
      .catch(() => {})
    return () => controller.abort()
  }, [])

  // One query for every read below; the rows and the total differ only in
  // the cursor and with_total.
  const query = useCallback(() => {
    const q = new URLSearchParams()
    if (debouncedSearch) q.set('q', debouncedSearch)
    if (sources.length > 0) q.set('sources', sources.join(','))
    if (rules.length > 0) q.set('column_filters', JSON.stringify(rules))
    if (boardUser) {
      q.set('board_user', boardUser)
      if (onBoard !== 'all') q.set('on_board', String(onBoard === 'on'))
    }
    if (sort) {
      q.set('sort', sort.key)
      q.set('dir', sort.dir)
    }
    return q
  }, [debouncedSearch, sources, rules, boardUser, onBoard, sort])

  const list = useConnection<CatalogPosting, CatalogPage>({
    query: query().toString(),
    nodeKey: (row) => row.job_id,
    rememberAs: 'admin-catalog',
    fetchPage: (after, first, signal) => {
      const q = query()
      q.set('first', String(first))
      if (after) q.set('after', after)
      return fetchListJson(`${BASE_PATH}/admin/api/jobs/catalog?${q}`, signal)
    },
  })
  // A refused filter (422) reaches the footer with the API's own sentence.
  const rows = list.nodes
  useEffect(() => {
    if (list.page) setFields(list.page.filter_fields)
  }, [list.page])

  // The exact count is its own read: over the whole catalog it takes over
  // a second, and the rows should not wait for it.
  useEffect(() => {
    const controller = new AbortController()
    const q = query()
    q.set('first', '1')
    q.set('with_total', 'true')
    setTotal(null)
    fetch(`${BASE_PATH}/admin/api/jobs/catalog?${q}`, {
      signal: controller.signal,
    })
      .then((r) => (r.ok ? (r.json() as Promise<CatalogPage>) : null))
      .then((d) => {
        if (!controller.signal.aborted && d) setTotal(d.total_count)
      })
      .catch(() => {})
    return () => controller.abort()
  }, [query, reloadKey])

  const refresh = () => {
    list.refresh()
    setReloadKey((k) => k + 1)
  }

  const userLabel = users.find((u) => String(u.id) === boardUser)?.label
  const clearUser = () => {
    setBoardUser(null)
    setOnBoard('all')
  }

  return (
    <div>
      <PageHeader
        title="All postings"
        count={total !== null ? fmtInt(total) : undefined}
        description="Every posting, checked or not. Pick a person to see what is on their board, and open a posting for why."
        actions={<RefreshButton onClick={refresh} loading={list.refreshing} />}
      />

      <Panel flush>
        {boardUser && (
          <div className="px-4 pt-3">
            <TabRow
              tabs={(
                [
                  ['all', 'All'],
                  ['on', 'On board'],
                  ['off', 'Not on board'],
                ] as const
              ).map(([value, label]) => ({
                label,
                active: onBoard === value,
                onClick: () => setOnBoard(value),
              }))}
            />
          </div>
        )}
        <Toolbar
          search={search}
          onSearch={setSearch}
          placeholder="company, title, url…"
          filterCount={sources.length + Number(boardUser !== null)}
          filters={
            <>
              <MultiMenu
                values={sources}
                onChange={setSources}
                placeholder="All sources"
                label="Sources"
                options={[...new Set([...sourceNames, ...sources])].map(
                  (n) => ({ value: n, label: n }),
                )}
              />
              <Menu
                value={boardUser}
                onChange={(v) => (v === null ? clearUser() : setBoardUser(v))}
                placeholder="No person"
                label="Board of"
                options={users.map((u) => ({
                  value: String(u.id),
                  label: u.label,
                }))}
              />
            </>
          }
        >
          <button
            type="button"
            aria-expanded={showConditions}
            onClick={() => setShowConditions((v) => !v)}
            className="text-xs text-[var(--x-slate)] hover:text-[var(--x-ink)]"
          >
            Conditions{rules.length > 0 ? ` (${rules.length})` : ''}
          </button>
        </Toolbar>
        {showConditions && fields.length > 0 && (
          <div className="border-b border-[var(--x-hair)] px-4 py-3">
            <ColumnFilterEditor
              scope="catalog"
              fields={fields}
              value={rules}
              onApply={setRules}
            />
          </div>
        )}
        <ActiveFilters
          filters={[
            ...sources.map((source) => ({
              key: `source:${source}`,
              label: `Source: ${source}`,
              onRemove: () =>
                setSources((prev) => prev.filter((v) => v !== source)),
            })),
            ...(boardUser
              ? [
                  {
                    key: 'user',
                    label: `Board of: ${userLabel ?? `user ${boardUser}`}`,
                    onRemove: clearUser,
                  },
                ]
              : []),
            ...rules.map((rule, index) => ({
              key: `rule:${index}`,
              label: columnFilterLabel(rule, fields),
              onRemove: () => setRules(rules.filter((_, i) => i !== index)),
            })),
          ]}
        />
        <Ledger minW={980} busy={list.switching}>
          <LedgerHead>
            <Th sortKey="company" sort={sort} onSort={onSort}>
              Job
            </Th>
            <Th sortKey="source" sort={sort} onSort={onSort}>
              Source
            </Th>
            <Th>Location</Th>
            <Th>Status</Th>
            {boardUser && <Th>Board</Th>}
            <Th
              right
              sortKey="date_posted"
              sort={sort}
              onSort={onSort}
              defaultDir="desc"
            >
              Posted
            </Th>
            <Th
              right
              sortKey="added_at"
              sort={sort}
              onSort={onSort}
              defaultDir="desc"
              className="whitespace-nowrap"
            >
              First seen
            </Th>
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {rows.map((row) => (
              <Tr key={row.job_id} onOpen={() => setSelectedUrl(row.url)}>
                <Td>
                  <span className="block text-[var(--x-ink)]">
                    {row.company || 'Unknown company'}
                  </span>
                  <span className="line-clamp-2 text-xs wrap-anywhere text-[var(--x-slate)]">
                    {row.title || row.url}
                  </span>
                </Td>
                <Td muted nowrap>
                  {row.source}
                </Td>
                <Td muted>
                  <span className="line-clamp-2">
                    {row.locations.join(', ')}
                  </span>
                </Td>
                <Td>{status(row)}</Td>
                {boardUser && (
                  <Td>
                    {row.on_board ? (
                      <Tag tone="good">on board</Tag>
                    ) : (
                      <Tag tone="quiet">not on board</Tag>
                    )}
                  </Td>
                )}
                <Td num nowrap muted>
                  {row.date_posted
                    ? `${fmtDay(row.date_posted)} · ${fmtAge(row.date_posted)}`
                    : ''}
                </Td>
                <Td num nowrap muted>
                  {fmtDay(row.added_at)}
                </Td>
                <RowChevron />
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={[
                'wide',
                'text',
                'text',
                'tag',
                ...(boardUser ? (['tag'] as const) : []),
                'short',
                'short',
                'chevron',
              ]}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="postings"
          empty="No postings match."
        />
      </Panel>

      <JobDrawer
        url={selectedUrl}
        onClose={() => setSelectedUrl(null)}
        boardUser={boardUser}
      />
    </div>
  )
}
