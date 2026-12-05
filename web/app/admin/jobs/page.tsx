'use client'

import { ViewBar } from '../ui/views'
import { useCallback, useEffect, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { useDebouncedValue } from '../lib/use-debounced-value'
import { useAdminLive } from '../ui/live'
import {
  ActiveFilters,
  Btn,
  ConnectionFooter,
  ConnectionRows,
  fetchListJson,
  Ledger,
  LedgerHead,
  LiveBadge,
  Menu,
  MultiMenu,
  Notice,
  PageHeader,
  Panel,
  RefreshButton,
  RowChevron,
  SortStack,
  statusTone,
  TabRow,
  Tag,
  Td,
  Th,
  Toolbar,
  Tr,
  useConnection,
  type Connection,
  type SortState,
} from '../ui/kit'
import { JobDrawer } from '../components/job-drawer'
import { fmtDateTime, fmtInt, humanize } from '../lib/format'
import type { QueryOptions } from '../lib/api'
import type { JobSummary } from '../lib/types'
import { BASE_PATH } from '@/lib/base-path'

/** The checked-postings connection, with the sorts the API echoes. */
type CheckedConnection = Connection<JobSummary> & {
  sorts?: SortState[]
  sortable?: string[]
}

export default function JobsPage() {
  const initialParams = useSearchParams()
  const [options, setOptions] = useState<QueryOptions | null>(null)
  const [verdict, setVerdict] = useState<string | null>(() =>
    initialParams.get('verdict'),
  )
  const [config, setConfig] = useState<string | null>(() =>
    initialParams.get('config'),
  )
  // The endpoint takes a comma list of source names; there was no source
  // filter at all on a list that is mostly per-source.
  const [sources, setSources] = useState<string[]>(() =>
    (initialParams.get('sources') ?? initialParams.get('source') ?? '')
      .split(',')
      .map((value) => value.trim())
      .filter(Boolean),
  )
  const [sourceNames, setSourceNames] = useState<string[]>([])
  const [optionErrors, setOptionErrors] = useState<string[]>([])
  const [optionsReload, setOptionsReload] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setOptionErrors([])
    const load = async (url: string) => {
      const response = await fetch(url, {
        cache: 'no-store',
        signal: controller.signal,
      })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      return response.json()
    }
    void Promise.allSettled([
      load(`${BASE_PATH}/admin/api/admin-sources?only=names`).then((data) => {
        if (!Array.isArray(data?.names))
          throw new Error('Invalid source options')
        if (!controller.signal.aborted) setSourceNames(data.names)
      }),
      load(`${BASE_PATH}/admin/api/options`).then((data) => {
        if (!Array.isArray(data?.contexts))
          throw new Error('Invalid pipeline options')
        if (!controller.signal.aborted) setOptions(data)
      }),
    ]).then((results) => {
      if (!controller.signal.aborted)
        setOptionErrors(
          results.flatMap((result, index) =>
            result.status === 'rejected'
              ? [index === 0 ? 'sources' : 'pipelines']
              : [],
          ),
        )
    })
    return () => controller.abort()
  }, [optionsReload])
  // Companies drill in with ?q=<name>; without this read the filter is
  // dropped and the page shows every posting under a heading naming one
  // company.
  // From useSearchParams so server and client first renders agree.
  const [search, setSearch] = useState(() => initialParams.get('q') ?? '')
  const [deepLinked] = useState(() =>
    ['q', 'verdict', 'config', 'source', 'sources', 'sort', 'dir'].some((k) =>
      initialParams.has(k),
    ),
  )
  const debouncedSearch = useDebouncedValue(search, 300)
  // Drawer state lives in the URL (?job=) so deep links and back work.
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = initialParams
  const selectedUrl = searchParams.get('job')
  const setSelectedUrl = useCallback(
    (url: string | null) => {
      // Merge, never rebuild: opening or closing the drawer must not
      // throw away the filter params that produced the view.
      const p = new URLSearchParams(searchParams.toString())
      if (url === null) p.delete('job')
      else p.set('job', url)
      router.push(`${pathname}${p.size ? `?${p}` : ''}`, { scroll: false })
    },
    [router, pathname, searchParams],
  )
  // Server-side sort: /admin/jobs aggregates ~19k urls, so sorting the
  // loaded page client-side would look like a global order while being
  // page-local. The API honours sort=/dir= and echoes sortable. State is
  // a STACK: a header click replaces it with that one key (the newest
  // gesture decides), the SortStack control builds priority orders, and
  // the control renders only once a response has echoed `sorts` (the
  // multi-sort capability probe).
  const [sorts, setSorts] = useState<SortState[]>(() => {
    const directions = (initialParams.get('dir') ?? '').split(',')
    return (initialParams.get('sort') ?? '')
      .split(',')
      .map((key) => key.trim())
      .filter(Boolean)
      .map((key, index) => ({
        key,
        dir: directions[index]?.trim() === 'asc' ? 'asc' : 'desc',
      }))
  })
  const sort = sorts[0] ?? null
  const setSort = useCallback(
    (s: SortState | null) => setSorts(s ? [s] : []),
    [],
  )
  const list = useConnection<JobSummary, CheckedConnection>({
    query: JSON.stringify([verdict, config, sources, debouncedSearch, sorts]),
    nodeKey: (job) => job.url,
    rememberAs: 'admin-checked-postings',
    fetchPage: (after, first, signal) => {
      const params = new URLSearchParams({ first: String(first) })
      if (after) params.set('after', after)
      if (verdict) params.set('verdict', verdict)
      if (config) params.set('config', config)
      if (sources.length > 0) params.set('sources', sources.join(','))
      if (debouncedSearch) params.set('q', debouncedSearch)
      if (sorts.length > 0) {
        params.set('sort', sorts.map((x) => x.key).join(','))
        params.set('dir', sorts.map((x) => x.dir).join(','))
      }
      return fetchListJson(`${BASE_PATH}/admin/api/jobs?${params}`, signal)
    },
  })
  const rows = list.nodes
  // The multi-sort control renders only once a response has echoed
  // `sorts` (the capability probe).
  const multiSortKeys =
    list.page?.sorts !== undefined ? (list.page.sortable ?? []) : null

  // A live tick refreshes the first page only: with later pages loaded it
  // would pull the rows out from under the reader.
  const { live } = useAdminLive(list.liveRefresh, { debounceMs: 5000 })

  return (
    <div>
      <PageHeader
        title="Checked postings"
        count={list.total !== null ? fmtInt(list.total) : undefined}
        description="Postings an AI check has looked at, one row each; open one for every check and why."
        actions={
          <>
            <LiveBadge live={live} />
            <RefreshButton onClick={list.refresh} loading={list.refreshing} />
          </>
        }
      />

      <Panel flush>
        <div className="px-4 pt-3">
          <TabRow
            tabs={[
              {
                label: 'All',
                active: verdict === null,
                onClick: () => setVerdict(null),
              },
              {
                label: 'Passed',
                active: verdict === 'passed',
                onClick: () =>
                  setVerdict(verdict === 'passed' ? null : 'passed'),
              },
              {
                label: 'Rejected',
                active: verdict === 'rejected',
                onClick: () =>
                  setVerdict(verdict === 'rejected' ? null : 'rejected'),
              },
            ]}
          />
        </div>
        <Toolbar
          search={search}
          onSearch={setSearch}
          placeholder="url, company, title…"
          filterCount={Number(Boolean(config)) + sources.length}
          filters={
            <>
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
              {(sourceNames.length > 0 || sources.length > 0) && (
                <MultiMenu
                  values={sources}
                  onChange={setSources}
                  placeholder="All sources"
                  label="Sources"
                  options={[...new Set([...sourceNames, ...sources])].map(
                    (n) => ({ value: n, label: n }),
                  )}
                />
              )}
            </>
          }
        >
          {multiSortKeys !== null && multiSortKeys.length > 0 && (
            <SortStack
              value={sorts}
              onChange={setSorts}
              options={multiSortKeys.map((k) => ({
                value: k,
                label: humanize(k),
              }))}
            />
          )}
        </Toolbar>
        {optionErrors.length > 0 && (
          <Notice
            tone="warn"
            actions={
              <Btn onClick={() => setOptionsReload((value) => value + 1)}>
                Retry filters
              </Btn>
            }
          >
            Could not load {optionErrors.join(' and ')}. Existing filters are
            unchanged.
          </Notice>
        )}
        <ActiveFilters
          filters={[
            ...(config
              ? [
                  {
                    key: 'pipeline',
                    label: `Pipeline: ${config}`,
                    onRemove: () => setConfig(null),
                  },
                ]
              : []),
            ...sources.map((source) => ({
              key: `source:${source}`,
              label: `Source: ${source}`,
              onRemove: () =>
                setSources((previous) =>
                  previous.filter((value) => value !== source),
                ),
            })),
            ...(verdict
              ? [
                  {
                    key: 'verdict',
                    label: `Verdict: ${humanize(verdict)}`,
                    onRemove: () => setVerdict(null),
                  },
                ]
              : []),
            ...(search
              ? [
                  {
                    key: 'search',
                    label: `Search: ${search}`,
                    onRemove: () => setSearch(''),
                  },
                ]
              : []),
          ]}
        />
        <ViewBar
          surface="admin-jobs"
          current={{
            verdict: verdict ?? '',
            config: config ?? '',
            sources: sources.join(','),
            q: search,
            sort: sorts.map((x) => x.key).join(','),
            dir: sorts.map((x) => x.dir).join(','),
          }}
          pristine={!deepLinked}
          builtins={[
            { label: 'Passed', params: { verdict: 'passed' } },
            { label: 'Rejected', params: { verdict: 'rejected' } },
          ]}
          onApply={(p) => {
            const keys = (p.sort ?? '')
              .split(',')
              .map((x) => x.trim())
              .filter(Boolean)
            const dirs = (p.dir ?? '').split(',').map((x) => x.trim())
            setSorts(
              keys.map((key, i) => ({
                key,
                dir: dirs[i] === 'asc' ? 'asc' : 'desc',
              })),
            )
            setVerdict(p.verdict || null)
            setConfig(p.config || null)
            setSources(
              (p.sources ?? '')
                .split(',')
                .map((x) => x.trim())
                .filter(Boolean),
            )
            setSearch(p.q ?? '')
          }}
        />
        <Ledger minW={820} busy={list.switching}>
          <LedgerHead>
            <Th>Verdict</Th>
            <Th sortKey="company" sort={sort} onSort={setSort}>
              Job
            </Th>
            <Th sortKey="failed" sort={sort} onSort={setSort} defaultDir="desc">
              Checks
            </Th>
            <Th
              right
              sortKey="total_tokens"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Tokens
            </Th>
            <Th
              right
              sortKey="last_seen"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Last activity
            </Th>
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {rows.map((job: JobSummary) => (
              <Tr
                key={job.url}
                label={job.job_title || job.company || job.url}
                onOpen={() => setSelectedUrl(job.url)}
              >
                <Td onClick={(e) => e.stopPropagation()}>
                  {/* Tag onClick IS the acting-chip form: it renders the
                      button and the dotted underline that says so. The
                      raw wrapper looked inert and kept its meaning in a
                      title attribute. */}
                  <Tag
                    tone={statusTone(job.verdict)}
                    onClick={() =>
                      setVerdict(job.verdict === verdict ? null : job.verdict)
                    }
                  >
                    {job.verdict}
                  </Tag>
                </Td>
                {/* The catalog's cell: the company, then the title (or the
                    url when there is none) wrapped to two lines, so a long
                    url never pushes the columns past the panel. */}
                <Td>
                  <span className="block text-[var(--x-ink)]">
                    {job.company || 'Unknown company'}
                  </span>
                  <span className="line-clamp-2 text-xs wrap-anywhere text-[var(--x-slate)]">
                    {job.job_title || job.url}
                  </span>
                </Td>
                <Td>
                  <span className="flex items-center gap-1.5">
                    <Tag tone="quiet">{job.checks}</Tag>
                    {job.rejected > 0 && (
                      <Tag tone="danger">{job.rejected} rej</Tag>
                    )}
                    {job.failed > 0 && (
                      <Tag tone="danger">{job.failed} fail</Tag>
                    )}
                  </span>
                </Td>
                <Td num>{job.total_tokens ? fmtInt(job.total_tokens) : ''}</Td>
                <Td num nowrap muted>
                  {fmtDateTime(job.last_seen)}
                </Td>
                <RowChevron />
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={['tag', 'wide', 'tag', 'num', 'short', 'chevron']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="checked postings"
          empty="No checked postings match."
        />
      </Panel>

      <JobDrawer
        url={selectedUrl}
        onClose={() => setSelectedUrl(null)}
        boardUser={null}
      />
    </div>
  )
}
