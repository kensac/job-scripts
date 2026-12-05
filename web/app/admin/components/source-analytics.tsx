'use client'

import { useState } from 'react'
import {
  ConnectionFooter,
  ConnectionRows,
  Drawer,
  DrillCount,
  ExtLink,
  Field,
  FieldGrid,
  Hint,
  Ledger,
  LedgerHead,
  Menu,
  Panel,
  quietLink,
  RefreshButton,
  RowChevron,
  SectionLabel,
  Signal,
  Tag,
  Td,
  Th,
  Toolbar,
  Tr,
  useConnection,
  fetchListJson,
  type SortState,
} from '../ui/kit'
import { fmtCost, fmtDateTime, fmtInt } from '../lib/format'
import type {
  Rate,
  SourceAnalytics,
  SourceAnalyticsRow,
  SourceAnalyticsSort,
} from '../lib/api'
import { useDebouncedValue } from '../lib/use-debounced-value'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Per-board analytics: what each source supplies and what it is worth.
 *
 * Three properties of the payload drive every decision here.
 *
 * Every rate arrives as {value, numerator, denominator, below_floor} and is
 * null below the floor. It renders as "2 of 7" there, never as a percentage
 * and never as 0: a null rate means the sample cannot support a number, and
 * 0% is the specific lie this endpoint was built to avoid. Sorting uses the
 * null too, so under-powered boards sort out of the way rather than to the
 * bottom of a ranking they were never in.
 *
 * `active_share` is deliberately NOT a column. `jobs.active` is written from
 * the feed and never cleared, so boards whose feed only lists live postings
 * sit at 100% as an artefact; a sorted column would rank feed formats. The
 * table uses the closed-check funnel, which is measured uniformly on every
 * board, and active_share appears only in the drawer beside the
 * reports_inactive flag that says whether it means anything.
 *
 * A board that is configured and returns nothing stays visible, and is called
 * out above the table. It is the loudest thing this endpoint says.
 */
