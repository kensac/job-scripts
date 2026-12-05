'use client'

import { useState } from 'react'
import {
  Hint,
  Ledger,
  LedgerHead,
  Metric,
  Panel,
  sortRows,
  Td,
  Th,
  Tr,
} from '../../ui/kit'
import type { SortState } from '../../ui/kit'
import type { AdminSpend, SpendReach } from '../../lib/api'
import { fmtCost, fmtInt, humanize } from '../../lib/format'

type ReachRow = NonNullable<AdminSpend['by_reach']>[number]

/** Order is the reading order, not the data's; the finding sits in the middle. */
const REACH_ORDER: SpendReach[] = ['reachable', 'unreachable', 'no_posting']

/**
 * The label and the sentence that stops each bucket being misread.
 * "Reachable" is deliberately not "subscribed": sheet_import supplies
 * thousands of postings that no board supplies and every user can see.
 */
const REACH_COPY: Record<SpendReach, { label: string; caption: string }> = {
  reachable: {
    label: 'Reached someone',
    caption: 'a person can open these postings',
  },
  unreachable: {
    label: 'Could not be reached',
    caption: 'no user can open these postings',
  },
  no_posting: {
    label: 'Posting row is gone',
    caption: 'deliberate work, no source to name',
  },
}

/**
 * How much of the bill went to postings nobody can open. The unreachable
 * figure is the finding rather than one row of three, so it leads; the
 * buckets sit under it and the sources that produced the unreachable spend
 * sit under those, so "why is this not zero" is answered on the same
 * screen as the number.
 *
 * A bucket absent from `buckets` renders as an explicit zero: GROUP BY
 * omits empty groups, so absence from an array that IS present is a
 * measured zero, and "could not be reached: $0.00" is the achieved goal
 * and has to be legible as one. The key missing entirely is a different
 * claim ("we never asked"), and the caller renders nothing for it.
 */
