'use client'

import { useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import {
  Ledger,
  LedgerHead,
  ConnectionFooter,
  LoadState,
  Menu,
  quietLink,
  SubLine,
  TableSkeleton,
  Td,
  Th,
  Toolbar,
  Tr,
  useListWindow,
} from '../ui/kit'
import { fmtDateTime, fmtInt } from '../lib/format'
import type { IngestSummaryReport } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * What the boards delivered (#322): one row per source over the window,
 * from the counts each pull leaves on its task, plus the catalog rows
 * that were new. A source that pulls green and delivers nothing is
 * visible here, which last_new_posting_at alone cannot show for a
 * mirror. Server-ordered by new_jobs desc; not re-sorted, because "who
 * delivered" is the question this tab answers.
 */
export function PullsTab() {
  const [report, setReport] = useState<IngestSummaryReport | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [hours, setHours] = useState(24)
  const [search, setSearch] = useState('')

  useEffect(() => {
    // Window flips race; a slow earlier response must not land over the
    // window the control now shows.
    let cancelled = false
    setState('loading')
    fetch(`${BASE_PATH}/admin/api/ingest-summary?hours=${hours}`, {
      cache: 'no-store',
    })
      .then((r) => {
        if (cancelled) return null
        if (r.status === 404) {
          setState('missing')
          return null
        }
        if (!r.ok) throw new Error(String(r.status))
        return r.json()
      })
      .then((d: IngestSummaryReport | null) => {
        if (!d || cancelled) return
        setReport({
          hours: d.hours,
          rows: Array.isArray(d.rows) ? d.rows : [],
          totals: d.totals,
        })
        setState('ok')
      })
      .catch(() => {
        if (!cancelled) setState('error')
      })
    return () => {
      cancelled = true
    }
  }, [hours])

  // Before the early returns: hooks run in one order every render.
  const q = search.trim().toLowerCase()
  const rows = useMemo(() => {
    const all = report?.rows ?? []
    return q === ''
      ? all
      : all.filter(
          (r) =>
            r.name.toLowerCase().includes(q) ||
            (r.company?.toLowerCase().includes(q) ?? false) ||
            r.groups.some((g) => g.toLowerCase().includes(q)),
        )
  }, [report, q])
  const window = useListWindow(rows)

  // The toolbar renders while the summary loads too, so the table is the
  // only thing that fills in.
  const toolbar = (
    <Toolbar
      search={search}
      onSearch={setSearch}
      placeholder="Search source, company, bundle…"
    >
      <Menu
        required
        label="Window"
        placeholder="window"
        value={String(hours)}
        options={[
          { value: '6', label: 'last 6 hours' },
          { value: '24', label: 'last 24 hours' },
          { value: '72', label: 'last 3 days' },
          { value: '168', label: 'last 7 days' },
        ]}
        onChange={(v) => v !== null && setHours(Number(v))}
      />
    </Toolbar>
  )

  if (state === 'missing')
    return <LoadState state="missing" noun="pull summary" />
  if (state === 'error') {
    return <LoadState state="error" noun="the pull summary" />
  }
  if (state === 'loading' || report === null) {
    return (
      <div className="rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)]">
        {toolbar}
        <TableSkeleton rows={8} cols={7} />
      </div>
    )
  }

  return (
    <div className="rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)]">
      {toolbar}
      <Ledger minW={880}>
        <LedgerHead>
          <Th>Source</Th>
          <Th right>Pulls</Th>
          <Th right>Failed</Th>
          <Th right>Fetched</Th>
          <Th right>Kept</Th>
          <Th right>New jobs</Th>
          <Th>Last pull</Th>
        </LedgerHead>
        <tbody>
          {window.rows.map((r) => (
            <Tr key={r.name}>
              <Td className="max-w-[220px] truncate font-mono text-xs">
                <Link
                  href={`/admin/sources?src=${encodeURIComponent(r.name)}`}
                  className={quietLink}
                >
                  {r.name}
                </Link>
                {/* Visible, not a title attribute: the employer is what
                    identifies a company board. */}
                {r.company && (
                  <SubLine className="truncate">{r.company}</SubLine>
                )}
              </Td>
              <Td num className="text-xs">
                {fmtInt(r.pulls)}
              </Td>
              <Td
                num
                className={`text-xs ${r.failed_pulls > 0 ? 'text-[var(--x-danger)]' : ''}`}
              >
                {fmtInt(r.failed_pulls)}
              </Td>
              <Td num className="text-xs">
                {fmtInt(r.fetched)}
              </Td>
              <Td num className="text-xs">
                {fmtInt(r.kept)}
              </Td>
              <Td num className="text-xs">
                {fmtInt(r.new_jobs)}
              </Td>
              <Td nowrap muted className="tabular-nums">
                {/* A state, not a missing value: zeros with a null
                    last_pull_at mean no pull happened in this window. */}
                {r.last_pull_at
                  ? fmtDateTime(r.last_pull_at)
                  : r.pulls === 0
                    ? 'no pull in this window'
                    : ''}
              </Td>
            </Tr>
          ))}
        </tbody>
        {q === '' && (
          <tfoot>
            <tr className="h-10 border-t border-[var(--x-hair)] bg-[var(--x-wash)]">
              <Td className="text-xs text-[var(--x-slate)]">
                Everything, this window
              </Td>
              <Td num className="text-xs">
                {fmtInt(report.totals.pulls)}
              </Td>
              <Td
                num
                className={`text-xs ${report.totals.failed_pulls > 0 ? 'text-[var(--x-danger)]' : ''}`}
              >
                {fmtInt(report.totals.failed_pulls)}
              </Td>
              <Td num className="text-xs">
                {fmtInt(report.totals.fetched)}
              </Td>
              <Td num className="text-xs">
                {fmtInt(report.totals.kept)}
              </Td>
              <Td num className="text-xs">
                {fmtInt(report.totals.new_jobs)}
              </Td>
              <Td />
            </tr>
          </tfoot>
        )}
      </Ledger>
      <ConnectionFooter
        list={window}
        noun="sources"
        empty={
          q !== ''
            ? 'No source matches.'
            : 'No sources reported in this window.'
        }
      />
    </div>
  )
}