export function SourceAnalyticsTab() {
  const [minSample, setMinSample] = useState(30)
  const [sort, setSort] = useState<SortState | null>({
    key: 'total',
    dir: 'desc',
  })
  const [selected, setSelected] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const search = useDebouncedValue(q.trim(), 300)

  // A connection (job-scripts api.connections), searched and sorted by the
  // API: every board's row at once was 25 MB. The cursor belongs to the
  // query it was read under, so a new search, sort or floor starts from
  // the first board instead of continuing an old order.
  const sortKey = (sort?.key ?? 'total') as SourceAnalyticsSort
  const dir = sort?.dir ?? 'desc'
  const list = useConnection<SourceAnalyticsRow, SourceAnalytics>({
    query: JSON.stringify([minSample, search, sortKey, dir]),
    nodeKey: (r) => r.source,
    rememberAs: 'admin-source-analytics',
    fetchPage: (after, first, signal) => {
      const params = new URLSearchParams({
        first: String(first),
        min_sample: String(minSample),
        sort: sortKey,
        dir,
      })
      if (search) params.set('q', search)
      if (after) params.set('after', after)
      return fetchListJson(`${BASE_PATH}/admin/api/analytics?${params}`, signal)
    },
  })
  const data = list.page
  const rows = list.nodes
  const current = rows.find((r) => r.source === selected) ?? null

  return (
    <div>
      <div className="mb-3 flex items-center gap-2">
        <Menu
          required
          value={String(minSample)}
          onChange={(v) => setMinSample(Number(v ?? '30'))}
          placeholder="30"
          label="Sample floor"
          options={[
            { value: '10', label: '10 (loose)' },
            { value: '30', label: '30 (default)' },
            { value: '100', label: '100' },
            { value: '300', label: '300 (strict)' },
          ]}
        />
        <span className="text-xs text-[var(--x-ash)]">
          Rates below the floor show their counts instead of a percentage.
        </span>
        <div className="ml-auto">
          <RefreshButton onClick={list.refresh} loading={list.refreshing} />
        </div>
      </div>

      {/* Above the list (it grows as it is scrolled, so nothing after it
          can be reached), and folded: the limits of the numbers are read
          once, not every visit. */}
      {list.status === 'ready' && (data?.caveats.length ?? 0) > 0 && (
        <details className="mb-3 text-xs text-[var(--x-slate)]">
          <summary className={`cursor-pointer ${quietLink} w-fit`}>
            What these numbers cannot say ({fmtInt(data?.caveats.length ?? 0)})
          </summary>
          <div className="mt-2 space-y-1">
            {data?.caveats.map((c) => (
              <Signal key={c} hedged>
                {c}
              </Signal>
            ))}
          </div>
        </details>
      )}
      {data && data.no_postings_total > 0 && (
        <div className="mb-3">
          <Signal>
            {/* Named up to ten, counted past that: switching on a bundle
                of a few hundred boards before its first pull used to
                render every name as one unreadable paragraph. */}
            {data.no_postings.join(', ')}
            {data.no_postings_total > data.no_postings.length
              ? ` and ${fmtInt(data.no_postings_total - data.no_postings.length)} more`
              : ''}{' '}
            {data.no_postings_total === 1
              ? 'is configured and has'
              : 'are configured and have'}{' '}
            supplied no postings at all.
          </Signal>
        </div>
      )}

      {/* One toolbar whatever the state: a search reads from the server
          now, and a toolbar remounted per state would drop the focus of
          the box being typed in. */}
      <Panel flush>
        <Toolbar search={q} onSearch={setQ} placeholder="board name…">
          {data && (
            <span className="text-xs text-[var(--x-ash)] tabular-nums">
              {fmtInt(data.total_count)}{' '}
              {data.total_count === 1 ? 'board' : 'boards'}
            </span>
          )}
        </Toolbar>
        <Ledger minW={1040} busy={list.switching}>
          <LedgerHead>
            <Th sortKey="source" sort={sort} onSort={setSort}>
              Board
            </Th>
            <Th
              right
              sortKey="total"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Postings
            </Th>
            <Th
              right
              sortKey="still_open"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Still open
            </Th>
            <Th
              right
              sortKey="doa"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Dead on arrival
            </Th>
            <Th
              right
              sortKey="clearance"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Clearance pass
            </Th>
            <Th
              right
              sortKey="cost"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              AI spend
            </Th>
            <Th
              right
              sortKey="apply"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Applied
            </Th>
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {rows.map((r) => (
              <Tr key={r.source} onOpen={() => setSelected(r.source)}>
                <Td>
                  <span className="flex items-center gap-2">
                    {r.source}
                    {!r.configured && <Tag tone="quiet">unconfigured</Tag>}
                    {r.configured && r.source_active === false && (
                      <Tag tone="quiet">paused</Tag>
                    )}
                    {r.inventory.total === 0 && (
                      <Tag tone="warn">no postings</Tag>
                    )}
                  </span>
                </Td>
                <Td num>
                  {r.inventory.total > 0 ? fmtInt(r.inventory.total) : ''}
                </Td>
                <Cell rate={r.funnel.closed.pass_rate} />
                <Cell rate={r.decay.dead_on_arrival} />
                <Cell rate={r.funnel.clearance.pass_rate} />
                <Td num>
                  {r.spend.calls > 0 ? fmtCost(r.spend.cost_usd) : ''}
                </Td>
                <Cell rate={r.board_yield.apply_rate} />
                <RowChevron />
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={[
                'wide',
                'num',
                'num',
                'num',
                'num',
                'num',
                'num',
                'chevron',
              ]}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="boards"
          empty="No board matches that search."
        />
      </Panel>

      <Drawer
        open={current !== null}
        onClose={() => setSelected(null)}
        title={current?.source ?? ''}
      >
        {current && <BoardDetail row={current} />}
      </Drawer>
    </div>
  )
}

/**
 * A rate in a table cell. Below its floor it shows the counts that produced
 * it, because "2 of 7" is the honest form of a proportion nobody should read
 * as 29%. A denominator of zero was never measured and renders as nothing.
 */
function RateText({ rate }: { rate: Rate }) {
  if (rate.denominator === 0) return null
  if (rate.value === null || rate.below_floor) {
    return (
      <Hint
        text={`below the sample floor: ${rate.numerator} of ${rate.denominator}`}
      >
        <span className="text-[var(--x-ash)] tabular-nums">
          {fmtInt(rate.numerator)} of {fmtInt(rate.denominator)}
        </span>
      </Hint>
    )
  }
  return (
    // The counts are the EVIDENCE for the percentage, and evidence for a
    // statistical claim gets a tap path, never a tooltip alone.
    <Hint text={`${fmtInt(rate.numerator)} of ${fmtInt(rate.denominator)}`}>
      <span className="tabular-nums">{(rate.value * 100).toFixed(1)}%</span>
    </Hint>
  )
}

function Cell({ rate }: { rate: Rate }) {
  return (
    <Td num>
      <RateText rate={rate} />
    </Td>
  )
}

/**
 * Translates a server-built drill path into this app's own route.
 *
 * The params are parsed from what the API sent rather than rebuilt from the
 * board name, so the filter behind an aggregate and the filter the link
 * applies cannot drift apart. `check_type` is the API's name for what the
 * Responses page calls `check`.
 */
function drillHref(apiPath: string): string | null {
  const [, qs] = apiPath.split('?')
  if (!qs) return null
  const from = new URLSearchParams(qs)
  const to = new URLSearchParams()
  const sources = from.get('sources')
  const check = from.get('check_type')
  const status = from.get('status')
  if (sources) to.set('sources', sources)
  if (check) to.set('check', check)
  if (status) to.set('status', status)
  if ([...to.keys()].length === 0) return null
  return `/admin?${to.toString()}`
}

function BoardDetail({ row }: { row: SourceAnalyticsRow }) {
  const { inventory, freshness, ingest, funnel, decay, spend, overlap } = row
  const yield_ = row.board_yield
  const stages: Array<[string, (typeof funnel)['closed'], string]> = [
    ['Closed', funnel.closed, row.drill.closed_rejected],
    ['Clearance', funnel.clearance, row.drill.clearance_rejected],
    ['Custom filters', funnel.custom, row.drill.custom_rejected],
  ]

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {row.configured ? (
          <Tag tone={row.source_active === false ? 'quiet' : 'good'}>
            {row.source_active === false ? 'paused' : 'active'}
          </Tag>
        ) : (
          <Tag tone="quiet">not in the source catalog</Tag>
        )}
        {row.listings_url && (
          <ExtLink
            href={row.listings_url}
            className={`text-[var(--x-ink)] ${quietLink}`}
          >
            listings feed
          </ExtLink>
        )}
      </div>

      <section className="space-y-2">
        <SectionLabel>Inventory</SectionLabel>
        <FieldGrid cols={3}>
          <Field
            label="Postings"
            value={
              <span className="tabular-nums">{fmtInt(inventory.total)}</span>
            }
          />
          <Field
            label="Marked active"
            value={
              <span className="tabular-nums">{fmtInt(inventory.active)}</span>
            }
          />
          <Field
            label="Marked inactive"
            value={
              <span className="tabular-nums">{fmtInt(inventory.inactive)}</span>
            }
          />
        </FieldGrid>
        {inventory.reports_inactive ? (
          <Signal>
            This board&rsquo;s feed marks postings inactive, so its active share
            of <RateText rate={inventory.active_share} /> can be compared with
            other boards that do the same, and only with those.
          </Signal>
        ) : (
          <Signal hedged>
            Every posting this board has ever supplied is still marked active,
            which means its feed has no way to say otherwise. That is a fact
            about the feed rather than about the board, so its active share is
            not comparable with boards that do report inactivity, and the closed
            check below is the instrument that is applied uniformly.
          </Signal>
        )}
      </section>

      <section className="space-y-2">
        <SectionLabel>Freshness</SectionLabel>
        <FieldGrid cols={2}>
          <Field
            label="Has a posted date"
            value={<RateText rate={freshness.with_date_posted} />}
          />
          <Field
            label="Median age"
            value={
              freshness.median_age_days === null ? null : (
                <span className="tabular-nums">
                  {freshness.median_age_days} days
                </span>
              )
            }
          />
          <Field
            label="Posted in the last 7 days"
            value={
              <span className="tabular-nums">
                {fmtInt(freshness.posted_7d)}
              </span>
            }
          />
          <Field
            label="Posted in the last 30 days"
            value={
              <span className="tabular-nums">
                {fmtInt(freshness.posted_30d)}
              </span>
            }
          />
        </FieldGrid>
        <Signal hedged>
          Age comes from the posting&rsquo;s own date. The catalog&rsquo;s load
          timestamps are bounded below by the last reseed, so they say when a
          row entered this table rather than when the posting was found.
        </Signal>
      </section>

      <section className="space-y-2">
        <SectionLabel>Ingest</SectionLabel>
        <FieldGrid cols={2}>
          <Field
            label="Runs"
            value={<span className="tabular-nums">{fmtInt(ingest.runs)}</span>}
          />
          <Field
            label="Succeeded"
            value={<RateText rate={ingest.success_rate} />}
          />
          <Field
            label="Last success"
            value={
              ingest.last_success_at
                ? fmtDateTime(ingest.last_success_at)
                : null
            }
          />
          <Field
            label="Last failure"
            value={
              ingest.last_failure_at
                ? fmtDateTime(ingest.last_failure_at)
                : null
            }
          />
        </FieldGrid>
      </section>

      <section className="space-y-2">
        <SectionLabel>Check funnel</SectionLabel>
        <Ledger minW={520}>
          <LedgerHead>
            <Th>Stage</Th>
            <Th right>Checked</Th>
            <Th right>Rejected</Th>
            <Th right>Pass rate</Th>
            <Th right>Coverage</Th>
          </LedgerHead>
          <tbody>
            {stages.map(([label, stage, drill]) => (
              <tr
                key={label}
                className="border-b border-[var(--x-hair)] last:border-0"
              >
                <Td className="py-2 pr-2">{label}</Td>
                <Td num className="py-2 pr-2">
                  {fmtInt(stage.checked)}
                </Td>
                <Td className="py-2 pr-2 text-right">
                  <DrillCount value={stage.rejected} href={drillHref(drill)} />
                </Td>
                <Td className="py-2 pr-2 text-right">
                  <RateText rate={stage.pass_rate} />
                </Td>
                <Td className="py-2 text-right">
                  <RateText rate={stage.coverage} />
                </Td>
              </tr>
            ))}
          </tbody>
        </Ledger>
        <Signal hedged>
          Coverage is how much of the board a stage has actually seen. A pass
          rate measured over a small slice says very little about the rest.
        </Signal>
        {funnel.custom.evaluations > 0 && (
          <Signal>
            The custom stage ran {fmtInt(funnel.custom.evaluations)} filter
            evaluations over {fmtInt(funnel.custom.checked)} jobs, because one
            job judged by several filters is several evaluations and still one
            job.
          </Signal>
        )}
      </section>

      <section className="space-y-2">
        <SectionLabel>Decay</SectionLabel>
        <Signal>
          Of the postings whose first closed check we have,{' '}
          <RateText rate={decay.dead_on_arrival} /> were already closed when we
          first looked.
        </Signal>
        <Signal hedged>
          Nothing records when a posting went inactive, so there is no
          time-to-close here. This is the closed check&rsquo;s verdict, which
          reads the posting rather than the feed.
        </Signal>
      </section>

      <section className="space-y-2">
        <SectionLabel>Cost to check</SectionLabel>
        <FieldGrid cols={3}>
          <Field
            label="Paid calls"
            value={<span className="tabular-nums">{fmtInt(spend.calls)}</span>}
          />
          <Field
            label="Cost"
            value={
              <span className="tabular-nums">{fmtCost(spend.cost_usd)}</span>
            }
          />
          <Field
            label="Priced"
            value={<RateText rate={spend.priced_coverage} />}
          />
        </FieldGrid>
        {spend.by_model.length > 0 && (
          <Ledger minW={360}>
            <LedgerHead>
              <Th>Model</Th>
              <Th right>Calls</Th>
              <Th right>Cost</Th>
            </LedgerHead>
            <tbody>
              {spend.by_model.map((m) => (
                <tr
                  key={m.model}
                  className="border-b border-[var(--x-hair)] last:border-0"
                >
                  <Td className="py-2 pr-2">{m.model}</Td>
                  <Td num className="py-2 pr-2">
                    {fmtInt(m.calls)}
                  </Td>
                  {/* Missing usage or pricing evidence is not a free call. */}
                  <Td num className="py-2">
                    {m.cost_usd === null ? 'Unknown' : fmtCost(m.cost_usd)}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Ledger>
        )}
      </section>

      <section className="space-y-2">
        <SectionLabel>What it costs to get an application</SectionLabel>
        {/* Both inputs are already on this row and nothing joined them. The
            division is the only number here that can retire a source. */}
        {yield_.applied > 0 && row.spend.calls > 0 ? (
          <Signal>
            {fmtCost(row.spend.cost_usd / yield_.applied)} of AI checking per
            application you sent from this board, from{' '}
            {fmtCost(row.spend.cost_usd)} across {fmtInt(yield_.applied)}{' '}
            applications.
          </Signal>
        ) : (
          <Signal hedged>
            No cost per application yet: this board has produced{' '}
            {fmtInt(yield_.applied)} applications.
          </Signal>
        )}
        <Signal hedged>
          The cost side counts paid model calls on this board&rsquo;s postings.
          Page fetches are not calls, and AI work that never touched a posting
          is left out. It covers{' '}
          {row.spend.window === 'all_time'
            ? 'the whole history of this board'
            : 'a different window'}
          . The AI spend page defaults to the last 30 days, so the two are not
          the same measurement.
        </Signal>
      </section>

      <section className="space-y-2">
        <SectionLabel>Overlap and yield</SectionLabel>
        <FieldGrid cols={2}>
          <Field
            label="Shared with another board"
            value={<RateText rate={overlap.duplicated_share} />}
          />
          <Field
            label="Only on this board"
            value={
              <span className="tabular-nums">{fmtInt(overlap.exclusive)}</span>
            }
          />
          <Field
            label="Acted on"
            value={
              <span className="tabular-nums">{fmtInt(yield_.acted_on)}</span>
            }
          />
          <Field
            label="Picked by filters"
            value={
              <span className="tabular-nums">{fmtInt(yield_.working_set)}</span>
            }
          />
          <Field
            label="Visible"
            value={
              <span className="tabular-nums">{fmtInt(yield_.visible)}</span>
            }
          />
          <Field
            label="Applied"
            value={<RateText rate={yield_.apply_rate} />}
          />
        </FieldGrid>
        <Signal hedged>
          Duplication is keyed on company and title, since a posting URL is
          unique across the catalog and the same URL can never appear under two
          boards.
        </Signal>
      </section>
    </div>
  )
}
