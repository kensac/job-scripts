'use client'

import { UserFilter } from './ui/users'
import { ViewBar } from './ui/views'
import { useCallback, useEffect, useState } from 'react'
import { useJsonResource } from './lib/use-json-resource'
import { useDebouncedValue } from './lib/use-debounced-value'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { RowDetailDrawer } from './components/row-detail-drawer'
import { useAdminLive } from './ui/live'
import {
  Btn,
  ConnectionFooter,
  ConnectionRows,
  fetchListJson,
  Hint,
  Ledger,
  LedgerHead,
  LiveBadge,
  LoadState,
  Menu,
  MultiMenu,
  Notice,
  PageHeader,
  Panel,
  RefreshButton,
  RowChevron,
  SortStack,
  statusTone,
  SwitchRow,
  TabRow,
  Tag,
  Td,
  Th,
  Toolbar,
  Tr,
  useConnection,
  type Connection,
  type SortState,
} from './ui/kit'
import { fmtDateTime, fmtDuration, fmtInt, humanize } from './lib/format'
import type { AdminSourceGroup, QueryOptions } from './lib/api'
import type { QueryRow } from './lib/types'
import { BASE_PATH } from '@/lib/base-path'

function parseSourceBundles(payload: unknown): AdminSourceGroup[] {
  const data = payload as { groups?: AdminSourceGroup[] } | null
  if (!Array.isArray(data?.groups)) throw new Error('bad shape')
  return data.groups
}

function parseQueryOptions(payload: unknown): QueryOptions {
  const data = payload as Partial<QueryOptions> | null
  if (
    !Array.isArray(data?.statuses) ||
    !Array.isArray(data.sources) ||
    !Array.isArray(data.check_types) ||
    !Array.isArray(data.contexts)
  )
    throw new Error('bad shape')
  return data as QueryOptions
}

/** `${BASE_PATH}/admin/api/queries`: a connection of responses, and the
 *  capabilities the API echoes beside it by presence. */
interface ResponsesConnection extends Connection<QueryRow> {
  filterable?: string[]
  sorts?: Array<{ key: string; dir: 'asc' | 'desc' }>
  sortable?: string[]
}

