'use client'

import { useMemo } from 'react'
import Link from 'next/link'
import {
  Ledger,
  LedgerHead,
  Meter,
  quietLink,
  RowChevron,
  sortRows,
  SubLine,
  Td,
  Th,
  type SortState,
} from '../../ui/kit'
import { fmtDay, fmtInt } from '../../lib/format'
import type { PromptVersionInsight } from '../../lib/api'
import { drillHref } from './drill'
import {
  absentShare,
  identityOf,
  ownerLabel,
  readOf,
  rejectRate,
  shortIdentity,
  topReasons,
} from './version-reads'

export function VersionTable({
  rows,
  selected,
  onSelect,
  sort,
  onSort,
}: {
  rows: PromptVersionInsight[]
  selected: string | null
  onSelect: (hash: string | null) => void
  sort: SortState | null
  onSort: (s: SortState | null) => void
}) {
  const sorted = useMemo(
    () =>
      sortRows(rows, sort, (r, key) => {
        switch (key) {
          case 'name':
            return identityOf(r)
          case 'rejected':
            return r.totals.rejected
          case 'evaluated':
            return r.totals.evaluated
          case 'reject_rate':
            return rejectRate(r)
          case 'absent':
            return absentShare(r)
          case 'last_seen':
            return r.last_seen
          default:
            return null
        }
      }),
    [rows, sort],
  )

  return (
    <Ledger minW={960}>
      <LedgerHead>
        <Th sortKey="name" sort={sort} onSort={onSort}>
          Filter
        </Th>
        <Th
          right
          sortKey="evaluated"
          sort={sort}
          onSort={onSort}
          defaultDir="desc"
        >
          Decisions
        </Th>
        <Th
          right
          sortKey="reject_rate"
          sort={sort}
          onSort={onSort}
          defaultDir="desc"
        >
          Reject rate
        </Th>
        <Th>Top reasons</Th>
        <Th
          right
          sortKey="absent"
          sort={sort}
          onSort={onSort}
          defaultDir="desc"
        >
          On absent data
        </Th>
        <Th
          right
          // DESIGN.md reserves "Last seen" for user presence; this is the
          // most recent decision for a prompt VERSION, an aggregate, so it
          // reads as "Last activity" instead. The sort key stays last_seen:
          // that is the field name on the payload (PromptVersionInsight),
          // not a reader-facing label.
          sortKey="last_seen"
          sort={sort}
          onSort={onSort}
          defaultDir="desc"
        >
          Last activity
        </Th>
        <td className="w-8" />
      </LedgerHead>
      <tbody>
        {sorted.map((r) => {
          const t = r.totals
          const share = absentShare(r)
          const rate = rejectRate(r)
          const name = shortIdentity(r)
          const isSel = r.prompt_hash === selected
          return (
            <tr
              key={r.prompt_hash}
              onClick={() => onSelect(r.prompt_hash)}
              className={`group cursor-pointer border-b border-[var(--x-hair)] last:border-0 ${
                isSel ? 'bg-[var(--x-wash)]' : 'hover:bg-[var(--x-wash)]'
              }`}
            >
              {/* The cap sits on the inner block, not the cell: an auto
                    layout table sizes a cell to its content and treats the
                    cell's own max-width as advisory. */}
              <Td className="min-w-[18rem] py-2">
                <span className="block text-[var(--x-ink)]">
                  {name.primary}
                  {name.rest > 0 && (
                    <span className="text-[var(--x-ash)]">
                      {' '}
                      +{name.rest} more
                    </span>
                  )}
                </span>
                {/* The row's read: what this filter does with what it sees,
                    in one sentence, so the ledger answers the question a
                    breakdown only lets you compute. */}
                <span className="block text-xs leading-relaxed text-[var(--x-slate)]">
                  {readOf(r)}
                </span>
                <SubLine>
                  {ownerLabel(r.owner)}
                  <span className="font-mono">
                    {' '}
                    · {r.prompt_hash.slice(0, 12)}
                  </span>
                </SubLine>
              </Td>
              <Td num className="py-2">
                {fmtInt(t.evaluated)}
                <SubLine>{fmtInt(t.distinct_jobs_evaluated)} jobs</SubLine>
              </Td>
              <Td num className="py-2">
                {rate !== null && (
                  <>
                    <span className="tabular-nums">
                      {Math.round(rate * 100)}%
                    </span>
                    <SubLine>
                      {fmtInt(t.rejected)} of {fmtInt(t.evaluated)}
                    </SubLine>
                    <Meter
                      value={t.rejected}
                      max={t.evaluated}
                      className="w-16"
                      aria-label={`Rejection rate for ${name.primary}`}
                    />
                  </>
                )}
              </Td>
              <Td className="py-2">
                {/* The three reasons it cites most, each with its share of
                    the reasoned rejections; a chip drills to the rows. */}
                {r.sufficient && (
                  <span className="flex flex-wrap gap-1.5">
                    {topReasons(r).map((g) => (
                      <Link
                        key={g.key}
                        href={drillHref(r.prompt_hash, { group: g.key })}
                        onClick={(e) => e.stopPropagation()}
                        className={`text-xs whitespace-nowrap text-[var(--x-slate)] ${quietLink}`}
                      >
                        {g.label}{' '}
                        <span className="text-[var(--x-ash)] tabular-nums">
                          {Math.round(g.share * 100)}%
                        </span>
                      </Link>
                    ))}
                  </span>
                )}
              </Td>
              <Td num className="py-2">
                {/* Absent stays absent: an unmeasured row renders nothing
                      rather than a zero or a dash that reads as measured. */}
                {share !== null && (
                  <>
                    <span
                      className={
                        share >= 0.25 ? 'text-[var(--x-danger)]' : undefined
                      }
                    >
                      {Math.round(share * 100)}%
                    </span>
                    <SubLine>
                      {fmtInt(t.evidence_missing_decisions)} of{' '}
                      {fmtInt(t.rejected)}
                    </SubLine>
                  </>
                )}
              </Td>
              <Td num nowrap className="py-2">
                {r.last_seen && fmtDay(r.last_seen)}
              </Td>
              <RowChevron />
            </tr>
          )
        })}
      </tbody>
    </Ledger>
  )
}
