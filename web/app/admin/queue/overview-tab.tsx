'use client'

import { useEffect, useState } from 'react'
import {
  labelType,
  Ledger,
  LedgerHead,
  LoadState,
  Menu,
  Skeleton,
  TableSkeleton,
  Td,
  Th,
  ToolbarRow,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtAge, fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import type { QueueSummaryReport } from '@/app/admin/lib/api'
import { cn } from '@/lib/utils'
import { BASE_PATH } from '@/lib/base-path'

/** Minutes as a person says them: "38m", "5h 12m". */
function fmtMinutes(m: number): string {
  if (m < 60) return `${Math.round(m)}m`
  const h = Math.floor(m / 60)
  return `${h}h ${Math.round(m % 60)}m`
}

/**
 * The queue as numbers a person can act on (#322): what waits and for
 * how long per kind, who works and how fresh, what runs right now, and
 * the fleet's hourly throughput, which is what turns a pending count
 * into an ETA. Refetches on the same debounced live tick as everything
 * else on this page; no polling.
 */
export function OverviewTab({ tick }: { tick: number }) {
  const [report, setReport] = useState<QueueSummaryReport | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [hours, setHours] = useState(6)

  useEffect(() => {
    // Window flips race; a slow earlier response must not land over the
    // window the control now shows.
    let cancelled = false
    fetch(`${BASE_PATH}/admin/api/queue-summary?hours=${hours}`, {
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
      .then((d: QueueSummaryReport | null) => {
        if (!d || cancelled) return
        setReport({
          hours: d.hours,
          pending: Array.isArray(d.pending) ? d.pending : [],
          in_flight: Array.isArray(d.in_flight) ? d.in_flight : [],
          throughput: Array.isArray(d.throughput) ? d.throughput : [],
          workers: Array.isArray(d.workers) ? d.workers : [],
        })
        setState('ok')
      })
      .catch(() => {
        if (!cancelled) setState('error')
      })
    return () => {
      cancelled = true
    }
  }, [hours, tick])

  if (state === 'missing') {
    return (
      <div className="p-4">
        <LoadState state="missing" noun="queue overview" />
      </div>
    )
  }
  if (state === 'error') {
    return (
      <div className="p-4">
        <LoadState state="error" noun="the queue overview" />
      </div>
    )
  }
  if (state === 'loading' || report === null) {
    // The loaded layout's shell: the worker/window toolbar, then tables.
    return (
      <>
        <ToolbarRow className="justify-between">
          <Skeleton className="h-[26px] w-48" />
          <Skeleton className="h-8 w-32" />
        </ToolbarRow>
        <TableSkeleton rows={6} cols={4} />
      </>
    )
  }

  // Throughput arrives per worker per kind per hour; the table a person
  // reads first is per hour, workers and kinds summed.
  const byHour = new Map<string, { done: number; failed: number }>()
  for (const t of report.throughput) {
    const e = byHour.get(t.hour) ?? { done: 0, failed: 0 }
    e.done += t.done
    e.failed += t.failed
    byHour.set(t.hour, e)
  }
  const hoursRows = [...byHour.entries()].sort((a, b) => (a[0] < b[0] ? 1 : -1))

  return (
    <>
      <ToolbarRow className="justify-between">
        <div className="flex flex-wrap gap-2">
          {report.workers.map((w) => (
            <span
              key={w.name}
              className="flex items-center gap-2 rounded border border-[var(--x-hair)] bg-[var(--x-card)] px-2 py-1 text-xs"
            >
              <span
                className={`h-1.5 w-1.5 shrink-0 rounded-full ${w.fresh ? 'bg-[var(--x-good)]' : 'bg-[var(--x-danger)]'}`}
              />
              <span className="font-mono text-[var(--x-ink)]">{w.name}</span>
              {w.fresh ? (
                <span className="text-[var(--x-slate)]">
                  {w.current_task_id ? `on task ${w.current_task_id}` : 'idle'}
                </span>
              ) : (
                <span className="text-[var(--x-danger)]">
                  no heartbeat since{' '}
                  {w.last_seen ? fmtDateTime(w.last_seen) : 'startup'}
                </span>
              )}
            </span>
          ))}
          {report.workers.length === 0 && (
            <span className="text-xs text-[var(--x-danger)]">
              No workers have ever reported in.
            </span>
          )}
        </div>
        <Menu
          required
          label="Window"
          placeholder="window"
          value={String(hours)}
          options={[
            { value: '1', label: 'last hour' },
            { value: '6', label: 'last 6 hours' },
            { value: '24', label: 'last 24 hours' },
          ]}
          onChange={(v) => v !== null && setHours(Number(v))}
        />
      </ToolbarRow>

      <div className="grid grid-cols-1 gap-0 md:grid-cols-2 md:divide-x md:divide-[var(--x-hair)]">
        <div>
          <p className={cn('px-4 pt-3 pb-1', labelType)}>Waiting</p>
          {report.pending.length === 0 ? (
            <p className="px-4 py-3 text-sm text-[var(--x-good)]">
              Nothing is waiting.
            </p>
          ) : (
            <Ledger>
              <LedgerHead>
                <Th>Kind</Th>
                <Th right>Waiting</Th>
                <Th right>Oldest</Th>
              </LedgerHead>
              <tbody>
                {report.pending.map((p) => (
                  <Tr key={p.kind} dense>
                    <Td className="text-xs">{humanize(p.kind)}</Td>
                    <Td num className="text-xs">
                      {fmtInt(p.pending)}
                    </Td>
                    <Td num className="text-xs">
                      {fmtMinutes(p.oldest_minutes)}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Ledger>
          )}
        </div>
        <div>
          <p className={cn('px-4 pt-3 pb-1', labelType)}>Throughput per hour</p>
          {hoursRows.length === 0 ? (
            <p className="px-4 py-3 text-sm text-[var(--x-ash)]">
              Nothing finished in this window.
            </p>
          ) : (
            <Ledger>
              <LedgerHead>
                <Th>Hour</Th>
                <Th right>Done</Th>
                <Th right>Failed</Th>
              </LedgerHead>
              <tbody>
                {hoursRows.map(([hour, t]) => (
                  <Tr key={hour} dense>
                    <Td nowrap className="text-xs tabular-nums">
                      {fmtDateTime(hour)}
                    </Td>
                    <Td num className="text-xs">
                      {fmtInt(t.done)}
                    </Td>
                    <Td
                      num
                      className={`text-xs ${t.failed > 0 ? 'text-[var(--x-danger)]' : ''}`}
                    >
                      {fmtInt(t.failed)}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Ledger>
          )}
        </div>
      </div>

      <p
        className={cn(
          'border-t border-[var(--x-hair)] px-4 pt-3 pb-1',
          labelType,
        )}
      >
        Running now
      </p>
      {report.in_flight.length === 0 ? (
        <p className="px-4 py-3 text-sm text-[var(--x-ash)]">
          Nothing is running right now.
        </p>
      ) : (
        <Ledger minW={640}>
          <LedgerHead>
            <Th>Kind</Th>
            <Th>Source</Th>
            <Th>Worker</Th>
            <Th right>Progress</Th>
            <Th right>Started</Th>
          </LedgerHead>
          <tbody>
            {report.in_flight.map((t) => (
              <Tr key={t.id} dense>
                <Td className="text-xs">{humanize(t.kind)}</Td>
                <Td mono>{t.source ?? ''}</Td>
                <Td mono>{t.worker ?? ''}</Td>
                <Td num className="text-xs">
                  {t.progress && t.progress.total > 0
                    ? `${fmtInt(t.progress.done)}/${fmtInt(t.progress.total)}`
                    : ''}
                </Td>
                <Td num nowrap className="text-xs">
                  {fmtAge(t.started_at)} ago
                </Td>
              </Tr>
            ))}
          </tbody>
        </Ledger>
      )}
    </>
  )
}