export function ReachPanel({
  buckets,
  sources,
  days,
}: {
  buckets: ReachRow[]
  sources: AdminSpend['by_source_reach']
  days: number
}) {
  const [sort, setSort] = useState<SortState | null>(null)
  const bucket = (reach: SpendReach): ReachRow =>
    buckets.find((b) => b.reach === reach) ?? {
      reach,
      calls: 0,
      unpriced_calls: 0,
      cost_usd: 0,
      total_tokens: 0,
    }
  const unreachable = bucket('unreachable')
  const gone = bucket('no_posting')
  // Null sort keeps the server's own order, which is by tokens: cost is
  // understated wherever a call went unpriced, so it is the weaker key.
  const rows = sortRows(
    (sources ?? []).filter((r) => r.reach === 'unreachable'),
    sort,
    (r, k) => r[k as keyof typeof r],
  )

  return (
    <Panel flush>
      <div className="px-4 pt-3 pb-1">
        <h2 className="text-sm text-[var(--x-ink)]">Spend by reach</h2>
        {/* One sentence for both readings: at $0.00 the same words in the
            good tone say the gate is holding. */}
        <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span
            className={`text-[26px] font-light tracking-tight tabular-nums ${
              unreachable.calls > 0
                ? 'text-[var(--x-danger)]'
                : 'text-[var(--x-good)]'
            }`}
          >
            {fmtCost(unreachable.cost_usd)}
          </span>
          <span className="text-sm text-[var(--x-ink)]">
            went to postings no user can open, over the last {days} days
          </span>
          {/* The hero is a cost like any other, so it carries the same
              correction. Without this the headline figure is a floor
              presented as a total, in danger red, with the qualification
              only appearing in the bucket below it. */}
          {unreachable.unpriced_calls > 0 && (
            <span className="w-full text-sm text-[var(--x-warn)]">
              {fmtInt(unreachable.unpriced_calls)} of those records are
              unpriced, so this is a floor rather than a total.
            </span>
          )}
        </div>
        <Hint text="A posting is reachable when a person can open it: it came from a board somebody subscribes to that an admin has not switched off, or it did not come from a board at all (a sheet import or an upload), or it already sits on somebody's board.">
          <p className="mt-1 text-sm leading-relaxed text-[var(--x-slate)]">
            Every sweep that selects a posting no reader can open spends tokens
            that buy nothing.
          </p>
        </Hint>
        <div className="mt-3 grid grid-cols-1 gap-4 sm:grid-cols-3">
          {REACH_ORDER.map((reach) => {
            const b = bucket(reach)
            return (
              <Metric
                key={reach}
                label={REACH_COPY[reach].label}
                value={fmtCost(b.cost_usd)}
                danger={reach === 'unreachable' && b.calls > 0}
                caption={
                  <>
                    {REACH_COPY[reach].caption}
                    <span className="block tabular-nums">
                      {fmtInt(b.calls)} records · {fmtInt(b.total_tokens)}{' '}
                      tokens
                    </span>
                    {/* Never summed as zero: an unpriced call is work whose
                        rate nobody looked up, so the figure is a floor. */}
                    {b.unpriced_calls > 0 && (
                      <span className="block text-[var(--x-warn)]">
                        {fmtInt(b.unpriced_calls)} records unpriced: cost
                        understated, not zero
                      </span>
                    )}
                  </>
                }
              />
            )
          })}
        </div>
        {/* Deliberate work, and it must never read as the waste above it. */}
        {gone.calls > 0 && (
          <Hint text="About a fifth of the corpus is postings whose jobs row is gone and whose page can never be scraped again. The requirements and embedding sweeps are keyed on the url so those postings still get their requirements and vectors; a job-keyed sweep would drop them silently.">
            <p className="mt-3 text-sm leading-relaxed text-[var(--x-slate)]">
              Postings whose row is gone are swept on purpose, keyed by url, so
              the work is deliberate and simply has no source left to attribute
              it to.
            </p>
          </Hint>
        )}
      </div>
      {rows.length > 0 && (
        <>
          <div className="mt-3 border-t border-[var(--x-hair)] px-4 pt-3 pb-1">
            <h3 className="text-sm text-[var(--x-ink)]">
              Where the unreachable spend came from
            </h3>
          </div>
          <Ledger minW={640}>
            <LedgerHead>
              <Th sortKey="source" sort={sort} onSort={setSort}>
                Source
              </Th>
              <Th
                right
                sortKey="calls"
                sort={sort}
                onSort={setSort}
                defaultDir="desc"
              >
                Records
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
                sortKey="cost_usd"
                sort={sort}
                onSort={setSort}
                defaultDir="desc"
              >
                Cost
              </Th>
            </LedgerHead>
            <tbody>
              {/* Top twenty: the day a bundle switches off, every board
                  with in-flight spend becomes an unreachable row, and
                  the server's tokens-desc order already puts the ones
                  worth reading first. */}
              {rows.slice(0, 20).map((r) => (
                <Tr key={r.source}>
                  <Td className="py-2">{humanize(r.source)}</Td>
                  <Td num className="py-2">
                    {fmtInt(r.calls)}
                  </Td>
                  <Td num className="py-2">
                    {fmtInt(r.total_tokens)}
                  </Td>
                  <Td className="py-2 text-right">
                    <span className="tabular-nums">{fmtCost(r.cost_usd)}</span>
                    {r.unpriced_calls > 0 && (
                      <span className="block text-[11px] text-[var(--x-warn)]">
                        {fmtInt(r.unpriced_calls)} records unpriced: cost
                        understated, not zero
                      </span>
                    )}
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Ledger>
          {rows.length > 20 && (
            <p className="px-4 py-2 text-xs text-[var(--x-slate)] tabular-nums">
              Top 20 of {fmtInt(rows.length)} sources with unreachable spend;
              the bucket totals above count everything.
            </p>
          )}
        </>
      )}
    </Panel>
  )
}
