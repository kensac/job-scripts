'use client'

import { useEffect, useRef, useState } from 'react'
import { Ban, ChevronRight, RotateCcw, X } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  ConnectionFooter,
  fetchListJson,
  Skeleton,
  Tag,
  taskTone,
  Td,
  useConnection,
} from '@/app/admin/ui/kit'
import {
  errorMessage,
  fmtAge,
  fmtDateTime,
  fmtInt,
  humanize,
} from '@/app/admin/lib/format'
import type {
  AdminWorker,
  TaskChild,
  TaskChildren as TaskChildrenPage,
  TaskEvent,
  TaskHistory as TaskHistoryPage,
} from '@/app/admin/lib/api'
import { BASE_PATH } from '@/lib/base-path'

export interface QueueTask {
  id: string
  kind: string
  worker?: string | null
  /** A pull put back until its host's slot opens (job-scripts #384). */
  not_before?: string | null
  payload: Record<string, unknown> | null
  status: string
  attempts: number
  progress: { done: number; total: number; label?: string } | null
  error: string | null
  created_at: string | null
  started_at: string | null
  finished_at: string | null
  /** Served by presence (job-scripts #360). */
  cancellable?: boolean
  /** Ended and not below a parent: what a retry reaches. Absent on a row
   *  a live event wrote (canRetry). */
  retryable?: boolean
}

export interface QueueData {
  rows: QueueTask[]
  summary: Array<{ kind: string; status: string; count: number }>
  has_more?: boolean
  /** Echo of the applied list filters; present on an API that accepts
   *  comma lists, and the probe that turns the filters multi-select. */
  filters?: Record<string, string[]>
  /** The whole status vocabulary in lifecycle order, by presence. */
  statuses?: string[]
  /** The params this endpoint accepts as filters (job-scripts #362). */
  filterable?: string[]
}

function fmtTaskDuration(t: QueueTask): string {
  const start = t.started_at ? Date.parse(t.started_at) : NaN
  const end = t.finished_at ? Date.parse(t.finished_at) : Date.now()
  if (Number.isNaN(start)) return ''
  const s = Math.max(0, Math.round((end - start) / 1000))
  if (s < 60) return `${s}s`
  return `${Math.floor(s / 60)}m ${s % 60}s`
}

/** Fallback for rows an older API serves without `cancellable`. */
const CANCELLABLE = new Set(['pending', 'waiting', 'running', 'awaiting_batch'])
export const canCancel = (t: QueueTask) =>
  t.cancellable ?? CANCELLABLE.has(t.status)

/** Fallback for a row a live event wrote, which carries neither flag: the
 *  API's own rule (an ended task not below a parent), read off the row. A
 *  retry the API still refuses says why. */
const RETRYABLE = new Set(['failed', 'cancelled'])
export const canRetry = (t: QueueTask) =>
  t.retryable ??
  (RETRYABLE.has(t.status) && (t.payload?.parent_id ?? null) === null)

/** Inline progress: a thin bar with the count beside it, table-friendly. */
function ProgressCell({ t }: { t: QueueTask }) {
  if (
    (t.status !== 'running' && t.status !== 'waiting') ||
    !t.progress ||
    t.progress.total === 0
  ) {
    return null
  }
  const pct = Math.round(
    (t.progress.done / Math.max(1, t.progress.total)) * 100,
  )
  return (
    <span className="flex items-center gap-2">
      <span className="h-1 w-16 overflow-hidden rounded-full bg-[var(--x-wash)]">
        <span
          className="block h-full rounded-full bg-[var(--x-good)] transition-[width] duration-500"
          style={{ width: `${pct}%` }}
        />
      </span>
      <span className="text-xs text-[var(--x-slate)] tabular-nums">
        {t.progress.done}/{t.progress.total}
      </span>
    </span>
  )
}

/**
 * Live fleet strip: one chip per worker - alive and working (with
 * progress), alive and idle, or down. Refetches on task events.
 */
