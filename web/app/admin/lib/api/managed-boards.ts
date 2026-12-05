import { adminFetch, toArray } from './client'

/**
 * Managed boards: a board driven entirely by one AI-authored filter prompt
 * (`/v1/admin/managed-boards/*`), no per-posting human review. Every write
 * (PATCH, run) is optimistic-concurrency gated on `expected_revision`; a
 * 409 there means the stored config moved since the caller last read it,
 * and the route handler passes that status straight through so the editor
 * can refuse to overwrite it (see managed-boards/board-drawer.tsx).
 */
export interface ManagedBoardCriteria {
  date_posted_after?: string | null
  max_age_days?: number | null
  excluded_locations?: string[]
  included_locations?: string[]
}

export interface ManagedBoard {
  id: number
  slug: string
  name: string
  description: string
  sponsor_user_id: number
  prompt: string
  prompt_hash: string
  requested_model: string
  execution_mode: string
  on_ambiguous: string
  fail_closed: boolean
  bypass_sponsorship_filter: boolean
  criteria: ManagedBoardCriteria
  published: boolean
  revision: number
  public_revision: number | null
  projection_updated_at: string | null
  published_at: string | null
  unpublished_at: string | null
  created_at: string
  updated_at: string
  sources: string[]
}

export interface ManagedBoardCreate {
  slug: string
  name: string
  prompt: string
  requested_model: string
  description?: string
  sponsor_user_id?: number | null
  execution_mode?: string
  on_ambiguous?: string
  fail_closed?: boolean
  bypass_sponsorship_filter?: boolean
  criteria?: ManagedBoardCriteria
  sources?: string[]
}

/**
 * `expected_revision` is required on every call; every other key is a
 * plain value to change and MUST be omitted (never sent as null) to leave
 * it alone, per the API's own contract.
 */
export interface ManagedBoardPatch {
  expected_revision: number
  slug?: string
  name?: string
  description?: string
  prompt?: string
  requested_model?: string
  execution_mode?: string
  on_ambiguous?: string
  fail_closed?: boolean
  bypass_sponsorship_filter?: boolean
  criteria?: ManagedBoardCriteria
  sources?: string[]
  published?: boolean
}

export interface ManagedBoardRun {
  id: number
  status: string
  progress: { done?: number; total?: number; label?: string } | null
  error: string | null
  snapshot_revision: number
  requested_model: string
  reserved_tokens: number
  created_at: string
  started_at: string | null
  finished_at: string | null
}

/** All-time and current-week usage. Every field is a real measured number
 *  (never null): a reuse-mode board legitimately reports zeros here, and
 *  that is a measurement, not an absence. */
export interface ManagedBoardCost {
  managed_board_id: number
  calls: number
  total_tokens: number
  cost_usd: number
  week_calls: number
  week_tokens: number
  week_cost_usd: number
}

export interface ManagedBoardRunResult {
  task_id: string
  reserved_tokens: number
  candidate_count: number
}

/**
 * A board as the list reads it (job-scripts #1670): what an operator scans
 * the boards for. `jobs_on_board` is the current projection, `open_feedback`
 * the visitors' notes nobody has answered, `week_cost_usd` the recorded spend
 * of its runs over seven days, `latest_run` its newest run (null: never run).
 */
export interface ListedManagedBoard extends ManagedBoard {
  jobs_on_board: number
  open_feedback: number
  week_cost_usd: number
  latest_run: ManagedBoardRun | null
}

export async function listManagedBoards(): Promise<ListedManagedBoard[]> {
  const r = await adminFetch<{ boards: ListedManagedBoard[] }>(
    'GET',
    '/admin/managed-boards',
  )
  return toArray(r?.boards)
}

export function createManagedBoard(
  body: ManagedBoardCreate,
): Promise<ManagedBoard> {
  return adminFetch('POST', '/admin/managed-boards', body)
}

/** Idempotent: safe to call more than once. Returns every managed board
 *  that exists afterward, not just the ones this call created. */
export async function bootstrapManagedBoards(): Promise<ManagedBoard[]> {
  const r = await adminFetch<{ boards: ManagedBoard[] }>(
    'POST',
    '/admin/managed-boards/bootstrap',
  )
  return toArray(r?.boards)
}

export function getManagedBoard(id: number): Promise<ManagedBoard> {
  return adminFetch('GET', `/admin/managed-boards/${id}`)
}

export function patchManagedBoard(
  id: number,
  patch: ManagedBoardPatch,
): Promise<ManagedBoard> {
  return adminFetch('PATCH', `/admin/managed-boards/${id}`, patch)
}

export function runManagedBoard(id: number): Promise<ManagedBoardRunResult> {
  return adminFetch('POST', `/admin/managed-boards/${id}/run`)
}

export async function getManagedBoardLatestRun(
  id: number,
): Promise<ManagedBoardRun | null> {
  const r = await adminFetch<{ run: ManagedBoardRun | null }>(
    'GET',
    `/admin/managed-boards/${id}/runs/latest`,
  )
  return r?.run ?? null
}

export function getManagedBoardCost(id: number): Promise<ManagedBoardCost> {
  return adminFetch('GET', `/admin/managed-boards/${id}/cost`)
}
