'use client'

import { useCallback, useEffect, useState } from 'react'
import { Play } from 'lucide-react'
import { toast } from 'sonner'
import type {
  ManagedBoardRun,
  ManagedBoardRunResult,
} from '@/app/admin/lib/api'
import {
  Btn,
  DrawerSection,
  EmptyText,
  Field,
  FieldGrid,
  LoadState,
  Meter,
  Notice,
  RefreshButton,
  Skeleton,
  Tag,
  taskTone,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import { BusyLabel } from './busy-label'
import { type ApiError, req } from './request'
import { BASE_PATH } from '@/lib/base-path'

export function RunPanel({ boardId }: { boardId: number }) {
  const [run, setRun] = useState<ManagedBoardRun | null | undefined>(undefined)
  const [failed, setFailed] = useState(false)
  const [running, setRunning] = useState(false)
  const [runStarted, setRunStarted] = useState<ManagedBoardRunResult | null>(
    null,
  )
  const [runError, setRunError] = useState<string | null>(null)

  const loadLatest = useCallback(() => {
    setFailed(false)
    req<{ run: ManagedBoardRun | null }>(
      `${BASE_PATH}/admin/api/managed-boards/${boardId}/runs-latest`,
    )
      .then((d) => setRun(d.run))
      .catch(() => setFailed(true))
  }, [boardId])

  useEffect(() => {
    setRun(undefined)
    setRunStarted(null)
    setRunError(null)
    loadLatest()
  }, [boardId, loadLatest])

  const onRun = useCallback(() => {
    setRunning(true)
    setRunError(null)
    req<ManagedBoardRunResult>(
      `${BASE_PATH}/admin/api/managed-boards/${boardId}/run`,
      { method: 'POST' },
    )
      .then((d) => {
        setRunStarted(d)
        toast.success('Run started.')
        loadLatest()
      })
      .catch((e: ApiError) => {
        // 409 here is an active-run conflict, not a stale-config one: the
        // board's fields are unaffected, so only this panel needs to say
        // so, verbatim, never as a generic "could not run".
        setRunError(e.message)
      })
      .finally(() => setRunning(false))
  }, [boardId, loadLatest])

  return (
    <DrawerSection label="Run">
      <div className="flex flex-wrap items-center gap-2">
        <Btn variant="outline" size="sm" disabled={running} onClick={onRun}>
          <Play className="h-3.5 w-3.5" strokeWidth={1.5} />
          <BusyLabel busy={running} idle="Run now" active="Starting…" />
        </Btn>
        <RefreshButton onClick={loadLatest} />
      </div>

      {runError && (
        <Notice tone="danger" className="mt-2">
          {runError}
        </Notice>
      )}
      {runStarted && (
        <Notice tone="accent" className="mt-2">
          Task {runStarted.task_id}: reserved{' '}
          {fmtInt(runStarted.reserved_tokens)} tokens for{' '}
          {fmtInt(runStarted.candidate_count)} candidate
          {runStarted.candidate_count === 1 ? '' : 's'}.
        </Notice>
      )}

      <div className="mt-3">
        {failed && <LoadState state="error" noun="the latest run" />}
        {!failed && run === undefined && (
          // The loaded run's shape: tag line, meter, then the five Fields.
          <div className="space-y-2" aria-hidden>
            <Skeleton className="h-5 w-48" />
            <Skeleton className="h-9 w-full" />
            <FieldGrid cols={3}>
              {Array.from({ length: 5 }).map((_, i) => (
                <div key={i}>
                  <Skeleton className="h-3 w-16" />
                  <Skeleton className="mt-1 h-5 w-24" />
                </div>
              ))}
            </FieldGrid>
          </div>
        )}
        {!failed && run === null && (
          <EmptyText>No runs yet for this board.</EmptyText>
        )}
        {!failed && run && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Tag tone={taskTone(run.status)}>{run.status}</Tag>
              <span className="text-xs text-[var(--x-slate)]">
                snapshot revision {run.snapshot_revision}
              </span>
            </div>
            {run.error && <Notice tone="danger">{run.error}</Notice>}
            {run.progress &&
              typeof run.progress.done === 'number' &&
              typeof run.progress.total === 'number' && (
                <Meter
                  value={run.progress.done}
                  max={run.progress.total}
                  label={run.progress.label ?? 'Progress'}
                  right={`${fmtInt(run.progress.done)} / ${fmtInt(run.progress.total)}`}
                />
              )}
            {run.progress?.label &&
              (typeof run.progress.done !== 'number' ||
                typeof run.progress.total !== 'number') && (
                <p className="text-sm text-[var(--x-slate)]">
                  {run.progress.label}
                </p>
              )}
            <FieldGrid cols={3}>
              <Field
                label="Queued"
                value={run.created_at ? fmtDateTime(run.created_at) : ''}
              />
              <Field
                label="Started"
                value={run.started_at ? fmtDateTime(run.started_at) : ''}
              />
              <Field
                label="Finished"
                value={run.finished_at ? fmtDateTime(run.finished_at) : ''}
              />
              <Field label="Requested model" value={run.requested_model} />
              <Field
                label="Reserved tokens"
                value={fmtInt(run.reserved_tokens)}
              />
            </FieldGrid>
          </div>
        )}
      </div>
    </DrawerSection>
  )
}
