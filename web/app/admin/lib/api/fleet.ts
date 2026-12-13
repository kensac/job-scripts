import type { Schema } from '@jobtracker/api-client'
import { adminApi, adminFetch, data, filterableEcho, toArray } from './client'

export interface BatchJobRow {
  id: number
  job_id: number | null
  url: string | null
  company: string | null
  job_title: string | null
  source: string | null
  check_type: string | null
  status: string | null
  reason: string | null
  prompt_tokens: number | null
  completion_tokens: number | null
  total_tokens: number | null
  est_cost_usd: number | null
  created_at: string | null
}

/** Every verdict a batch produced, with per-job token cost. */
export async function getBatchJobs(
  providerBatchId: string,
  limit = 200,
  offset = 0,
): Promise<{ rows: BatchJobRow[]; total?: number; has_more: boolean }> {
  const q = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  })
  const r = await adminFetch<{
    rows?: BatchJobRow[]
    total?: number
    has_more?: boolean
  }>('GET', `/admin/batches/${encodeURIComponent(providerBatchId)}/jobs?${q}`)
  return {
    rows: toArray(r?.rows),
    // Absent on API deployments predating the paging; the drill-down
    // then treats the first page as all there is, which is what those
    // deployments actually return.
    ...(typeof r?.total === 'number' ? { total: r.total } : {}),
    has_more: Boolean(r?.has_more),
  }
}

/* ---------------------------------------------------- queue monitoring */

export interface QueuePending {
  kind: string
  pending: number
  oldest_minutes: number
}
export interface QueueInFlight {
  id: string
  kind: string
  worker: string | null
  status: string
  started_at: string | null
  progress: { done: number; total: number; label?: string } | null
  source: string | null
}
export interface QueueThroughput {
  hour: string
  worker: string
  kind: string
  done: number
  failed: number
  avg_seconds: number | null
}
export interface QueueWorker {
  name: string
  started_at: string | null
  last_seen: string | null
  current_task_id: string | null
  /** Heartbeat within two minutes; the server decides, not a client clock. */
  fresh: boolean
}
export interface QueueSummaryReport {
  hours: number
  pending: QueuePending[]
  in_flight: QueueInFlight[]
  throughput: QueueThroughput[]
  workers: QueueWorker[]
}

/** GET /admin/queue: what waits, who works, how fast (#322). */
export async function getQueueSummary(hours = 6): Promise<QueueSummaryReport> {
  const r = await adminFetch<QueueSummaryReport>(
    'GET',
    `/admin/queue?hours=${hours}`,
  )
  return {
    hours: typeof r?.hours === 'number' ? r.hours : hours,
    pending: toArray(r?.pending),
    in_flight: toArray(r?.in_flight),
    throughput: toArray(r?.throughput),
    workers: toArray(r?.workers),
  }
}

export interface AdminBatch {
  id: number
  provider_batch_id: string | null
  task_id: string | number | null
  purpose: 'filter' | 'comp' | string
  model: string | null
  requests: number
  completed: number
  failed_count: number
  status: string
  submitted_at: string | null
  updated_at: string | null
  completed_at: string | null
  task_kind: string | null
  task_status: string | null
  /** Submission-time token estimate (pending batches). */
  est_tokens?: number | null
  /** Real totals, populated at completion. */
  input_tokens?: number | null
  output_tokens?: number | null
  /** Half-price batch rates. */
  est_cost_usd?: number | null
}

/** Provider batch jobs: pending first, then newest; capped at 200. */
export async function listBatches(
  hours = 72,
  user?: string,
): Promise<{ rows: AdminBatch[] }> {
  const q = new URLSearchParams({ hours: String(hours) })
  if (user) q.set('user', user)
  const r = await adminFetch<{ rows?: AdminBatch[] }>(
    'GET',
    `/admin/batches?${q}`,
  )
  return { rows: toArray(r?.rows) }
}

export interface AdminWorker {
  name: string
  started_at: string | null
  last_seen: string | null
  /** Last heartbeat within 90 SECONDS, not 30 (verified at origin/main:
   *  admin.py compares last_seen against interval '90 seconds'). Workers
   *  beat every 60, so the window is one missed beat plus headroom. The
   *  beat also moved from an asyncio task to a thread, because a handler
   *  that never awaits blocks the loop and the beat was never scheduled:
   *  one worker measured 379 seconds into a task while reporting dead. So
   *  false a while ago is a live risk here, not a theoretical one. */
  alive: boolean
  current_task_id: string | number | null
  /** Every task the worker holds; more than one when its task slots
   *  let it run several at once. The task_* fields describe the oldest.
   *  Optional for an API that predates job-scripts' worker slots. */
  current_task_ids?: (string | number)[]
  /** Its adaptive limit right now; null while it runs one at a time. */
  task_limit?: number | null
  task_kind: string | null
  task_status: string | null
  task_progress: { done: number; total: number; label?: string } | null
  task_started_at: string | null
  done_24h: number | null
  failed_24h: number | null
}

/** Live fleet view: heartbeats, current work, 24h throughput.
 *  `fleet_mode` is whether the instance runs several workers (job-scripts
 *  api.fleet_mode); on one worker the per-worker views are left out. */
export async function listWorkers(): Promise<{
  rows: AdminWorker[]
  fleet_mode: boolean
}> {
  const r = await adminFetch<{ rows?: AdminWorker[]; fleet_mode?: boolean }>(
    'GET',
    '/admin/workers',
  )
  return { rows: toArray(r?.rows), fleet_mode: r?.fleet_mode !== false }
}

/** Drop a worker that stopped heartbeating; a live one is refused (409). */
export async function forgetWorker(
  name: string,
): Promise<{ forgotten: string }> {
  return adminFetch('DELETE', `/admin/workers/${encodeURIComponent(name)}`)
}

