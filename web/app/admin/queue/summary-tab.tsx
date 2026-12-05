'use client'

import { useMemo, useState } from 'react'
import {
  Ledger,
  LedgerHead,
  quietLink,
  sortRows,
  Td,
  Th,
  Tr,
  type SortState,
} from '@/app/admin/ui/kit'
import { fmtInt, humanize } from '@/app/admin/lib/format'

/** Fallback order for an API that does not serve `statuses`. */
export const SUMMARY_STATUSES = [
  'pending',
  'waiting',
  'running',
  'awaiting_batch',
  'done',
  'failed',
  'cancelled',
]

/**
 * One line answering the two-second question ("is anything failing?"):
 * totals per status across every kind, failures crimson and clickable,
 * with the full kind-by-status breakdown one click away on its own tab.
 */
export function SummaryStrip({
  summary,
  statuses,
  onPickStatus,
  onBreakdown,
}: {
  summary: Array<{ kind: string; status: string; count: number }>
  /** The vocabulary in lifecycle order (served, or the fallback). */
  statuses: readonly string[]
  onPickStatus: (status: string) => void
  onBreakdown: () => void
}) {
  const totals = new Map<string, number>()
  for (const s of summary) {
    totals.set(s.status, (totals.get(s.status) ?? 0) + s.count)
  }
  // Every status the summary carries renders, known order first, so a
  // status this build never heard of still shows.
  const known = statuses.filter((st) => (totals.get(st) ?? 0) > 0)
  const unknown = [...totals.keys()].filter((st) => !statuses.includes(st))
  const order = [...known, ...unknown.sort()]
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-[var(--x-hair)] px-4 py-2 text-sm">
      {order.map((st) => {
        const n = totals.get(st) ?? 0
        return (
          <button
            key={st}
            type="button"
            title={`Show ${humanize(st)} tasks`}
            onClick={() => onPickStatus(st)}
            className={`tabular-nums ${
              st === 'failed'
                ? `text-[var(--x-danger)] ${quietLink}`
                : st === 'running'
                  ? `text-[var(--x-ink)] ${quietLink}`
                  : `text-[var(--x-slate)] ${quietLink}`
            }`}
          >
            {fmtInt(n)} {humanize(st)}
          </button>
        )
      })}
      <button
        type="button"
        onClick={onBreakdown}
        className={`ml-auto text-xs text-[var(--x-ash)] ${quietLink}`}
      >
        breakdown by kind
      </button>
    </div>
  )
}

/**
 * The queue summary as a kind-by-status matrix instead of a wall of pills:
 * one row per task kind, one column per status, so "what exists" reads down
 * the left edge and "what is failing" lines up in a single column. Default
 * sort floats broken kinds to the top; every count filters the table below.
 */
export function SummaryMatrix({
  summary,
  statuses,
  onPick,
}: {
  summary: Array<{ kind: string; status: string; count: number }>
  statuses: readonly string[]
  onPick: (kind: string, status: string | null) => void
}) {
  const [sort, setSort] = useState<SortState | null>({
    key: 'failed',
    dir: 'desc',
  })
  const rows = useMemo(() => {
    const byKind = new Map<string, Record<string, number>>()
    for (const s of summary) {
      const r = byKind.get(s.kind) ?? {}
      r[s.status] = (r[s.status] ?? 0) + s.count
      byKind.set(s.kind, r)
    }
    // Pre-sorted by kind so the primary sort's ties stay alphabetical.
    const base = [...byKind.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([kind, counts]) => ({ kind, counts }))
    return sortRows(base, sort, (r, key) =>
      key === 'kind' ? r.kind : (r.counts[key] ?? 0),
    )
  }, [summary, sort])

  const toneFor = (status: string): string =>
    status === 'failed'
      ? 'text-[var(--x-danger)]'
      : status === 'done'
        ? 'text-[var(--x-good)]'
        : status === 'running'
          ? 'text-[var(--x-ink)]'
          : 'text-[var(--x-slate)]'

  return (
    <div className="border-b border-[var(--x-hair)]">
      <Ledger minW={560}>
        <LedgerHead>
          <Th sortKey="kind" sort={sort} onSort={setSort}>
            Kind
          </Th>
          {statuses.map((st) => (
            <Th
              key={st}
              right
              className="w-24"
              sortKey={st}
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              {humanize(st)}
            </Th>
          ))}
        </LedgerHead>
        <tbody>
          {rows.map(({ kind, counts }) => (
            <Tr key={kind} dense>
              <Td>
                <button
                  type="button"
                  title={`Show all ${kind} tasks`}
                  onClick={() => onPick(kind, null)}
                  className={`text-[13px] text-[var(--x-ink)] ${quietLink}`}
                >
                  {humanize(kind)}
                </button>
              </Td>
              {statuses.map((st) => {
                const n = counts[st] ?? 0
                return (
                  <Td key={st} num>
                    {n === 0 ? (
                      <span className="text-[var(--x-smoke)]">–</span>
                    ) : (
                      <button
                        type="button"
                        title={`Show ${humanize(st)} ${kind} tasks`}
                        onClick={() => onPick(kind, st)}
                        className={`${toneFor(st)} ${quietLink}`}
                      >
                        {fmtInt(n)}
                      </button>
                    )}
                  </Td>
                )
              })}
            </Tr>
          ))}
        </tbody>
      </Ledger>
    </div>
  )
}
