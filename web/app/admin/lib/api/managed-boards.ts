import type { Schema } from '@jobtracker/api-client'
import { adminApi, data } from './client'

/**
 * Managed boards: a board driven entirely by one AI-authored filter prompt
 * (`/v1/admin/managed-boards/*`), no per-posting human review. Every write
 * (PATCH, run) is optimistic-concurrency gated on `expected_revision`; a
 * 409 there means the stored config moved since the caller last read it,
 * and the route handler passes that status straight through so the editor
 * can refuse to overwrite it (see managed-boards/board-drawer.tsx).
 */
export type ManagedBoardCriteria = Schema<'Criteria'>
export type ManagedBoard = Schema<'ManagedBoard'>
export type ManagedBoardCreate = Schema<'ManagedBoardCreate'>

/**
 * `expected_revision` is required on every call; every other key is a
 * plain value to change and MUST be omitted (never sent as null) to leave
 * it alone, per the API's own contract.
 */
export type ManagedBoardPatch = Schema<'ManagedBoardPatch'>

export type ManagedBoardRun = Schema<'ManagedBoardRun'>

/** All-time and current-week usage. Every field is a real measured number
 *  (never null): a reuse-mode board legitimately reports zeros here, and
 *  that is a measurement, not an absence. */
export type ManagedBoardCost = Schema<'ManagedBoardCost'>

export type ManagedBoardRunResult = Schema<'ManagedBoardRunQueued'>

/**
 * A board as the list reads it (job-scripts #1670): what an operator scans
 * the boards for. `jobs_on_board` is the current projection, `open_feedback`
 * the visitors' notes nobody has answered, `week_cost_usd` the recorded spend
 * of its runs over seven days, `latest_run` its newest run (null: never run).
 */
export type ListedManagedBoard = Schema<'ListedManagedBoard'>

export function listManagedBoards(): Promise<ListedManagedBoard[]> {
  return data(adminApi().GET('/v1/admin/managed-boards')).then((r) => r.boards)
}

export function createManagedBoard(
  body: ManagedBoardCreate,
): Promise<ManagedBoard> {
  return data(adminApi().POST('/v1/admin/managed-boards', { body }))
}

export function bootstrapManagedBoards(): Promise<ManagedBoard[]> {
  return data(adminApi().POST('/v1/admin/managed-boards/bootstrap')).then(
    (r) => r.boards,
  )
}

export function getManagedBoard(id: number): Promise<ManagedBoard> {
  return data(
    adminApi().GET('/v1/admin/managed-boards/{board_id}', {
      params: { path: { board_id: id } },
    }),
  )
}

export function patchManagedBoard(
  id: number,
  patch: ManagedBoardPatch,
): Promise<ManagedBoard> {
  return data(
    adminApi().PATCH('/v1/admin/managed-boards/{board_id}', {
      params: { path: { board_id: id } },
      body: patch,
    }),
  )
}

export function runManagedBoard(id: number): Promise<ManagedBoardRunResult> {
  return data(
    adminApi().POST('/v1/admin/managed-boards/{board_id}/run', {
      params: { path: { board_id: id } },
    }),
  )
}

export function getManagedBoardLatestRun(
  id: number,
): Promise<ManagedBoardRun | null> {
  return data(
    adminApi().GET('/v1/admin/managed-boards/{board_id}/runs/latest', {
      params: { path: { board_id: id } },
    }),
  ).then((r) => r.run)
}

export function getManagedBoardCost(id: number): Promise<ManagedBoardCost> {
  return data(
    adminApi().GET('/v1/admin/managed-boards/{board_id}/cost', {
      params: { path: { board_id: id } },
    }),
  )
}