export default function ResponsesPage() {
  const [optionsReload, setOptionsReload] = useState(0)
  const { data: options, error: optionsFailed } = useJsonResource(
    `${BASE_PATH}/admin/api/options`,
    parseQueryOptions,
    optionsReload,
  )
  const [bundleReload, setBundleReload] = useState(0)
  const { data: sourceBundles, error: bundlesFailed } = useJsonResource(
    `${BASE_PATH}/admin/api/admin-sources?only=groups`,
    parseSourceBundles,
    bundleReload,
  )
  const [reasonGroups, setReasonGroups] = useState<
    Array<{ key: string; label: string }>
  >([])
  // Dashboard rich links land here pre-filtered (?status=, ?check=).
  // From useSearchParams so server and client first renders agree.
  const initialParams = useSearchParams()
  // Anything filter-like in the link is a deep link: a default view
  // yields to it.
  const [deepLinked] = useState(() =>
    [
      'check',
      'status',
      'sources',
      'reason_group',
      'evidence_missing',
      'prompt_hash',
    ].some((k) => initialParams.has(k)),
  )
  // Board analytics drills in with ?sources=a,b, the same comma-joined shape
  // the source MultiMenu writes back, so a drill link and a hand-picked
  // filter produce identical state. Without this read the filter silently
  // dropped and the page showed every board's rows under a heading claiming
  // one board.
  const [sources, setSources] = useState<string[]>(
    initialParams?.get('sources')?.split(',').filter(Boolean) ?? [],
  )
  const [checkType, setCheckType] = useState<string | null>(
    initialParams?.get('check') ?? null,
  )
  const [status, setStatus] = useState<string | null>(
    initialParams?.get('status') ?? null,
  )
  // Drill-through from filter insight: a rejection-reason group, and the
  // cross-cutting "decided on absent data" cut. These arrive by link rather
  // than from the toolbar, so they are shown as a clearable banner instead
  // of a control the user would otherwise have no way to discover.
  const [promptHash, setPromptHash] = useState<string | null>(
    initialParams?.get('prompt_hash') ?? null,
  )
  const [reasonGroup, setReasonGroup] = useState<string | null>(
    initialParams?.get('reason_group') ?? null,
  )
  const [evidenceMissing, setEvidenceMissing] = useState(
    initialParams?.get('evidence_missing') === 'true',
  )
  const [config, setConfig] = useState<string | null>(null)
  // User scoping (job-scripts #362): a user's rows are the custom verdicts
  // their filters produced. Rendered by presence of "user" in filterable.
  const [user, setUser] = useState<string[]>([])
  const [filterable, setFilterable] = useState<string[] | null>(null)
  const [search, setSearch] = useState('')
  // Deep search also trigram-matches the scraped page content server-side.
  const [deep, setDeep] = useState(false)
  const debouncedSearch = useDebouncedValue(search, 300)
  // Server-side sort: the API orders the whole result set, not the slice.
  // A STACK, like the jobs page: a header click replaces it with that one
  // key, the SortStack control (rendered once a response echoes `sorts`)
  // builds priority orders, and the request joins them as comma lists.
  const [sorts, setSorts] = useState<SortState[]>([])
  const sort = sorts[0] ?? null
  const [multiSortKeys, setMultiSortKeys] = useState<string[] | null>(null)
  // Drawer state lives in the URL (?id=) so deep links and browser back
  // work; pushing/clearing the param opens/closes it.
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = initialParams
  const rawId = searchParams.get('id')
  const selectedId =
    rawId !== null && /^\d+$/.test(rawId) ? Number(rawId) : null
  const setSelectedId = useCallback(
    (id: number | null) => {
      // Merge, never rebuild: opening or closing a row must not throw
      // away the filter params that produced the view, or a refresh or
      // shared link loses the drill-down.
      const p = new URLSearchParams(searchParams.toString())
      if (id === null) p.delete('id')
      else p.set('id', String(id))
      router.push(`${pathname}${p.size ? `?${p}` : ''}`, { scroll: false })
    },
    [router, pathname, searchParams],
  )

  // Every input but the cursor: a change starts the list again from its
  // first page, under the new order.
  const query = JSON.stringify([
    user,
    checkType,
    status,
    config,
    promptHash,
    reasonGroup,
    evidenceMissing,
    sources,
    debouncedSearch,
    deep && debouncedSearch !== '',
    sorts,
  ])
  const list = useConnection<QueryRow, ResponsesConnection>({
    query,
    rememberAs: 'admin-responses',
    nodeKey: (row) => row.id,
    fetchPage: (after, first, signal) => {
      const params = new URLSearchParams({ first: String(first) })
      if (after) params.set('after', after)
      if (checkType) params.set('check_type', checkType)
      if (status) params.set('status', status)
      if (config) params.set('config', config)
      if (sources.length > 0) params.set('sources', sources.join(','))
      if (user.length > 0) params.set('user', user.join(','))
      if (debouncedSearch) params.set('q', debouncedSearch)
      if (debouncedSearch && deep) params.set('deep', 'true')
      if (promptHash) params.set('prompt_hash', promptHash)
      if (reasonGroup) params.set('reason_group', reasonGroup)
      if (evidenceMissing) params.set('evidence_missing', 'true')
      if (sorts.length > 0) {
        params.set('sort', sorts.map((x) => x.key).join(','))
        params.set('dir', sorts.map((x) => x.dir).join(','))
      }
      return fetchListJson(`${BASE_PATH}/admin/api/queries?${params}`, signal)
    },
  })
  const rows = list.nodes
  const total = list.total
  const refresh = list.refresh

  // The capability echoes stay once seen, so the filter and the sort
  // stack do not blink out while the next query's first page loads.
  useEffect(() => {
    const page = list.page
    if (!page) return
    if (Array.isArray(page.filterable)) setFilterable(page.filterable)
    if (page.sorts !== undefined) setMultiSortKeys(page.sortable ?? [])
  }, [list.page])

  const onSort = useCallback(
    (s: SortState | null) => setSorts(s ? [s] : []),
    [],
  )
  const onSorts = useCallback((next: SortState[]) => setSorts(next), [])

  // Worker activity streams in; refetch (debounced) instead of polling.
  // With later pages loaded `liveRefresh` leaves the rows alone; the
  // Refresh button still works.
  const { live } = useAdminLive(() => list.liveRefresh())

  useEffect(() => {
    // The reason taxonomy's own labels, for the drill-link tag: a link
    // carries only the key, and three of the nine keys humanise to
    // something wrong (a bare "Seniority" reads as over-seniority for a
    // group that is mostly new-grad mismatches). One definition, served;
    // the hand-corrected copy this replaces is gone.
    fetch(`${BASE_PATH}/admin/api/filter-insight/groups`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d: { groups?: Array<{ key: string; label: string }> }) =>
        setReasonGroups(Array.isArray(d.groups) ? d.groups : []),
      )
      .catch(() => {})
  }, [])

  return (
    <div>
      <PageHeader
        title="Responses"
        count={total !== null ? `${fmtInt(total)}` : undefined}
        description="Every response, newest first; drill in for full detail."
        actions={
          <>
            <LiveBadge live={live} />
            <RefreshButton onClick={refresh} loading={list.refreshing} />
          </>
        }
      />

      {optionsFailed && (
        <div className="mb-3 space-y-2" role="alert">
          <LoadState state="error" noun="filter options" />
          <Btn variant="outline" onClick={() => setOptionsReload((k) => k + 1)}>
            Retry filter options
          </Btn>
        </div>
      )}
      {bundlesFailed && (
        <div className="mb-3 space-y-2" role="alert">
          <LoadState state="error" noun="source bundles" />
          <Btn variant="outline" onClick={() => setBundleReload((k) => k + 1)}>
            Retry source bundles
          </Btn>
        </div>
      )}

      {/* A filter that arrived by link, not from the toolbar, so it says so
          and offers its own way out. Without this the list silently shows a
          subset and the toolbar gives no hint why. */}
      {(reasonGroup || evidenceMissing || promptHash) && (
        <Notice tone="quiet" className="mb-3 gap-x-2 gap-y-1">
          <span className="text-[var(--x-slate)]">
            Showing rejections the model explained as
          </span>
          {reasonGroup && (
            <Tag tone="neutral">
              {reasonGroups.find((g) => g.key === reasonGroup)?.label ??
                humanize(reasonGroup)}
            </Tag>
          )}
          {evidenceMissing && <Tag tone="neutral">decided on absent data</Tag>}
          {promptHash && (
            <span className="text-[var(--x-slate)]">
              under prompt version{' '}
              <span className="font-mono text-xs text-[var(--x-ash)]">
                {promptHash.slice(0, 12)}
              </span>
            </span>
          )}
          <Btn
            variant="ghost"
            className="ml-auto"
            onClick={() => {
              setReasonGroup(null)
              setEvidenceMissing(false)
              setPromptHash(null)
            }}
          >
            Clear
          </Btn>
        </Notice>
      )}

      <Panel flush>
        <div className="px-4 pt-3">
          <TabRow
            tabs={[
              {
                label: 'All',
                active: status === null,
                onClick: () => setStatus(null),
              },
              ...(options?.statuses ?? []).map((st) => ({
                label: humanize(st),
                active: status === st,
                onClick: () => setStatus(status === st ? null : st),
              })),
            ]}
          />
        </div>
        <Toolbar
          search={search}
          onSearch={setSearch}
          placeholder="Search reason, company, url…"
        >
          <SwitchRow
            checked={deep}
            onChange={setDeep}
            label="Search page content"
            className="whitespace-nowrap"
          />
          <MultiMenu
            values={sources}
            onChange={setSources}
            placeholder="All sources"
            label="Sources"
            options={(options?.sources ?? []).map((v) => ({
              value: v,
              label: v,
            }))}
            presets={(sourceBundles ?? []).map((b) => ({
              label: b.name,
              values: b.members,
            }))}
          />
          <Menu
            value={checkType}
            onChange={setCheckType}
            placeholder="All checks"
            label="Check type"
            options={(options?.check_types ?? []).map((v) => ({
              value: v,
              label: v,
            }))}
          />
          <Menu
            value={config}
            onChange={setConfig}
            placeholder="All pipelines"
            label="Pipeline"
            options={(options?.contexts ?? []).map((v) => ({
              value: v,
              label: v,
            }))}
          />
          <UserFilter
            filterable={filterable}
            values={user}
            onChange={setUser}
          />
          {multiSortKeys !== null && multiSortKeys.length > 0 && (
            <SortStack
              value={sorts}
              onChange={onSorts}
              options={multiSortKeys.map((k) => ({
                value: k,
                label: humanize(k),
              }))}
            />
          )}
        </Toolbar>
        <ViewBar
          surface="admin-responses"
          current={{
            check: checkType ?? '',
            status: status ?? '',
            config: config ?? '',
            user: user.join(','),
            q: search,
            sort: sorts.map((x) => x.key).join(','),
            dir: sorts.map((x) => x.dir).join(','),
          }}
          pristine={!deepLinked}
          onApply={(p) => {
            const keys = (p.sort ?? '')
              .split(',')
              .map((x) => x.trim())
              .filter(Boolean)
            const dirs = (p.dir ?? '').split(',').map((x) => x.trim())
            onSorts(
              keys.map((key, i) => ({
                key,
                dir: dirs[i] === 'asc' ? ('asc' as const) : ('desc' as const),
              })),
            )
            setCheckType(p.check || null)
            setStatus(p.status || null)
            setConfig(p.config || null)
            setUser(
              (p.user ?? '')
                .split(',')
                .map((x) => x.trim())
                .filter(Boolean),
            )
            setSearch(p.q ?? '')
          }}
        />
        <Ledger minW={900} busy={list.switching}>
          <LedgerHead>
            <Th
              sortKey="created_at"
              sort={sort}
              onSort={onSort}
              defaultDir="desc"
            >
              When
            </Th>
            <Th>Decision</Th>
            <Th>Job</Th>
            <Th>Reason</Th>
            <Th>Worker</Th>
            <Th
              right
              sortKey="total_tokens"
              sort={sort}
              onSort={onSort}
              defaultDir="desc"
            >
              Tokens
            </Th>
            <Th
              right
              sortKey="duration_ms"
              sort={sort}
              onSort={onSort}
              defaultDir="desc"
            >
              Time
            </Th>
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {rows.map((row: QueryRow) => (
              <Tr
                key={row.id}
                onOpen={() => setSelectedId(row.id)}
                label={`Open response ${row.id}`}
              >
                <Td className="text-xs whitespace-nowrap text-[var(--x-slate)] tabular-nums">
                  {fmtDateTime(row.created_at)}
                </Td>
                <Td className="">
                  <span className="flex items-center gap-1.5">
                    <Tag tone={statusTone(row.status)}>{row.status}</Tag>
                    <span className="text-xs text-[var(--x-ash)]">
                      {row.check_type}
                    </span>
                  </span>
                </Td>
                <Td>
                  {row.company || row.job_title ? (
                    <>
                      <div className="truncate text-[var(--x-ink)]">
                        {row.company || ''}
                      </div>
                      <Hint text={row.job_title || ''}>
                        <span className="block truncate text-xs text-[var(--x-slate)]">
                          {row.job_title || ''}
                        </span>
                      </Hint>
                    </>
                  ) : (
                    // Content-cache rows carry no company/title; one muted
                    // line beats a stack of em dashes. The tooltip carries
                    // the full URL, more than the hostname shown.
                    <Hint text={row.url || ''}>
                      <span className="block truncate text-xs text-[var(--x-ash)]">
                        {row.url
                          ? (row.url.match(/\/\/([^/]+)/)?.[1] ??
                            'content fetch')
                          : 'content fetch'}
                      </span>
                    </Hint>
                  )}
                </Td>
                <Td className="min-w-[16rem] text-[var(--x-slate)]">
                  <Hint text={row.reason || ''}>
                    <span className="line-clamp-2">{row.reason || ''}</span>
                  </Hint>
                </Td>
                <Td className="font-mono text-xs whitespace-nowrap text-[var(--x-ash)]">
                  {row.worker ?? ''}
                </Td>
                <Td className="text-right whitespace-nowrap tabular-nums">
                  {fmtInt(row.total_tokens)}
                </Td>
                <Td className="text-right whitespace-nowrap text-[var(--x-slate)] tabular-nums">
                  {fmtDuration(row.duration_ms)}
                </Td>
                <RowChevron />
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={[
                'check',
                'short',
                'tag',
                'wide',
                'wide',
                'short',
                'num',
                'num',
                'chevron',
              ]}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="responses"
          empty={
            checkType === null &&
            status === null &&
            config === null &&
            sources.length === 0 &&
            reasonGroup === null &&
            promptHash === null &&
            !evidenceMissing &&
            !debouncedSearch
              ? 'No responses recorded yet.'
              : 'No responses match these filters.'
          }
        />
      </Panel>

      <RowDetailDrawer
        id={selectedId}
        onClose={() => setSelectedId(null)}
        onChanged={refresh}
      />
    </div>
  )
}
