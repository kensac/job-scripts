'use client'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Realtime task events, published by the jobtracker API to Centrifugo.
 * Channels: `jobtracker:tasks` (admin feed, every task) and
 * `jobtracker:user.<tracker id>` (one user's own tasks). Both require
 * subscription tokens minted by our routes after an authorisation check.
 */

export interface TaskEventTask {
  id: string
  kind: string
  worker?: string | null
  status: string
  attempts: number
  progress: { done: number; total: number; label?: string } | null
  error: string | null
  source: string | null
  user_id: number | null
  /** The subject a task is about (job-scripts #402): views match events
   *  by these, never by a remembered task id. */
  job_id?: number | string | null
  filter_id?: number | string | null
  created_at: string | null
  started_at: string | null
  finished_at: string | null
}

export interface TaskEvent {
  type: string
  task: TaskEventTask
}

/**
 * One board row changed (job-scripts, alongside the task events on the
 * same user channel): every write to a row publishes it, the extension's
 * apply and the board's own PATCH included, so a row leaves the board the
 * moment its status moves rather than on the next reload. The page's own
 * writes echo back too; the handling is idempotent.
 */
export interface BoardRowEvent {
  type: 'board_row'
  job_id: number | string
  status: string | null
  date_applied: string | null
  hidden: boolean
}

/**
 * The bulk companion (job-scripts #440): one event for a bulk PATCH
 * instead of one per row. A null field here means the patch did not
 * carry it, unlike board_row where null status is the value itself.
 */
export interface BoardRowsEvent {
  type: 'board_rows'
  job_ids: Array<number | string>
  status: string | null
  date_applied: string | null
  hidden: boolean | null
}

/** Everything the user channel carries. */
export type UserChannelEvent = TaskEvent | BoardRowEvent | BoardRowsEvent

export function isBoardRowEvent(
  e: UserChannelEvent | null | undefined,
): e is BoardRowEvent {
  return (
    !!e &&
    e.type === 'board_row' &&
    'job_id' in e &&
    (typeof e.job_id === 'number' || typeof e.job_id === 'string')
  )
}

export function isBoardRowsEvent(
  e: UserChannelEvent | null | undefined,
): e is BoardRowsEvent {
  return (
    !!e && e.type === 'board_rows' && 'job_ids' in e && Array.isArray(e.job_ids)
  )
}

/** One row change to apply in place: the ids it names and the fields
 *  the write carried (a missing key means untouched). */
export interface BoardRowPatch {
  ids: Set<string>
  status?: string | null
  date_applied?: string | null
  hidden?: boolean
}

/** The in-place patch a row event describes, or null for any other event. */
export function boardRowPatch(
  e: UserChannelEvent | null | undefined,
): BoardRowPatch | null {
  if (isBoardRowEvent(e)) {
    return {
      ids: new Set([String(e.job_id)]),
      status: e.status,
      date_applied: e.date_applied,
      hidden: e.hidden,
    }
  }
  if (isBoardRowsEvent(e)) {
    return {
      ids: new Set(e.job_ids.map((id) => String(id))),
      ...(e.status !== null ? { status: e.status } : {}),
      ...(e.date_applied !== null ? { date_applied: e.date_applied } : {}),
      ...(e.hidden !== null ? { hidden: e.hidden } : {}),
    }
  }
  return null
}

async function fetchToken(url: string): Promise<string> {
  const res = await fetch(url, { cache: 'no-store' })
  if (!res.ok) throw new Error(`subscription token failed: ${res.status}`)
  return ((await res.json()) as { token: string }).token
}

/** Admin feed token (administrators only, as the server decides). */
export function getAdminTasksToken(): Promise<string> {
  return fetchToken(`${BASE_PATH}/admin/api/realtime-token`)
}

/** Own-channel token; the server resolves and enforces the caller's id. */
export function getUserChannelToken(): Promise<string> {
  return fetchToken(`${BASE_PATH}/realtime/user-token`)
}

/** One definition of terminal for the whole feature: the filters page
 *  treats cancelled as terminal too, and a second list here meant a
 *  cancelled task never refreshed the board. */
export function isTerminal(status: string): boolean {
  return status === 'done' || status === 'failed' || status === 'cancelled'
}