export function WorkersStrip({ tick }: { tick: number }) {
  const [workers, setWorkers] = useState<AdminWorker[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [forgotten, setForgotten] = useState<string[]>([])
  // A retired host's row stays until it is forgotten; the server refuses a
  // worker that is still heartbeating, so this only ever hides a dead one.
  const forget = (name: string) =>
    fetch(`${BASE_PATH}/admin/api/workers/${encodeURIComponent(name)}`, {
      method: 'DELETE',
    }).then((r) => {
      if (r.ok) setForgotten((f) => [...f, name])
    })
  useEffect(() => {
    fetch(`${BASE_PATH}/admin/api/workers`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d: { rows: AdminWorker[]; fleet_mode?: boolean }) => {
        // One worker is not a fleet: its chip says nothing the dashboard's
        // Workers figure does not, so the strip is left out.
        setWorkers(
          d.fleet_mode === false ? [] : Array.isArray(d.rows) ? d.rows : [],
        )
        setFailed(false)
      })
      .catch(() => setFailed(true))
  }, [tick])

  // On the page whose job is to say whether workers are alive, a down
  // workers endpoint must not look like "no workers exist".
  if (failed && workers === null) {
    return (
      <p className="border-b border-[var(--x-hair)] px-3 py-2 text-xs text-[var(--x-danger)]">
        Could not read the worker fleet; whether workers are alive is unknown
        right now.
      </p>
    )
  }
  // One chip-row placeholder while the fleet loads, so the toolbar and
  // table below do not drop a row when the chips arrive.
  if (workers === null) {
    return (
      <div className="border-b border-[var(--x-hair)] px-3 py-2">
        <Skeleton className="h-[26px] w-64" />
      </div>
    )
  }
  if (workers.length === 0) return null
  return (
    <div className="border-b border-[var(--x-hair)]">
      {/* A failed REFETCH with chips on screen: stale liveness presented
          as current is worse than an admitted gap, so the previous
          reading stays but says what it is. */}
      {failed && (
        <p className="px-3 pt-2 text-xs text-[var(--x-danger)]">
          The last fleet read failed; the chips below are the previous reading.
        </p>
      )}
      <div className="flex flex-wrap gap-2 px-3 py-2">
        {workers
          .filter((w) => !forgotten.includes(w.name))
          .map((w) => {
            const working = w.alive && w.task_kind !== null
            return (
              <span
                key={w.name}
                title={
                  w.alive
                    ? `${w.name} · heartbeat ${fmtAge(w.last_seen)} ago`
                    : `${w.name} · no heartbeat since ${w.last_seen ? fmtDateTime(w.last_seen) : 'startup'}`
                }
                className="flex items-center gap-2 rounded border border-[var(--x-hair)] bg-[var(--x-card)] px-2 py-1 text-xs"
              >
                <span
                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                    !w.alive
                      ? 'bg-[var(--x-danger)]'
                      : working
                        ? 'animate-pulse bg-[var(--x-good)]'
                        : 'bg-[var(--x-smoke)]'
                  }`}
                />
                <span className="font-mono text-[var(--x-ink)]">{w.name}</span>
                {!w.alive ? (
                  <>
                    <span className="text-[var(--x-danger)]">
                      down · {fmtAge(w.last_seen)}
                    </span>
                    <button
                      type="button"
                      onClick={() => forget(w.name)}
                      title={`Forget ${w.name}: remove it from the fleet list`}
                      aria-label={`Forget ${w.name}`}
                      className="text-[var(--x-ash)] hover:text-[var(--x-ink)]"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </>
                ) : working ? (
                  <span className="text-[var(--x-slate)]">
                    {w.task_kind}
                    {w.task_progress && w.task_progress.total > 0 && (
                      <span className="tabular-nums">
                        {' '}
                        {w.task_progress.done}/{w.task_progress.total}
                      </span>
                    )}
                    {(w.current_task_ids?.length ?? 0) > 1 && (
                      <span className="tabular-nums">
                        {' '}
                        +{(w.current_task_ids?.length ?? 1) - 1} more
                        {w.task_limit != null && ` · limit ${w.task_limit}`}
                      </span>
                    )}
                  </span>
                ) : (
                  <span className="text-[var(--x-ash)]">idle</span>
                )}
                <span className="text-[var(--x-ash)] tabular-nums">
                  {fmtInt(w.done_24h ?? 0)} done
                  {(w.failed_24h ?? 0) > 0 && (
                    <span className="text-[var(--x-danger)]">
                      {' '}
                      · {fmtInt(w.failed_24h ?? 0)} failed
                    </span>
                  )}{' '}
                  · 24h
                </span>
              </span>
            )
          })}
      </div>
    </div>
  )
}

/** How a step reads at a glance: an ending in its status colour, a step
 *  that put the task back (and so redid work) as a warning. */
function eventTone(
  event: string,
): 'quiet' | 'good' | 'live' | 'danger' | 'warn' {
  switch (event) {
    case 'done':
      return 'good'
    case 'failed':
      return 'danger'
    case 'claimed':
      return 'live'
    case 'requeued':
    case 'released':
    case 'reaped':
    case 'deferred':
    case 'retried':
      return 'warn'
    default:
      return 'quiet'
  }
}

/** What a step's detail says, in words (api.task_history names the keys). */
function eventDetail(e: TaskEvent): string[] {
  const d = e.detail ?? {}
  const said: string[] = []
  if (typeof d.not_before === 'string')
    said.push(`until ${fmtDateTime(d.not_before)}`)
  if (d.parent_id != null) said.push(`chunk of #${String(d.parent_id)}`)
  if (typeof d.dedupe_key === 'string') said.push(`key ${d.dedupe_key}`)
  if (typeof d.label === 'string') said.push(d.label)
  if (Array.isArray(d.batch_ids))
    said.push(`${fmtInt(d.batch_ids.length)} batches`)
  if (typeof d.error === 'string') said.push(d.error)
  if (d.retry != null) said.push(`retried as #${String(d.retry)}`)
  return said
}

/**
 * Every step the task took, oldest first: each claim, deferral, requeue,
 * release at a deploy and reap, which the row itself overwrites. Re-read
 * when the row's status or attempt moves, so an open history keeps up.
 */
function TaskHistory({ t, revision }: { t: QueueTask; revision: number }) {
  const history = useConnection<TaskEvent, TaskHistoryPage>({
    query: t.id,
    nodeKey: (e) => e.id,
    fetchPage: (after, first, signal) => {
      const q = new URLSearchParams({ first: String(first) })
      if (after) q.set('after', after)
      return fetchListJson(
        `${BASE_PATH}/admin/api/tasks/${encodeURIComponent(t.id)}/events?${q}`,
        signal,
      )
    },
  })
  const { liveRefresh } = history
  // An action taken here (a retry) is a step the row does not show.
  const step = `${t.status}:${t.attempts}:${revision}`
  const seen = useRef(step)
  useEffect(() => {
    if (seen.current === step) return
    seen.current = step
    liveRefresh()
  }, [step, liveRefresh])
  return (
    <div className="mt-3">
      <p className="text-[11px] tracking-wide text-[var(--x-ash)] uppercase">
        History
      </p>
      <ol className="mt-1 space-y-1">
        {history.nodes.map((e) => (
          <li
            key={e.id}
            className="flex flex-wrap items-baseline gap-x-2 text-xs text-[var(--x-slate)]"
          >
            <span className="w-36 shrink-0 tabular-nums">
              {fmtDateTime(e.at)}
            </span>
            <Tag tone={eventTone(e.event)}>{e.event}</Tag>
            {e.worker && <span className="font-mono">{e.worker}</span>}
            <span className="tabular-nums">attempt {e.attempt}</span>
            {eventDetail(e).map((part) => (
              <span
                key={part}
                className={`break-all ${e.event === 'failed' ? 'text-[var(--x-danger)]' : 'text-[var(--x-ink)]'}`}
              >
                {part}
              </span>
            ))}
          </li>
        ))}
      </ol>
      <ConnectionFooter
        list={history}
        noun="steps"
        empty="No steps recorded: this task was queued before its history was kept."
      />
    </div>
  )
}

/** How a status count reads in a sentence: "3 running". */
function statusCounts(statuses: Record<string, number>): string {
  return Object.entries(statuses)
    .map(([status, n]) => `${fmtInt(n)} ${status}`)
    .join(' · ')
}

/**
 * Every task below this one, read from the server (api.queue.children)
 * rather than gathered from whichever rows the queue happens to have
 * loaded: the tree's status as one word and as counts at any depth, the
 * tasks directly below it with what each last did, and a cancel that
 * reaches all of them at once. Says nothing for a task with nothing below
 * it. Re-read when the task's own row moves.
 */
function TaskTree({ t }: { t: QueueTask }) {
  const tree = useConnection<TaskChild, TaskChildrenPage>({
    query: t.id,
    nodeKey: (c) => c.id,
    fetchPage: (after, first, signal) => {
      const q = new URLSearchParams({ first: String(first) })
      if (after) q.set('after', after)
      return fetchListJson(
        `${BASE_PATH}/admin/api/tasks/${encodeURIComponent(t.id)}/children?${q}`,
        signal,
      )
    },
  })
  const { liveRefresh } = tree
  const moved = `${t.status}:${t.attempts}:${t.progress?.done ?? ''}`
  const seen = useRef(moved)
  useEffect(() => {
    if (seen.current === moved) return
    seen.current = moved
    liveRefresh()
  }, [moved, liveRefresh])
  const [cancelling, setCancelling] = useState(false)

  if (tree.status === 'loading') return <Skeleton className="mt-3 h-4 w-48" />
  if (tree.status === 'error' || tree.status === 'missing') {
    return (
      <p className="mt-3 text-xs text-[var(--x-danger)]">
        Could not read the tasks below this one
        {tree.failure ? `: ${tree.failure.message}` : '.'}
      </p>
    )
  }
  const page = tree.page
  if (!page || page.total_count === 0) return null
  const live = Object.entries(page.statuses).some(
    ([status, n]) => n > 0 && CANCELLABLE.has(status),
  )

  const cancelTree = async () => {
    setCancelling(true)
    try {
      const res = await fetch(
        `${BASE_PATH}/admin/api/tasks/${encodeURIComponent(t.id)}/cancel-tree`,
        { method: 'POST' },
      )
      const body = (await res.json().catch(() => null)) as {
        cancelled?: number[]
      } | null
      if (!res.ok) throw new Error(errorMessage(body) ?? `${res.status}`)
      const n = body?.cancelled?.length ?? 0
      toast.success(`Cancelled ${fmtInt(n)} task${n === 1 ? '' : 's'}.`)
      tree.refresh()
    } catch (e) {
      toast.error(
        `Could not cancel the tree; nothing changed. ${e instanceof Error ? e.message : ''}`,
      )
    } finally {
      setCancelling(false)
    }
  }

  return (
    <div className="mt-3">
      <p className="flex flex-wrap items-center gap-2 text-xs text-[var(--x-slate)]">
        <span className="text-[11px] tracking-wide text-[var(--x-ash)] uppercase">
          Below it
        </span>
        {page.status && <Tag tone={taskTone(page.status)}>{page.status}</Tag>}
        <span className="tabular-nums">{statusCounts(page.statuses)}</span>
        {live && (
          <ConfirmBtn
            variant="outline"
            size="sm"
            className="text-[var(--x-danger)]"
            disabled={cancelling}
            confirm="Cancel it and every live task below it?"
            onConfirm={() => void cancelTree()}
          >
            <Ban className="h-3.5 w-3.5" strokeWidth={1.5} />
            Cancel with everything below it
          </ConfirmBtn>
        )}
      </p>
      <ul className="mt-1 space-y-1">
        {tree.nodes.map((c) => (
          <li
            key={c.id}
            className="flex flex-wrap items-center gap-x-2 text-xs text-[var(--x-slate)]"
          >
            <Tag tone={taskTone(c.status)}>{c.status}</Tag>
            <span>
              {humanize(c.kind)} #{c.id}
            </span>
            {c.worker && <span className="font-mono">{c.worker}</span>}
            {c.last_step && (
              <span>
                {c.last_step.event} {fmtAge(c.last_step.at)} ago
              </span>
            )}
            {c.error && (
              <span className="break-all text-[var(--x-danger)]">
                {c.error}
              </span>
            )}
            {c.progress &&
              typeof c.progress.done === 'number' &&
              typeof c.progress.total === 'number' && (
                <span className="ml-auto tabular-nums">
                  {c.progress.done}/{c.progress.total}
                </span>
              )}
          </li>
        ))}
      </ul>
      <ConnectionFooter
        list={tree}
        noun="tasks"
        empty="Nothing is below this task."
      />
    </div>
  )
}

/**
 * What an admin can do to the open task: retry it when it ended. A retry
 * is a new task (api.task_admission.retry), so the outcome names it; a
 * refusal stays on screen in the API's words, with the task that already
 * holds the work when that is why.
 */
function TaskActions({
  t,
  onActed,
}: {
  t: QueueTask
  /** A step was recorded that the row itself does not show. */
  onActed: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [outcome, setOutcome] = useState<
    { retry: number } | { refused: string } | null
  >(null)
  if (!canRetry(t)) return null

  const retry = async () => {
    setBusy(true)
    try {
      const res = await fetch(
        `${BASE_PATH}/admin/api/tasks/${encodeURIComponent(t.id)}/retry`,
        { method: 'POST' },
      )
      const body = (await res.json().catch(() => null)) as {
        task_id?: number
      } | null
      if (res.ok && typeof body?.task_id === 'number') {
        setOutcome({ retry: body.task_id })
        toast.success(`Queued #${body.task_id} to retry #${t.id}.`)
        onActed()
      } else {
        setOutcome({
          refused: errorMessage(body) ?? `The server answered ${res.status}.`,
        })
      }
    } catch {
      setOutcome({ refused: 'Could not reach the server; nothing changed.' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <p className="mt-3 flex flex-wrap items-center gap-2 text-xs">
      <Btn
        size="sm"
        disabled={busy || (outcome !== null && 'retry' in outcome)}
        onClick={() => void retry()}
      >
        <RotateCcw className="h-3.5 w-3.5" strokeWidth={1.5} />
        Retry as a new task
      </Btn>
      {outcome && 'retry' in outcome && (
        <span className="text-[var(--x-slate)]">
          Retried as #{outcome.retry}
        </span>
      )}
      {outcome && 'refused' in outcome && (
        <span className="text-[var(--x-danger)]">
          Not retried: {outcome.refused}
        </span>
      )}
    </p>
  )
}

/** The open task's actions, the tasks below it, and its history. */
function TaskDetail({ t }: { t: QueueTask }) {
  const [revision, setRevision] = useState(0)
  return (
    <>
      <TaskActions t={t} onActed={() => setRevision((r) => r + 1)} />
      <TaskTree t={t} />
      <TaskHistory t={t} revision={revision} />
    </>
  )
}

/** One task row, and its detail (timings, payload, error, actions, the
 *  tasks below it, history) when open. */
export function TaskRow({
  t,
  open,
  onToggleOpen,
  selected,
  onToggleSelect,
  userNames,
}: {
  t: QueueTask
  open: boolean
  onToggleOpen: () => void
  selected: boolean
  onToggleSelect: () => void
  /** payload.user_id to a person, for the detail. */
  userNames: Map<string, string>
}) {
  return (
    <>
      <tr
        onClick={onToggleOpen}
        className="h-11 cursor-pointer border-b border-[var(--x-hair)] last:border-0 hover:bg-[var(--x-wash)]"
      >
        <Td className="px-3" onClick={(e) => e.stopPropagation()}>
          {canCancel(t) && (
            <input
              type="checkbox"
              checked={selected}
              onChange={onToggleSelect}
              aria-label={`Select task ${t.id}`}
            />
          )}
        </Td>
        <Td className="pl-1">
          <ChevronRight
            className={`h-3.5 w-3.5 text-[var(--x-ash)] transition-transform ${open ? 'rotate-90' : ''}`}
            strokeWidth={1.5}
          />
        </Td>
        <Td mono nowrap className="text-[var(--x-slate)] tabular-nums">
          {t.id}
        </Td>
        <Td className="text-[13px]">{humanize(t.kind)}</Td>
        <Td mono className="text-[var(--x-slate)]">
          {t.worker ?? ''}
        </Td>
        <Td>
          <Tag tone={taskTone(t.status)}>{t.status}</Tag>
          {/* A pull put back until its host's slot opens
                                (job-scripts #384) is waiting, not stuck. */}
          {t.not_before && new Date(t.not_before).getTime() > Date.now() && (
            <span className="ml-1.5 text-[11px] text-[var(--x-slate)]">
              waiting
              {typeof t.payload?.host === 'string'
                ? ` for ${t.payload.host}`
                : ''}{' '}
              until {fmtDateTime(t.not_before)}
            </span>
          )}
        </Td>
        <Td>
          <ProgressCell t={t} />
        </Td>
        <Td num className="text-xs">
          {t.attempts}
        </Td>
        <Td num nowrap className="text-xs text-[var(--x-slate)]">
          {t.created_at ? fmtDateTime(t.created_at) : ''}
        </Td>
        <Td num nowrap className="text-xs text-[var(--x-slate)]">
          {fmtTaskDuration(t)}
        </Td>
      </tr>
      {open && (
        <tr className="border-b border-[var(--x-hair)] bg-[var(--x-wash)]/60">
          <Td colSpan={10} className="px-6 py-3">
            <p className="text-xs text-[var(--x-slate)] tabular-nums">
              Queued {t.created_at ? fmtDateTime(t.created_at) : ''}
              {t.started_at && ` · started ${fmtDateTime(t.started_at)}`}
              {t.finished_at && ` · finished ${fmtDateTime(t.finished_at)}`}
              {t.started_at && ` · ${fmtTaskDuration(t)}`}
            </p>
            {t.payload && Object.keys(t.payload).length > 0 && (
              <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
                {Object.entries(t.payload).map(([k, v]) => (
                  <span key={k}>
                    <span className="text-[var(--x-ash)]">{k}</span>{' '}
                    <span className="font-mono break-all text-[var(--x-ink)]">
                      {k === 'user_id'
                        ? (userNames.get(String(v)) ?? String(v))
                        : typeof v === 'object'
                          ? JSON.stringify(v)
                          : String(v)}
                    </span>
                  </span>
                ))}
              </p>
            )}
            {t.error && (
              <p className="mt-2 text-xs text-[var(--x-danger)]">{t.error}</p>
            )}
            <TaskDetail t={t} />
          </Td>
        </tr>
      )}
    </>
  )
}
