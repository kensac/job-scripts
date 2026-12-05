'use client'

import { useState } from 'react'
import Link from 'next/link'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { useDebouncedValue } from '../lib/use-debounced-value'
import {
  ConnectionFooter,
  ConnectionRows,
  fetchListJson,
  Hint,
  Ledger,
  LedgerHead,
  PageHeader,
  Panel,
  quietLink,
  RefreshButton,
  RowChevron,
  Td,
  Th,
  Toolbar,
  Tr,
  useConnection,
  type SortState,
} from '../ui/kit'
import { CompanyDrawer } from '../components/company-drawer'
import { ViewBar } from '../ui/views'
import { fmtInt } from '../lib/format'
import type { AdminCompanies, ListedCompany } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Companies, which is the unit a job seeker actually chooses between,
 * assembled from a catalog that only knows postings.
 *
 * The columns are counts we observed, which a table can compare honestly.
 * Everything inferential (pay ranges, how many postings still answer,
 * re-listings, replies) is read for one name when it is opened, in the
 * drawer, as prose.
 */
export default function CompaniesPage() {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const selectedKey = searchParams.get('company')

  const [search, setSearch] = useState(() => searchParams.get('q') ?? '')
  const debouncedSearch = useDebouncedValue(search, 300)
  // The cuts that make 13,000 names a list someone can use (job-scripts
  // #363), each offered only when the envelope's filterable names it.
  const [applied, setApplied] = useState(false)
  const [hasComp, setHasComp] = useState(false)
  const [repost, setRepost] = useState(false)
  const [sort, setSort] = useState<SortState>({
    key: 'total_postings_seen',
    dir: 'desc',
  })

  const list = useConnection<ListedCompany, AdminCompanies>({
    query: JSON.stringify([debouncedSearch, applied, hasComp, repost, sort]),
    nodeKey: (c) => c.company_key,
    rememberAs: 'admin-companies',
    fetchPage: (after, first, signal) => {
      const qs = new URLSearchParams({
        first: String(first),
        sort: sort.key,
        dir: sort.dir,
      })
      if (after) qs.set('after', after)
      if (debouncedSearch) qs.set('q', debouncedSearch)
      if (applied) qs.set('applied', 'true')
      if (hasComp) qs.set('has_comp', 'true')
      if (repost) qs.set('repost', 'true')
      return fetchListJson(`${BASE_PATH}/admin/api/companies?${qs}`, signal)
    },
  })
  const filterable = list.page?.filterable ?? null
  const caveats = list.page?.caveats ?? []
  const lensed = applied || hasComp || repost

  const select = (key: string | null) => {
    const p = new URLSearchParams(searchParams.toString())
    if (key) p.set('company', key)
    else p.delete('company')
    router.replace(`${pathname}${p.size ? `?${p}` : ''}`, { scroll: false })
  }
  const onSort = (s: SortState | null) =>
    setSort(s ?? { key: 'total_postings_seen', dir: 'desc' })

  return (
    <div>
      <PageHeader
        title="Companies"
        count={list.total !== null ? fmtInt(list.total) : undefined}
        description={
          <>
            One row per company name as postings spell it, with what we have
            seen under it.{' '}
            {caveats.length > 0 && (
              <Hint text={caveats.join(' ')}>How these are counted</Hint>
            )}
          </>
        }
        actions={
          <RefreshButton onClick={list.refresh} loading={list.refreshing} />
        }
      />

      <Panel flush>
        <Toolbar
          search={search}
          onSearch={setSearch}
          placeholder="company name…"
        />
        {/* The lenses are views: fixed ones by presence of the cut in the
            API's filterable, and the ones a person saves on top. */}
        <ViewBar
          surface="admin-companies"
          current={{
            applied: applied ? 'true' : '',
            has_comp: hasComp ? 'true' : '',
            repost: repost ? 'true' : '',
            q: search,
            sort: sort.key,
            dir: sort.dir,
          }}
          pristine={!searchParams.has('q')}
          builtins={[
            ...(filterable?.includes('applied')
              ? [{ label: 'You applied to', params: { applied: 'true' } }]
              : []),
            ...(filterable?.includes('has_comp')
              ? [{ label: 'Publish pay', params: { has_comp: 'true' } }]
              : []),
            ...(filterable?.includes('repost')
              ? [{ label: 'Re-list roles', params: { repost: 'true' } }]
              : []),
          ]}
          onApply={(p) => {
            setSort(
              p.sort
                ? { key: p.sort, dir: p.dir === 'asc' ? 'asc' : 'desc' }
                : { key: 'total_postings_seen', dir: 'desc' },
            )
            setApplied(p.applied === 'true')
            setHasComp(p.has_comp === 'true')
            setRepost(p.repost === 'true')
            setSearch(p.q ?? '')
          }}
        />
        <Ledger minW={720} busy={list.switching}>
          <LedgerHead>
            <Th sortKey="company_name" sort={sort} onSort={onSort}>
              Company
            </Th>
            <Th
              right
              sortKey="total_postings_seen"
              sort={sort}
              onSort={onSort}
              defaultDir="desc"
            >
              Postings seen
            </Th>
            <Th
              right
              sortKey="comp_extracted_n"
              sort={sort}
              onSort={onSort}
              defaultDir="desc"
            >
              With a pay range
            </Th>
            <Th
              right
              sortKey="applications"
              sort={sort}
              onSort={onSort}
              defaultDir="desc"
            >
              Your applications
            </Th>
            <Th />
          </LedgerHead>
          <tbody>
            {list.nodes.map((c) => (
              <Tr
                key={c.company_key}
                onOpen={() => select(c.company_key)}
                label={c.company_name}
              >
                <Td>{c.company_name}</Td>
                <Td num>
                  {/* The catalog searches company, title and url, so a name
                      search is the closest thing to "this company's
                      postings"; it matches the same name the row counted. */}
                  <Link
                    href={`/admin/catalog?q=${encodeURIComponent(c.company_name)}`}
                    className={`${quietLink} tabular-nums`}
                    onClick={(e) => e.stopPropagation()}
                  >
                    {fmtInt(c.total_postings_seen)}
                  </Link>
                </Td>
                <Td num>
                  {fmtInt(c.comp_extracted_n)}
                  <span className="text-[var(--x-ash)]">
                    {' / '}
                    {fmtInt(c.total_postings_seen)}
                  </span>
                </Td>
                {/* None is an empty cell: a zero in every row would bury
                    the names that have one. */}
                <Td num>{c.applications ? fmtInt(c.applications) : ''}</Td>
                <RowChevron />
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={['wide', 'num', 'num', 'num', 'chevron']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="companies"
          empty={
            lensed
              ? 'No company names match this view.'
              : 'No company names match that search.'
          }
        />
      </Panel>

      <CompanyDrawer
        companyKey={selectedKey}
        name={
          list.nodes.find((c) => c.company_key === selectedKey)?.company_name ??
          null
        }
        onClose={() => select(null)}
      />
    </div>
  )
}
