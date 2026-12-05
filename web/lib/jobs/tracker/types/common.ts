// Shared types for the job tracker frontend, mirroring the Python API's v1
// contract (see the proxy in app/(tracker)/api/). The browser only ever
// talks to the Next.js proxy; these shapes are what crosses that boundary.

/**
 * A task the server holds for a view (job-scripts #402): views render
 * "running" and disable their buttons from THIS, on first load included,
 * never from a task id remembered in component state. Statuses pending,
 * running, awaiting_batch and waiting are in flight.
 */
export interface InflightTask {
  id: string | number
  status: string
  progress: TaskProgress | null
  created_at?: string | null
}

/**
 * A task's progress. `done` counts results actually written; the label
 * is the server's sentence and, since job-scripts #483, carries the
 * outcome counts as text ("...; 3 written, 1 superseded, 2 unknown
 * request"), so the label is rendered whole and nothing is parsed out.
 */
export interface TaskProgress {
  done: number
  total: number
  label?: string
}
export const INFLIGHT_STATUSES = new Set([
  'pending',
  'queued',
  'running',
  'awaiting_batch',
  'waiting',
])
export function isInflight(t: InflightTask | null | undefined): boolean {
  return Boolean(t && INFLIGHT_STATUSES.has(t.status))
}

/**
 * The server's word on whether a run may start now (job-scripts #476):
 * concurrency only, never budget or key entitlement. When not allowed,
 * `message` says why and `task_id` names the run in the way, whose kind
 * is whatever it is (an individual run can block run-all and the other
 * way round); nothing here is decided client-side.
 */
export interface RunAdmission {
  allowed: boolean
  /** IN_PROGRESS, NO_API_KEY, NO_MODEL or BUDGET_EXCEEDED today; the page
   *  renders allowed and message whatever the reason, and never derives
   *  permission from a task's absence. */
  reason: string | null
  message: string | null
  task_id: number | null
}

export interface TaskInfo {
  id: string
  status:
    | 'queued'
    | 'pending'
    | 'waiting'
    | 'running'
    | 'done'
    | 'failed'
    | 'cancelled'
  progress: { done: number; total: number; label: string } | null
}

export class TrackerApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    /** The API's error payload beyond code and message, e.g. the task_id
     *  on a 409 IN_PROGRESS. */
    readonly detail?: Record<string, unknown>,
  ) {
    super(message)
    this.name = 'TrackerApiError'
  }
}
