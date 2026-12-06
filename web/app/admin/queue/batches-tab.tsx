'use client'

import { Fragment, useCallback, useEffect, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import {
  Btn,
  EmptyText,
  ExtLink,
  labelType,
  Ledger,
  LedgerHead,
  LoadState,
  quietLink,
  sortRows,
  statusTone,
  TableSkeleton,
  Tag,
  Td,
  Th,
  ToolbarRow,
  Tr,
  type SortState,
} from '@/app/admin/ui/kit'
import {
  fmtAge,
  fmtCost,
  fmtDateTime,
  fmtInt,
  humanize,
} from '@/app/admin/lib/format'
import type { AdminBatch, BatchJobRow } from '@/app/admin/lib/api'
import { cn } from '@/lib/utils'
import { BASE_PATH } from '@/lib/base-path'

const BATCH_TERMINAL = new Set(['completed', 'failed', 'expired', 'cancelled'])

function batchTone(status: string): 'good' | 'danger' | 'live' | 'quiet' {
  if (status === 'completed') return 'good'
  if (status === 'failed' || status === 'expired') return 'danger'
  if (status === 'cancelled') return 'quiet'
  return 'live'
}

/**
 * Provider batch jobs. ai_batches status is the truth for batch state
 * (batches reattach across worker restarts), so the task column is
 * context, not status. Pending prominent, history below.
 */
export function BatchesTab({
  user,
  tick,
  onOpenTask,
}: {
  /** User ids to narrow to, through the batch's task (job-scripts #362). */
  user: string[]
  tick: number
  onOpenTask: (taskId: string) => void
}) {
  const [batches, setBatches] = useState<AdminBatch[] | null>(null)
  const [histSort, setHistSort] = useState<SortState | null>(null)
  const [failed, setFailed] = useState(false)
  // Drill-down: per-job verdicts and token cost behind one batch.
  const [openBatch, setOpenBatch] = useState<string | null>(null)
  const [batchJobs, setBatchJobs] = useState<BatchJobRow[] | null>(null)
  const [batchJobsTotal, setBatchJobsTotal] = useState<number | null>(null)
  const [batchJobsHasMore, setBatchJobsHasMore] = useState(false)
  const [batchJobsLoadingMore, setBatchJobsLoadingMore] = useState(false)
  // A failed drill-down set [], which renders as "this batch produced no
  // verdicts": a load failure reading as a fact about the batch.
  const [batchJobsFailed, setBatchJobsFailed] = useState(false)
  // Stable string key for the effect below: `user` is a fresh array each
  // render (job-scripts #362's multi-select), so depending on it directly
  // would either re-run the effect every render or, left off entirely,
  // leave the fetch stuck on whichever user filter was active on the last
  // task event or manual refresh.
  const userKey = user.join(',')
  const fetchBatchPage = useCallback((pbid: string, offset: number) => {
    return fetch(
      `${BASE_PATH}/admin/api/batches/${encodeURIComponent(pbid)}?offset=${offset}`,
      { cache: 'no-store' },
    )
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(
        (d: { rows: BatchJobRow[]; total?: number; has_more?: boolean }) => {
          setBatchJobs((prev) =>
            offset === 0 || prev === null
              ? (d.rows ?? [])
              : [...prev, ...(d.rows ?? [])],
          )
          setBatchJobsTotal(typeof d.total === 'number' ? d.total : null)
          setBatchJobsHasMore(Boolean(d.has_more))
        },
      )
  }, [])
  const drill = useCallback(
    (pbid: string) => {
      if (openBatch === pbid) {
        setOpenBatch(null)
        return
      }
      setOpenBatch(pbid)
      setBatchJobs(null)
      setBatchJobsTotal(null)
      setBatchJobsHasMore(false)
      setBatchJobsFailed(false)
      fetchBatchPage(pbid, 0).catch(() => setBatchJobsFailed(true))
    },
    [openBatch, fetchBatchPage],
  )
  useEffect(() => {
    fetch(
      `${BASE_PATH}/admin/api/batches?hours=72${userKey ? `&user=${encodeURIComponent(userKey)}` : ''}`,
      { cache: 'no-store' },
    )
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d: { rows: AdminBatch[] }) => {
        setBatches(Array.isArray(d.rows) ? d.rows : [])
        setFailed(false)
      })
      .catch(() => {
        setBatches((prev) => prev ?? [])
        setFailed(true)
      })
  }, [tick, userKey])

  const pending = (batches ?? []).filter((b) => !BATCH_TERMINAL.has(b.status))
  const history = (batches ?? []).filter((b) => BATCH_TERMINAL.has(b.status))

  const row = (b: AdminBatch, isPending: boolean) => {
    const pct =
      b.requests > 0 ? Math.round((b.completed / b.requests) * 100) : 0
    const expandable = Boolean(b.provider_batch_id)
    const open = openBatch !== null && openBatch === b.provider_batch_id
    return (
      <Fragment key={b.id}>
        <tr
          onClick={() => expandable && drill(b.provider_batch_id!)}
          className={`h-11 border-b border-[var(--x-hair)] last:border-0 ${expandable ? 'cursor-pointer hover:bg-[var(--x-wash)]' : ''}`}
        >
          <Td className="pl-3">
            {expandable && (
              <ChevronRight
                className={`h-3.5 w-3.5 text-[var(--x-ash)] transition-transform ${open ? 'rotate-90' : ''}`}
                strokeWidth={1.5}
              />
            )}
          </Td>
          <Td mono className="text-[var(--x-slate)] tabular-nums">
            {b.id}
          </Td>
          <Td className="text-xs">
            {humanize(b.purpose)}
            {b.model && (
              <span className="ml-1.5 font-mono text-[var(--x-ash)]">
                {b.model}
              </span>
            )}
          </Td>
          <Td>
            <Tag tone={batchTone(b.status)}>{b.status}</Tag>
          </Td>
          <Td>
            {isPending ? (
              <span className="flex items-center gap-2">
                <span className="h-1 w-16 overflow-hidden rounded-full bg-[var(--x-wash)]">
                  <span
                    className="block h-full rounded-full bg-[var(--x-good)] transition-[width] duration-500"
                    style={{ width: `${pct}%` }}
                  />
                </span>
                <span className="text-xs text-[var(--x-slate)] tabular-nums">
                  {fmtInt(b.completed)}/{fmtInt(b.requests)}
                </span>
              </span>
            ) : (
              <span className="text-xs text-[var(--x-slate)] tabular-nums">
                {fmtInt(b.completed)}/{fmtInt(b.requests)}
                {b.failed_count > 0 && (
                  <span className="text-[var(--x-danger)]">
                    {' '}
                    · {fmtInt(b.failed_count)} failed
                  </span>
                )}
              </span>
            )}
          </Td>
          <Td num nowrap className="text-xs text-[var(--x-slate)]">
            {isPending
              ? b.est_tokens != null
                ? `~${fmtInt(b.est_tokens)} enqueued`
                : ''
              : b.input_tokens != null || b.output_tokens != null
                ? `${fmtInt(b.input_tokens ?? 0)} in · ${fmtInt(b.output_tokens ?? 0)} out`
                : ''}
          </Td>
          <Td num nowrap className="text-xs">
            {b.est_cost_usd != null ? fmtCost(b.est_cost_usd) : ''}
          </Td>
          <Td num nowrap className="text-xs text-[var(--x-slate)]">
            {isPending
              ? `${fmtAge(b.submitted_at)} ago`
              : b.completed_at
                ? fmtDateTime(b.completed_at)
                : b.submitted_at
                  ? fmtDateTime(b.submitted_at)
                  : ''}
          </Td>
          <Td num>
            {b.task_id !== null && (
              <button
                type="button"
                className={`text-xs text-[var(--x-slate)] hover:text-[var(--x-ink)] ${quietLink}`}
                onClick={(e) => {
                  e.stopPropagation()
                  onOpenTask(String(b.task_id))
                }}
              >
                task {b.task_id}
                {b.task_status ? ` · ${b.task_status}` : ''}
              </button>
            )}
          </Td>
        </tr>
        {open && (
          <tr className="border-b border-[var(--x-hair)] bg-[var(--x-wash)]/60">
            <Td colSpan={9} className="px-6 py-3">
              {batchJobsFailed && (
                <LoadState state="error" noun="this batch's verdicts" />
              )}
              {batchJobs === null && !batchJobsFailed && (
                <p className="text-xs text-[var(--x-ash)]">loading jobs…</p>
              )}
              {batchJobs !== null &&
                batchJobs.length === 0 &&
                !batchJobsFailed && (
                  <p className="text-xs text-[var(--x-ash)]">
                    {b.purpose === 'comp'
                      ? 'Comp extraction writes results to the job record, not per-job verdicts, so a comp batch never has detail here.'
                      : 'No per-job detail recorded for this batch.'}
                  </p>
                )}
              {batchJobs !== null && batchJobs.length > 0 && (
                <div>
                  <Ledger minW={760}>
                    <LedgerHead>
                      <Th>Job</Th>
                      <Th>Source</Th>
                      <Th>Verdict</Th>
                      <Th right>Prompt</Th>
                      <Th right>Output</Th>
                      <Th right>Cost</Th>
                      <Th right>When</Th>
                    </LedgerHead>
                    <tbody>
                      {batchJobs.map((j) => (
                        <Tr key={j.id} dense>
                          <Td>
                            {j.url ? (
                              <ExtLink
                                href={j.url}
                                title={j.job_title ?? undefined}
                                className={`block truncate text-xs text-[var(--x-ink)] ${quietLink}`}
                              >
                                {j.company ?? j.url}
                                {j.job_title && (
                                  <span className="text-[var(--x-slate)]">
                                    {' '}
                                    · {j.job_title}
                                  </span>
                                )}
                              </ExtLink>
                            ) : (
                              <span className="text-xs">{j.company ?? ''}</span>
                            )}
                          </Td>
                          <Td mono className="text-[var(--x-slate)]">
                            {j.source ?? ''}
                          </Td>
                          <Td>
                            <span className="flex items-center gap-1.5">
                              <Tag tone={statusTone(j.status)}>
                                {j.status ?? ''}
                              </Tag>
                              <span className="text-xs text-[var(--x-ash)]">
                                {j.check_type}
                              </span>
                            </span>
                          </Td>
                          <Td num className="text-xs">
                            {fmtInt(j.prompt_tokens)}
                          </Td>
                          <Td num className="text-xs">
                            {fmtInt(j.completion_tokens)}
                          </Td>
                          <Td num className="text-xs">
                            {j.est_cost_usd != null
                              ? fmtCost(j.est_cost_usd)
                              : ''}
                          </Td>
                          <Td
                            num
                            nowrap
                            className="text-xs text-[var(--x-slate)]"
                          >
                            {j.created_at ? fmtDateTime(j.created_at) : ''}
                          </Td>
                        </Tr>
                      ))}
                    </tbody>
                  </Ledger>
                  {/* Paged: comp/clearance batches run to hundreds of
                      requests. */}
                  {(batchJobsHasMore || batchJobsTotal !== null) && (
                    <div className="flex items-center justify-between gap-2 border-t border-[var(--x-hair)] px-4 py-2">
                      <span className="text-xs text-[var(--x-slate)] tabular-nums">
                        {batchJobsTotal !== null
                          ? `${fmtInt(batchJobs.length)} of ${fmtInt(batchJobsTotal)} verdicts`
                          : `${fmtInt(batchJobs.length)} verdicts`}
                      </span>
                      {batchJobsHasMore && openBatch !== null && (
                        <Btn
                          variant="ghost"
                          size="sm"
                          disabled={batchJobsLoadingMore}
                          onClick={() => {
                            setBatchJobsLoadingMore(true)
                            fetchBatchPage(openBatch, batchJobs.length)
                              .catch(() => setBatchJobsFailed(true))
                              .finally(() => setBatchJobsLoadingMore(false))
                          }}
                        >
                          Load more
                        </Btn>
                      )}
                    </div>
                  )}
                </div>
              )}
            </Td>
          </tr>
        )}
      </Fragment>
    )
  }

  return (
    <>
      <ToolbarRow className="justify-between">
        <p className="text-xs text-[var(--x-slate)]">
          Grouped AI calls waiting at the provider. Batch state here is the
          truth; the owning task can restart and reattach without resubmitting.
        </p>
        {batches !== null && batches.length > 0 && (
          <span className="max-w-full text-right text-xs text-[var(--x-slate)] tabular-nums">
            window:{' '}
            {fmtInt(batches.reduce((a, b) => a + (b.input_tokens ?? 0), 0))} in
            · {fmtInt(batches.reduce((a, b) => a + (b.output_tokens ?? 0), 0))}{' '}
            out ·{' '}
            {fmtCost(batches.reduce((a, b) => a + (b.est_cost_usd ?? 0), 0))}
          </span>
        )}
      </ToolbarRow>
      {failed && <LoadState state="error" noun="batches" />}
      {batches === null && !failed && <TableSkeleton rows={6} cols={6} />}
      {batches !== null && batches.length === 0 && !failed && (
        <EmptyText>No batch jobs in the last 72 hours.</EmptyText>
      )}
      {pending.length > 0 && (
        <Ledger minW={720}>
          <LedgerHead>
            <td className="w-8" />
            <Th>Id</Th>
            <Th>Purpose</Th>
            <Th>Status</Th>
            <Th>Progress</Th>
            <Th right>Tokens</Th>
            <Th right>Cost</Th>
            <Th right>Submitted</Th>
            <Th right>Task</Th>
          </LedgerHead>
          <tbody>{pending.map((b) => row(b, true))}</tbody>
        </Ledger>
      )}
      {history.length > 0 && (
        <>
          <div
            className={cn(
              'border-t border-[var(--x-hair)] bg-[var(--x-wash)] px-4 py-1.5',
              labelType,
            )}
          >
            History
          </div>
          <Ledger minW={720}>
            <LedgerHead>
              <td className="w-8" />
              <Th>Id</Th>
              <Th sortKey="purpose" sort={histSort} onSort={setHistSort}>
                Purpose
              </Th>
              <Th sortKey="status" sort={histSort} onSort={setHistSort}>
                Status
              </Th>
              <Th>Results</Th>
              <Th
                right
                sortKey="tokens"
                sort={histSort}
                onSort={setHistSort}
                defaultDir="desc"
              >
                Tokens
              </Th>
              <Th
                right
                sortKey="cost"
                sort={histSort}
                onSort={setHistSort}
                defaultDir="desc"
              >
                Cost
              </Th>
              <Th
                right
                sortKey="finished"
                sort={histSort}
                onSort={setHistSort}
                defaultDir="desc"
              >
                Finished
              </Th>
              <Th right>Task</Th>
            </LedgerHead>
            <tbody>
              {sortRows(history, histSort, (b, key) =>
                key === 'tokens'
                  ? (b.input_tokens ?? 0) + (b.output_tokens ?? 0)
                  : key === 'cost'
                    ? (b.est_cost_usd ?? null)
                    : key === 'finished'
                      ? (b.completed_at ?? b.updated_at ?? null)
                      : (b[key as 'purpose' | 'status'] ?? null),
              ).map((b) => row(b, false))}
            </tbody>
          </Ledger>
        </>
      )}
    </>
  )
}
