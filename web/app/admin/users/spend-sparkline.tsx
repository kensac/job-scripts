'use client'

import { useMemo, useState } from 'react'
import { fmtDayLocal, fmtInt } from '@/app/admin/lib/format'
import type { AdminUserDetail } from '@/app/admin/lib/api'

/** Round up to a friendly axis maximum (1/2/5 x 10^n). */
function niceMax(v: number): number {
  if (v <= 0) return 1
  const mag = Math.pow(10, Math.floor(Math.log10(v)))
  for (const m of [1, 2, 5, 10]) {
    if (v <= m * mag) return m * mag
  }
  return 10 * mag
}

function fmtAxisTokens(v: number): string {
  if (v >= 1_000_000) return `${v / 1_000_000}M`
  if (v >= 1_000) return `${v / 1_000}k`
  return String(v)
}

/** 30-day stacked spend bars, on the series tokens: which key paid
 *  has no polarity, so semantic hues (accent = act, good = healthy)
 *  were the wrong vocabulary. Gridlines and axis values are labelled so a
 *  day's token count reads without hovering; the hover readout below stays
 *  as a bonus, not the only path to a number. */
export function SpendSparkline({
  rows,
}: {
  rows: AdminUserDetail['spend_by_day']
}) {
  const days = useMemo(() => {
    type Day = { owner: number; byo: number; unknown: number }
    const byDay = new Map<string, Day>()
    for (const r of rows) {
      const day = r.day.slice(0, 10)
      const cur = byDay.get(day) ?? { owner: 0, byo: 0, unknown: 0 }
      // A null key_source is a record that did not say whose key paid;
      // counting it as their own key asserted something nobody recorded.
      if (r.key_source === 'owner') cur.owner += r.tokens
      else if (r.key_source === 'byo') cur.byo += r.tokens
      else cur.unknown += r.tokens
      byDay.set(day, cur)
    }
    // Render a full 30-day axis so quiet days show as gaps, not compression.
    const out: Array<{ day: string } & Day> = []
    for (let i = 29; i >= 0; i--) {
      const d = new Date(Date.now() - i * 86400000)
      const key = d.toISOString().slice(0, 10)
      const v = byDay.get(key) ?? { owner: 0, byo: 0, unknown: 0 }
      out.push({ day: key, ...v })
    }
    return out
  }, [rows])

  const sum = (d: (typeof days)[number]) => d.owner + d.byo + d.unknown
  const max = niceMax(Math.max(1, ...days.map(sum)))
  const activeDays = days.filter((d) => sum(d) > 0)
  const anyUnknown = days.some((d) => d.unknown > 0)
  const firstActive = activeDays[0]?.day ?? null
  const [hover, setHover] = useState<number | null>(null)
  const W = 30 * 10
  const H = 64
  // Interior gridlines only; 0 is the chart's own floor and gets a label
  // with no line to draw on top of it.
  const gridTicks = [max, max / 2]

  return (
    <div>
      <div className="flex gap-2">
        {/* Axis labels render as HTML, not inside the SVG's coordinate
            space: this chart stretches non-uniformly to fill its width
            (preserveAspectRatio="none"), which would smear <text> glyphs
            sideways. A horizontal <line> is unaffected by that stretch, so
            gridlines stay inside the SVG below. */}
        <div className="relative h-16 w-8 shrink-0 text-right text-[10px] text-[var(--x-ash)] tabular-nums">
          {gridTicks.map((v) => (
            <span
              key={v}
              className="absolute right-0 -translate-y-1/2"
              style={{ top: `${H - (v / max) * H}px` }}
            >
              {fmtAxisTokens(v)}
            </span>
          ))}
          <span className="absolute right-0 bottom-0 translate-y-1/2">0</span>
        </div>
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="h-16 min-w-0 flex-1"
          preserveAspectRatio="none"
          onMouseLeave={() => setHover(null)}
          role="img"
          aria-label="Tokens per day, last 30 days"
        >
          {gridTicks.map((v) => (
            <line
              key={v}
              x1={0}
              y1={H - (v / max) * H}
              x2={W}
              y2={H - (v / max) * H}
              className="stroke-[var(--x-hair)]"
              strokeWidth={0.5}
            />
          ))}
          {days.map((d, i) => {
            const total = sum(d)
            const h = Math.max(total > 0 ? 2 : 0, (total / max) * (H - 4))
            const hOwner = total > 0 ? (d.owner / total) * h : 0
            const hUnknown = total > 0 ? (d.unknown / total) * h : 0
            return (
              <g
                key={d.day}
                onMouseEnter={() => setHover(i)}
                // Tap pins the readout: hover does not exist on a phone.
                onClick={() => setHover(i)}
                className="cursor-pointer"
              >
                <rect
                  x={i * 10}
                  y={0}
                  width={10}
                  height={H}
                  fill="transparent"
                />
                {total === 0 && (
                  <rect
                    x={i * 10 + 2}
                    y={H - 1}
                    width={6}
                    height={1}
                    className="fill-[var(--x-smoke)]"
                  />
                )}
                <rect
                  x={i * 10 + 2}
                  y={H - h}
                  width={6}
                  height={hUnknown}
                  className="fill-[var(--x-smoke)]"
                />
                <rect
                  x={i * 10 + 2}
                  y={H - h + hUnknown}
                  width={6}
                  height={h - hOwner - hUnknown}
                  className={
                    hover === i
                      ? 'fill-[var(--x-series-2)]'
                      : 'fill-[var(--x-series-2)]/60'
                  }
                />
                <rect
                  x={i * 10 + 2}
                  y={H - hOwner}
                  width={6}
                  height={hOwner}
                  className={
                    hover === i
                      ? 'fill-[var(--x-series-1)]'
                      : 'fill-[var(--x-series-1)]/55'
                  }
                />
              </g>
            )
          })}
        </svg>
      </div>
      <div className="mt-1 flex items-center gap-3 text-[11px] text-[var(--x-slate)]">
        {hover !== null ? (
          <span className="tabular-nums">
            {fmtDayLocal(days[hover].day)} · shared {fmtInt(days[hover].owner)}{' '}
            · own {fmtInt(days[hover].byo)}
            {days[hover].unknown > 0 &&
              ` · unattributed ${fmtInt(days[hover].unknown)}`}{' '}
            tokens
          </span>
        ) : (
          <>
            <span className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-sm bg-[var(--x-series-1)]/55" />
              shared key
            </span>
            <span className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-sm bg-[var(--x-series-2)]/60" />
              own key
            </span>
            {anyUnknown && (
              <span className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-sm bg-[var(--x-smoke)]" />
                unattributed
              </span>
            )}
            {firstActive !== null && activeDays.length <= 3 && (
              <span className="text-[var(--x-ash)]">
                usage data starts {fmtDayLocal(firstActive)}
              </span>
            )}
          </>
        )}
      </div>
    </div>
  )
}