export interface AdminQueueTask {
  id: string
  kind: string
  /** Which fleet worker claimed it (null before claim / on old rows). */
  worker?: string | null
  payload: Record<string, unknown> | null
  status: string
  attempts: number
  progress: { done: number; total: number; label?: string } | null
  /** Whether the API would accept a cancel for this row (job-scripts
   *  #360); absent on an older API, and the page keeps its own set. */
  cancellable?: boolean
  error: string | null
  created_at: string | null
  started_at: string | null
  last_heartbeat: string | null
  finished_at: string | null
  /** A pull put back until a slot opens on its host (job-scripts #384):
   *  the queue says "waiting for <host> until <time>" rather than showing
   *  it as stuck. Absent on older APIs and on tasks that never waited. */
  not_before?: string | null
}

export interface AdminQueue {
  rows: AdminQueueTask[]
  summary: Array<{ kind: string; status: string; count: number }>
  has_more: boolean
  /** Echo of the applied list filters (job-scripts #360), present even as
   *  `{}` on an API that accepts comma lists; its presence is the probe. */
  filters?: Record<string, string[]>
  /** The whole task status vocabulary in lifecycle order, by presence. */
  statuses?: string[]
  /** The params this endpoint accepts as filters (job-scripts #362). */
  filterable?: string[]
}

/**
 * Worker queue view: backlog, running tasks with progress, failures.
 * Pagination is an id-cursor (before_id = last row's id), which stays
 * stable while new tasks stream in at the top.
 */
export async function listAdminTasks(p: {
  status?: string
  kind?: string
  /** Exact source name; cuts a queue that is mostly ingest tasks to one
   *  board's history (server-side, payload->>'source'). */
  source?: string
  /** Fleet worker name(s), comma list (job-scripts #360). */
  worker?: string
  /** User id(s), comma list (job-scripts #362); rows and summary narrow. */
  user?: string
  limit?: number
  beforeId?: string
}): Promise<AdminQueue> {
  const q = new URLSearchParams()
  if (p.status) q.set('status', p.status)
  if (p.kind) q.set('kind', p.kind)
  if (p.source) q.set('source', p.source)
  if (p.worker) q.set('worker', p.worker)
  if (p.user) q.set('user', p.user)
  if (p.beforeId) q.set('before_id', p.beforeId)
  q.set('limit', String(p.limit ?? 100))
  const r = await adminFetch<AdminQueue>('GET', `/admin/tasks?${q}`)
  return {
    rows: toArray(r?.rows),
    summary: toArray(r?.summary),
    has_more: Boolean(r?.has_more),
    ...(r?.filters && typeof r.filters === 'object'
      ? { filters: r.filters }
      : {}),
    ...(Array.isArray(r?.statuses) ? { statuses: r.statuses } : {}),
    ...filterableEcho(r?.filterable),
  }
}

/**
 * Bulk-cancel queued or in-flight tasks. The API returns the ids it
 * cancelled and the ids it skipped (already terminal).
 */
export async function cancelAdminTasks(selection: {
  ids?: number[]
  /** Selector cancel (#325 companion, f73e465): everything matching the
   *  INTERSECTION of the given fields, loaded or not. At least one
   *  field (400 NO_SELECTION); a status outside the cancellable set is
   *  refused (400 NOT_CANCELLABLE). */
  kind?: string
  source?: string
  status?: string
}): Promise<{ cancelled: number[]; skipped: number[] }> {
  const r = await adminFetch<{ cancelled?: number[]; skipped?: number[] }>(
    'POST',
    '/admin/tasks/cancel',
    selection,
  )
  return { cancelled: toArray(r?.cancelled), skipped: toArray(r?.skipped) }
}

export type TaskEvent = Schema<'TaskEvent'>
export type TaskHistory = Schema<'TaskHistory'>

/** GET /admin/tasks/{id}/events: every step the task took, oldest first. */
export function listTaskEvents(
  taskId: number,
  p: { first: number; after: string | null },
): Promise<TaskHistory> {
  return data(
    adminApi().GET('/v1/admin/tasks/{task_id}/events', {
      params: {
        path: { task_id: taskId },
        query: { first: p.first, after: p.after || undefined },
      },
    }),
  )
}

export type TaskChildren = Schema<'TaskChildren'>
export type TaskChild = Schema<'TaskChild'>
export type TaskRetried = Schema<'TaskRetried'>
export type TreeCancelled = Schema<'TreeCancelled'>

/** GET /admin/tasks/{id}/children: the tasks directly below one, oldest
 *  first, with the status of everything below it. */
export function listTaskChildren(
  taskId: number,
  p: { first: number; after: string | null },
): Promise<TaskChildren> {
  return data(
    adminApi().GET('/v1/admin/tasks/{task_id}/children', {
      params: {
        path: { task_id: taskId },
        query: { first: p.first, after: p.after || undefined },
      },
    }),
  )
}

/** POST /admin/tasks/{id}/retry: a new task that does an ended task's work
 *  again. A refusal (409) says why, in the API's words. */
export function retryAdminTask(taskId: number): Promise<TaskRetried> {
  return data(
    adminApi().POST('/v1/admin/tasks/{task_id}/retry', {
      params: { path: { task_id: taskId } },
    }),
  )
}

/** POST /admin/tasks/{id}/cancel-tree: the task and every live task below
 *  it, cancelled at once. */
export function cancelAdminTaskTree(taskId: number): Promise<TreeCancelled> {
  return data(
    adminApi().POST('/v1/admin/tasks/{task_id}/cancel-tree', {
      params: { path: { task_id: taskId } },
    }),
  )
}
