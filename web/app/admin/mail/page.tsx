'use client'

import { UserFilter } from '../ui/users'
import { ViewBar } from '../ui/views'
import { useCallback, useEffect, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import {
  SortStack,
  Drawer,
  Ledger,
  LedgerHead,
  Menu,
  SetFilter,
  PageHeader,
  Panel,
  quietLink,
  RefreshButton,
  RowChevron,
  TabRow,
  Tag,
  Td,
  Th,
  Toolbar,
  Tr,
  type SortState,
  ConnectionFooter,
  ConnectionRows,
  fetchListJson,
  useConnection,
} from '../ui/kit'
import { MailDetailView } from '../components/mail-detail'
import { useDebouncedValue } from '../lib/use-debounced-value'
import { fmtDateTime, fmtInt, humanize } from '../lib/format'
import type { MailListResult, MailRow } from '../lib/api'
import type { Connection } from '../lib/connection'
import { MESSAGE_KINDS_FALLBACK } from '@/lib/jobs/tracker/kinds'
import { BASE_PATH } from '@/lib/base-path'

/** What the mail route answers: a connection, with the list's envelope. */
type MailConnection = Connection<MailRow> &
  Pick<MailListResult, 'filters' | 'filterable' | 'sorts' | 'sortable'>

/** Values that mean "nothing ran against this message", however the API
 *  chose to say it. Absence and a synthesized label are the same state. */
const NO_ATTEMPT_METHODS = new Set<string | null>([
  'never attempted',
  'never_attempted',
  'not attempted',
  'not_attempted',
])

/**
 * What the mail pipeline decided, and why.
 *
 * The corpus is 67,000 messages and mostly not about jobs, so filtering is
 * the primary interaction rather than scrolling. Unmatched is a tab rather
 * than a menu option, because it is the first cut to take when matching is
 * wrong and would be buried as one value inside a dropdown.
 *
 * Unmatched is THREE states, not one, and the column keeps them apart.
 * `not_an_application` is the matcher refusing correctly, because a
 * recruiter approach belongs to no application; a method with no
 * application is it running and not finding a home; neither is no recorded
 * attempt at all. Reporting the first as "none found" would render a right
 * answer as a failure, and the third would claim an attempt nobody made.
 * All three look identical in the data and point in different directions.
 */
export default function MailPage() {
  // useSearchParams (not window.location in an initializer): the server
  // render sees the same values as the client's first render, so a deep
  // link no longer hydrates mismatched.
  const initial = useSearchParams()
  // The served vocabulary, with the local copy only as the fallback.
  const [kinds, setKinds] = useState<readonly string[]>(MESSAGE_KINDS_FALLBACK)
  useEffect(() => {
    fetch(`${BASE_PATH}/admin/api/message-kinds`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (Array.isArray(d?.kinds) && d.kinds.length > 0) setKinds(d.kinds)
      })
      .catch(() => {})
  }, [])

  // Mail analytics drills in with ?kind=&method=&prefilter=&matched=&q=.
  // Without reading them the link resolves and the filter is silently
  // dropped, which shows the whole corpus under a heading naming one slice:
  // the failure that looks most like success.
  const initialBool = (v: string | null) =>
    v === 'true' ? true : v === 'false' ? false : null
  // Sets (comma lists once the API has echoed `filters`); a drill link
  // carries one value, which is a set of one.
  const asSet = (v: string | null) =>
    (v ?? '')
      .split(',')
      .map((x) => x.trim())
      .filter(Boolean)
  const [kind, setKind] = useState<string[]>(
    asSet(initial?.get('kind') ?? null),
  )
  const [user, setUser] = useState<string[]>(
    asSet(initial?.get('user') ?? null),
  )
  const [matched, setMatched] = useState<boolean | null>(
    initialBool(initial?.get('matched') ?? null),
  )
  const [prefilter, setPrefilter] = useState<boolean | null>(
    initialBool(initial?.get('prefilter') ?? null),
  )
  const [method, setMethod] = useState<string[]>(
    asSet(initial?.get('method') ?? null),
  )
  // Opens on job-related mail. Most of what arrives is not about a job
  // (58,585 of 69,742 messages on production, 2026-11-29), and the list
  // opened on that noise. A link that names any filter lands as it says.
  const [jobRelated, setJobRelated] = useState<boolean | null>(() =>
    initial?.has('job_related')
      ? initialBool(initial.get('job_related'))
      : ['kind', 'user', 'matched', 'prefilter', 'method', 'q'].some(
            (k) => initial?.has(k) ?? false,
          )
        ? null
        : true,
  )
  const [search, setSearch] = useState(initial?.get('q') ?? '')
  const [deepLinked] = useState(() =>
    ['kind', 'user', 'matched', 'prefilter', 'method', 'job_related', 'q'].some(
      (k) => initial?.has(k) ?? false,
    ),
  )
  const debouncedSearch = useDebouncedValue(search, 300)
  // A STACK (see the jobs page): a header click replaces it with one key,
  // the SortStack control (rendered once a response echoes `sorts`)
  // builds priority orders, the request joins them as comma lists.
  const [sorts, setSorts] = useState<SortState[]>([
    { key: 'sent_at', dir: 'desc' },
  ])
  const sort = sorts[0] ?? null

  const router = useRouter()
  const pathname = usePathname()
  const searchParams = initial
  const rawId = searchParams.get('id')
  const selectedId = rawId && /^\d+$/.test(rawId) ? Number(rawId) : null
  const setSelectedId = useCallback(
    (id: number | null) => {
      // Merge, never rebuild: opening or closing a message must not
      // throw away the filter params that produced the view.
      const p = new URLSearchParams(searchParams.toString())
      if (id === null) p.delete('id')
      else p.set('id', String(id))
      router.push(`${pathname}${p.size ? `?${p}` : ''}`, { scroll: false })
    },
    [router, pathname, searchParams],
  )

  const list = useConnection<MailRow, MailConnection>({
    query: JSON.stringify([
      kind,
      matched,
      prefilter,
      method,
      user,
      jobRelated,
      debouncedSearch,
      sorts,
    ]),
    nodeKey: (r) => r.id,
    rememberAs: 'admin-mail',
    fetchPage: (after, first, signal) => {
      const p = new URLSearchParams({ first: String(first) })
      if (after) p.set('after', after)
      if (kind.length > 0) p.set('kind', kind.join(','))
      if (matched !== null) p.set('matched', String(matched))
      if (prefilter !== null) p.set('prefilter', String(prefilter))
      if (method.length > 0) p.set('method', method.join(','))
      if (user.length > 0) p.set('user', user.join(','))
      if (jobRelated !== null) p.set('job_related', String(jobRelated))
      if (debouncedSearch) p.set('q', debouncedSearch)
      if (sorts.length > 0) {
        p.set('sort', sorts.map((x) => x.key).join(','))
        p.set('dir', sorts.map((x) => x.dir).join(','))
      }
      return fetchListJson(`${BASE_PATH}/admin/api/mail?${p}`, signal)
    },
  })
  const rows = list.nodes
  const refresh = list.refresh
  // The envelope's echoes, by presence: `filters` says the list filters
  // take comma lists, `sorts` that the sort stack is served.
  const listFilters = list.page?.filters !== undefined
  const filterable = list.page?.filterable ?? null
  const multiSortKeys =
    list.page?.sorts !== undefined ? (list.page.sortable ?? []) : null

  // Sorting is server-side; a new order is a new query, so the list starts
  // again from the first page.
  const onSort = useCallback((s: SortState | null) => {
    setSorts(s ? [s] : [])
  }, [])
  const onSorts = useCallback((next: SortState[]) => setSorts(next), [])

  return (
    <div>
      <PageHeader
        title="Mail"
        // A count beside the title while the body says the load failed
        // asserts a number we do not have. The sweep caught "Mail 63,598"
        // sitting above "Could not load mail".
        count={list.total !== null ? fmtInt(list.total) : undefined}
        description="What the mail pipeline received, how it classified each message, and which application it attached it to."
        actions={<RefreshButton onClick={refresh} loading={list.refreshing} />}
      />

      {method.length > 0 && (
        /* The inbound method filter has no control of its own, so without
           this the list would simply show fewer rows with nothing saying
           why. */
        <p className="mb-2 text-xs text-[var(--x-slate)]">
          Filtered to{' '}
          {method.map((m) => humanize(m).toLowerCase()).join(' or ')} matches.{' '}
          <button
            type="button"
            className={quietLink}
            onClick={() => {
              setMethod([])
            }}
          >
            Clear
          </button>
        </p>
      )}

      <Panel flush>
        <div className="px-4 pt-3">
          <TabRow
            tabs={[
              {
                label: 'All',
                active: matched === null,
                onClick: () => {
                  setMatched(null)
                },
              },
              {
                label: 'Unmatched',
                active: matched === false,
                onClick: () => {
                  setMatched(matched === false ? null : false)
                },
              },
              {
                label: 'Matched',
                active: matched === true,
                onClick: () => {
                  setMatched(matched === true ? null : true)
                },
              },
            ]}
          />
        </div>
        <Toolbar
          search={search}
          onSearch={(v) => {
            setSearch(v)
          }}
          placeholder="Search subject, sender…"
        >
          <SetFilter
            multi={listFilters}
            values={kind}
            onChange={(v) => {
              setKind(v)
            }}
            placeholder="All kinds"
            label="Kinds"
            options={kinds.map((k) => ({ value: k, label: humanize(k) }))}
          />
          <Menu
            value={jobRelated === null ? null : String(jobRelated)}
            onChange={(v) => {
              setJobRelated(v === null ? null : v === 'true')
            }}
            placeholder="All mail"
            label="Relevance"
            options={[
              { value: 'true', label: 'Job-related' },
              // The API's false includes messages nothing has classified.
              { value: 'false', label: 'Not job-related or unclassified' },
            ]}
          />
          <Menu
            value={prefilter === null ? null : String(prefilter)}
            onChange={(v) => {
              setPrefilter(v === null ? null : v === 'true')
            }}
            placeholder="Any prefilter"
            label="Prefilter"
            options={[
              { value: 'true', label: 'Prefilter hit' },
              { value: 'false', label: 'No prefilter hit' },
            ]}
          />
          <UserFilter
            filterable={filterable}
            values={user}
            onChange={(v) => {
              setUser(v)
            }}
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
          surface="admin-mail"
          current={{
            kind: kind.join(','),
            matched: matched === null ? '' : String(matched),
            prefilter: prefilter === null ? '' : String(prefilter),
            method: method.join(','),
            job_related: jobRelated === null ? '' : String(jobRelated),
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
            const list = (v: string | undefined) =>
              (v ?? '')
                .split(',')
                .map((x) => x.trim())
                .filter(Boolean)
            const tri = (v: string | undefined) =>
              v === 'true' ? true : v === 'false' ? false : null
            setKind(list(p.kind))
            setMatched(tri(p.matched))
            setPrefilter(tri(p.prefilter))
            setMethod(list(p.method))
            setJobRelated(tri(p.job_related))
            setUser(list(p.user))
            setSearch(p.q ?? '')
          }}
        />

        <Ledger minW={900} busy={list.switching}>
          <LedgerHead>
            <Th sortKey="sent_at" sort={sort} onSort={onSort} defaultDir="desc">
              Sent
            </Th>
            <Th>From</Th>
            <Th>Subject</Th>
            <Th>Classified</Th>
            <Th className="whitespace-nowrap">Matched to</Th>
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {rows.map((r) => (
              <Tr key={r.id} onOpen={() => setSelectedId(r.id)}>
                <Td nowrap className="py-2 tabular-nums">
                  {fmtDateTime(r.sent_at)}
                </Td>
                <Td className="py-2 wrap-anywhere text-[var(--x-slate)]">
                  {r.from_email}
                </Td>
                <Td className="py-2">
                  <span className="line-clamp-2 text-[var(--x-ink)]">
                    {r.subject}
                  </span>
                </Td>
                <Td className="py-2">
                  {r.kind && <Tag tone="neutral">{humanize(r.kind)}</Tag>}
                </Td>
                <Td className="py-2">
                  {
                    r.application_id ? (
                      <span className="line-clamp-2">
                        {[r.company_name, r.title]
                          .filter(Boolean)
                          .join(' · ') || `application ${r.application_id}`}
                      </span>
                    ) : NO_ATTEMPT_METHODS.has(
                        r.method,
                      ) /* Some queries synthesize the no-attempt case as
                             a method string rather than leaving it null
                             (coalesce(method, 'never attempted')), so it
                             is matched by value as well as by absence.
                             Otherwise a synthesized label falls through to
                             "none found" and reports a miss that never
                             happened. */ ? null : r.method ===
                      'not_an_application' ? (
                      /* The matcher REFUSED, correctly: a recruiter
                             approach belongs to no application. Calling
                             that "none found" would report a right answer
                             as a failure. */
                      <span className="text-[var(--x-ash)]">
                        belongs to no application
                      </span>
                    ) : r.method ? (
                      /* The matcher ran and did not find a home. That
                             is a result, and the tab filters for it. */
                      <span className="text-[var(--x-ash)]">none found</span>
                    ) : null
                    /* No application AND no method: nothing recorded an
                         attempt, so we cannot say it looked and failed.
                         Renders as nothing rather than claiming a result
                         nobody produced. */
                  }
                </Td>
                <RowChevron />
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={['short', 'text', 'wide', 'tag', 'text', 'chevron']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="messages"
          empty="No messages match these filters."
        />
      </Panel>

      <Drawer
        open={selectedId !== null}
        onClose={() => setSelectedId(null)}
        title={<div className="text-sm text-[var(--x-ink)]">Message</div>}
      >
        {selectedId !== null && (
          <MailDetailView id={selectedId} onChanged={refresh} />
        )}
      </Drawer>
    </div>
  )
}
