'use client'

import { useState } from 'react'
import { EmptyText } from '../../ui/kit'
import type { AdminSpend } from '../../lib/api'
import { fmtCost, fmtDay, fmtInt, fmtPct } from '../../lib/format'

function niceMax(v: number): number {
  if (v <= 0) return 1
  const mag = Math.pow(10, Math.floor(Math.log10(v)))
  for (const m of [1, 2, 5, 10]) {
    if (v <= m * mag) return m * mag
  }
  return 10 * mag
}

type LedgerDay = AdminSpend['ledger']['by_day'][number]

/** A bar: a verdict day, or a ledger day with its batched record count. */
export type ChartDay = AdminSpend['by_day'][number] & {
  batched_calls?: number
}

/**
 * The ledger's day rows in the chart's shape: the money is the estimate,
 * the split is the share of records that batched (a count, not the
 * hypothesis' money split).
 */
export function ledgerDays(rows: LedgerDay[]): ChartDay[] {
  return rows.map((d) => {
    const records = d.ledger_rows
    const share = records > 0 ? d.batched_calls / records : 0
    return {
      day: d.day,
      cost_usd: d.cost_usd,
      batched_cost_usd: d.cost_usd * share,
      sync_cost_usd: d.cost_usd * (1 - share),
      calls: records,
      batched_calls: d.batched_calls,
    }
  })
}

/**
 * Daily cost as stacked bars (sync-rate portion in ochre over half-rate
 * batched in smoke) on a TIME-scaled axis. by_day has no zero-fill: a
 * missing day stays missing (a gap), never densified into a zero bar that
 * would claim a measurement that never happened.
 *
 * `basis` says where the bars come from. "ledger": the recorded
 * estimates per UTC day (job-scripts #489), the money from
 * ledger.by_day.cost_usd and the split by the share of RECORDS that
 * batched, a count, since the money split of the verdict log is a
 * hypothesis now and belongs with the diagnostics. "verdict": the older
 * rows with their sync/batched money split, for an API without the
 * ledger rows.
 */
export function SpendChart({
  days,
  basis,
}: {
  days: ChartDay[]
  basis: 'ledger' | 'verdict'
}) {
  const [hover, setHover] = useState<number | null>(null)
  if (days.length === 0) {
    return <EmptyText>No priced records in this window.</EmptyText>
  }
  const W = 720
  const H = 120
  const LABEL_PAD = 40
  const times = days.map((d) => new Date(`${d.day}T00:00:00`).getTime())
  const t0 = Math.min(...times)
  const t1 = Math.max(...times)
  const span = Math.max(1, t1 - t0)
  const xOf = (t: number) =>
    LABEL_PAD + ((t - t0) / span) * (W - LABEL_PAD - 10)
  const spanDays = span / 86_400_000 + 1
  const barW = Math.max(2, Math.min(14, ((W - LABEL_PAD) / spanDays) * 0.7))
  const max = niceMax(Math.max(...days.map((d) => d.cost_usd)))
  const yOf = (v: number) => 4 + (H - 4) * (1 - v / max)
  const h = hover !== null ? days[hover] : null
  const tickStepDays = Math.max(1, Math.ceil(spanDays / 6))
  const ticks: number[] = []
  for (let t = t0; t <= t1; t += tickStepDays * 86_400_000) ticks.push(t)

  return (
    <div>
      <div className="mb-1 flex flex-wrap items-center gap-3 text-[11px] text-[var(--x-slate)]">
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-sm bg-[var(--x-series-2)]" />
          {basis === 'ledger' ? 'not batched' : 'synchronous rate'}
        </span>
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-sm bg-[var(--x-smoke)]" />
          {basis === 'ledger'
            ? 'batched, by share of records (estimate)'
            : 'batched (half rate)'}
        </span>
        <span className="ml-auto min-h-4 tabular-nums">
          {h
            ? basis === 'ledger'
              ? `${fmtDay(`${h.day}T00:00:00`)} · ${fmtCost(h.cost_usd)} estimated · ${fmtInt(h.calls)} records, ${fmtPct(h.batched_calls ?? 0, h.calls)} batched`
              : `${fmtDay(`${h.day}T00:00:00`)} · ${fmtCost(h.cost_usd)} (${fmtCost(h.sync_cost_usd)} sync, ${fmtCost(h.batched_cost_usd)} batched) · ${fmtInt(h.calls)} records`
            : 'touch or hover a bar for its day'}
        </span>
      </div>
      <div className="overflow-x-auto">
        {/* Pans on a phone instead of shrinking: viewBox text scaled to
            ~4px at 390px wide, which fails the readable-gridlines law. */}
        <svg
          viewBox={`0 0 ${W} ${H + 20}`}
          className="w-full min-w-[560px]"
          role="img"
          aria-label={
            basis === 'ledger'
              ? 'Estimated AI cost per UTC day, batched share by record count'
              : 'AI cost per day, synchronous vs batched'
          }
          onMouseLeave={() => setHover(null)}
        >
          {[max, max / 2].map((v) => (
            <g key={v}>
              <line
                x1={LABEL_PAD}
                y1={yOf(v)}
                x2={W}
                y2={yOf(v)}
                className="stroke-[var(--x-hair)]"
                strokeWidth={0.5}
              />
              <text
                x={LABEL_PAD - 4}
                y={yOf(v) + 3}
                textAnchor="end"
                className="fill-[var(--x-ash)] text-[9px] tabular-nums"
              >
                {fmtCost(v)}
              </text>
            </g>
          ))}
          {days.map((d, i) => {
            const yTotal = yOf(d.cost_usd)
            const yBatched = yOf(d.batched_cost_usd)
            return (
              <g key={d.day}>
                <rect
                  x={xOf(times[i]) - barW / 2}
                  y={yTotal}
                  width={barW}
                  height={Math.max(1, yBatched - yTotal)}
                  className={
                    hover === i
                      ? 'fill-[var(--x-series-2)]'
                      : 'fill-[var(--x-series-2)]/75'
                  }
                />
                <rect
                  x={xOf(times[i]) - barW / 2}
                  y={yBatched}
                  width={barW}
                  height={Math.max(
                    d.batched_cost_usd > 0 ? 1 : 0,
                    H - yBatched,
                  )}
                  className={
                    hover === i
                      ? 'fill-[var(--x-ash)]'
                      : 'fill-[var(--x-smoke)]'
                  }
                />
              </g>
            )
          })}
          {days.map((d, i) => {
            const lo =
              i === 0
                ? xOf(times[i]) - 8
                : (xOf(times[i - 1]) + xOf(times[i])) / 2
            const hi =
              i === days.length - 1
                ? xOf(times[i]) + 8
                : (xOf(times[i]) + xOf(times[i + 1])) / 2
            return (
              <rect
                key={`hit-${d.day}`}
                x={lo}
                y={0}
                width={Math.max(1, hi - lo)}
                height={H}
                fill="transparent"
                className="cursor-pointer"
                onMouseEnter={() => setHover(i)}
                onClick={() => setHover(i)}
              />
            )
          })}
          <line
            x1={LABEL_PAD}
            y1={H + 0.5}
            x2={W}
            y2={H + 0.5}
            className="stroke-[var(--x-hair)]"
          />
          {ticks.map((t) => (
            <text
              key={t}
              x={Math.min(xOf(t), W - 16)}
              y={H + 14}
              textAnchor="middle"
              className="fill-[var(--x-ash)] text-[11px]"
            >
              {fmtDay(new Date(t).toISOString())}
            </text>
          ))}
        </svg>
      </div>
    </div>
  )
}
