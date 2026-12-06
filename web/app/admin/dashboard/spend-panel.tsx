'use client'

import Link from 'next/link'
import {
  LoadState,
  Meter,
  Panel,
  PanelHead,
  quietLink,
  Skeleton,
} from '../ui/kit'
import { fmtAgo, fmtCost, fmtDay, fmtInt } from '../lib/format'
import type { AdminOverview } from '../lib/api'

type Spend = AdminOverview['spend']

/** The trend's days oldest first, with a day nothing was recorded on as an
 *  explicit zero, so a quiet day reads as quiet rather than as missing. */
function trendDays(
  spend: Spend,
): Array<{ day: string; cost: number; unpriced: number }> {
  const byDay = new Map(spend.by_day.map((d) => [d.day, d]))
  const end = new Date(spend.computed_at)
  const days = []
  for (let i = spend.days - 1; i >= 0; i--) {
    const d = new Date(
      Date.UTC(end.getUTCFullYear(), end.getUTCMonth(), end.getUTCDate() - i),
    )
    const key = d.toISOString().slice(0, 10)
    const row = byDay.get(key)
    days.push({
      day: key,
      cost: row?.cost_usd ?? 0,
      unpriced: row?.unpriced_calls ?? 0,
    })
  }
  return days
}

function Trend({ spend }: { spend: Spend }) {
  const days = trendDays(spend)
  const peak = Math.max(...days.map((d) => d.cost))
  return (
    <figure className="mt-4">
      <figcaption className="flex items-baseline justify-between text-xs text-[var(--x-slate)]">
        <span>Recorded per UTC day, last {spend.days} days</span>
        <span className="tabular-nums">peak {fmtCost(peak)}</span>
      </figcaption>
      <ol
        className="mt-2 flex h-20 items-end gap-1"
        aria-label={`Recorded spend per day over the last ${spend.days} days`}
      >
        {days.map((d) => (
          <li
            key={d.day}
            className="flex h-full flex-1 flex-col justify-end"
            title={`${fmtDay(`${d.day}T12:00:00Z`)}: ${fmtCost(d.cost)}${d.unpriced ? `, ${fmtInt(d.unpriced)} unpriced calls` : ''}`}
          >
            <span className="sr-only">
              {fmtDay(`${d.day}T12:00:00Z`)}: {fmtCost(d.cost)}
            </span>
            <span
              className="block w-full rounded-sm bg-[var(--x-series-1)]"
              style={{
                // A recorded zero is a hairline, so the day is visibly
                // there and visibly empty.
                height:
                  peak > 0 && d.cost > 0 ? `${(d.cost / peak) * 100}%` : '1px',
                opacity: d.cost > 0 ? 1 : 0.35,
              }}
            />
          </li>
        ))}
      </ol>
      <div className="mt-1 flex justify-between text-xs text-[var(--x-ash)] tabular-nums">
        <span>{fmtDay(`${days[0].day}T12:00:00Z`)}</span>
        <span>{fmtDay(`${days[days.length - 1].day}T12:00:00Z`)}</span>
      </div>
    </figure>
  )
}

/**
 * Where the money stands: this week's spend on the instance's keys against
 * the weekly dollar cap, with what the cap counts in words beside it (it is
 * this application's own record, not a provider limit), then two weeks of
 * recorded spend.
 * Both are this application's recorded estimates; the AI spend page has the
 * provider's own bill and every breakdown.
 */
export function SpendPanel({
  spend,
  failed,
}: {
  spend: Spend | null
  failed: boolean
}) {
  const budget = spend?.spend_cap
  // Batches still running hold their projected cost against the cap until
  // they are collected, so the meter fills with both.
  const reserved = budget?.reserved_usd ?? 0
  const committed = (budget?.spent_usd ?? 0) + reserved
  return (
    <Panel>
      <PanelHead
        title="Spend"
        description="Recorded estimates, not the provider's bill."
        actions={
          <Link href="/admin/spend" className={quietLink}>
            Breakdown
          </Link>
        }
      />
      {spend === null ? (
        failed ? (
          <LoadState state="error" noun="spend" />
        ) : (
          <div className="mt-3 space-y-4">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-24 w-full" />
          </div>
        )
      ) : (
        <div className="mt-3">
          {budget && budget.enabled ? (
            <>
              <Meter
                label="Spend this week"
                value={committed}
                max={budget.cap_usd}
                right={
                  reserved > 0
                    ? `${fmtCost(budget.spent_usd)} spent and ${fmtCost(reserved)} held of ${fmtCost(budget.cap_usd)}`
                    : `${fmtCost(budget.spent_usd)} of ${fmtCost(budget.cap_usd)}`
                }
                tone={committed >= budget.cap_usd ? 'danger' : 'neutral'}
              />
              <p className="mt-1.5 text-xs text-[var(--x-slate)]">
                The cap is {fmtCost(budget.cap_usd)} a week. New AI work on the
                instance&apos;s keys stops at it.
                {reserved > 0 &&
                  ` Batches still running hold ${fmtCost(reserved)} of it until they are collected.`}
                {budget.scope && ` It counts ${budget.scope}`}
                {budget.excludes && `, not ${budget.excludes}`}
                {budget.scope && '.'}
              </p>
            </>
          ) : (
            <p className="text-sm text-[var(--x-slate)]">
              No weekly spend cap is set (weekly_spend_cap_usd is 0), so nothing
              stops AI work on cost.
            </p>
          )}
          <p className="mt-4 text-sm text-[var(--x-ink)]">
            <span className="tabular-nums">
              {fmtCost(spend.totals.cost_usd)}
            </span>{' '}
            <span className="text-[var(--x-slate)]">
              recorded over {spend.days} days across{' '}
              {fmtInt(spend.totals.calls)} calls
            </span>
          </p>
          {spend.totals.unpriced_calls > 0 && (
            <p className="text-xs text-[var(--x-warn)]">
              {fmtInt(spend.totals.unpriced_calls)} calls have no price, so this
              is a floor, not a total.
            </p>
          )}
          <Trend spend={spend} />
          <p className="mt-2 text-xs text-[var(--x-ash)]">
            Counted {fmtAgo(spend.computed_at)}.
          </p>
        </div>
      )}
    </Panel>
  )
}
