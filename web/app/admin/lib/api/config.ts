import { adminFetch, toArray } from './client'

export interface AdminConfig {
  signups_enabled: boolean
  /** Hours before a posting whose page fetch failed is tried again.
   *  Absent on API deployments predating the key, which hides its field:
   *  an editor must never render against an API that would ignore it. */
  fetch_retry_after_hours?: number
}

/** One registry entry from GET /admin/config's `keys`: `kind` then
 *  `type` decide the control, `section` the heading it files under,
 *  `default` what "changed" and "Reset" mean, `help` the caption, and
 *  `choices` the values a str key accepts (empty for free text). The
 *  last three arrive from job-scripts #503 and are optional here, so an
 *  API older than that renders without them rather than not at all. */
export interface AdminConfigKey {
  type: string
  help: string
  choices: string[]
  kind?: string
  section?: string
  default?: unknown
}

/**
 * GET /admin/config, whole: the values AND the `keys` registry the
 * tunables list renders from. The registry used to be dropped here, so
 * the list read an absent field, rendered nothing, and every registry
 * key was uneditable from the admin.
 */
export async function getAdminConfig(): Promise<{
  config: AdminConfig
  keys: Record<string, AdminConfigKey>
}> {
  const r = await adminFetch<{
    config: AdminConfig
    keys?: Record<string, AdminConfigKey>
  }>('GET', '/admin/config')
  return { config: r.config, keys: r.keys ?? {} }
}

export function putSignupsEnabled(value: boolean): Promise<void> {
  return adminFetch('PUT', '/admin/config/signups_enabled', { value })
}

/**
 * PUT /admin/config/<key>. Any constant an administrator might tune lives
 * in app_config with a UI field (standing rule), so keys accrue; the API
 * validates per key and refuses with its own reason (400 INVALID_VALUE),
 * which the surface shows verbatim. `value` is deliberately unknown: a
 * client-side parse failure travels through and comes back as the API's
 * sentence rather than as a second, competing validator here.
 */
export function putAdminConfig(
  key: string,
  value: unknown,
): Promise<{ key: string; value: unknown }> {
  return adminFetch('PUT', `/admin/config/${encodeURIComponent(key)}`, {
    value,
  })
}

/* ------------------------------------------------------------ task models */

/**
 * Which model runs each AI task, and what choosing differently would cost.
 *
 * MONEY IS A STRING END TO END and must stay one. The server sends Decimals
 * formatted with 'f' (so an exact zero is "0.00000000", never "0E-8"), and
 * parsing them into a Number to compare, sort or format would round money in
 * the browser, which is the same defeat as computing it here. Do not sort on
 * these: lexicographically "9.00" sorts above "10.00", and parsing to fix
 * that reintroduces the float. `candidates` therefore arrives IN DISPLAY
 * ORDER (eligible first by cycle cost, then ineligible alphabetically) and
 * must be rendered in the order received.
 *
 * A null cost means the model is ineligible and gets NO cost rendered. Not a
 * zero, which reads as free.
 */
export interface TaskModelEvidence {
  /** Whether this finding argues for the model or against it. */
  verdict: 'excluded' | 'chosen'
  finding: string
  sample_size: number
  measured_on: string
}

export interface TaskModelCandidate {
  model: string
  /** Server-computed; `rejection` is empty exactly when this is true. */
  eligible: boolean
  /** The requirement that excluded it, in the resolver's own words. */
  rejection: string
  sanctioned: boolean
  est_cost_usd: string | null
  est_cycle_cost_usd: string | null
  /** Against what runs today; signed, and "0.00000000" for the current pick. */
  est_cycle_cost_delta_usd: string | null
  /** Findings about THIS model on THIS task; empty where nothing was measured. */
  evidence: TaskModelEvidence[]
}

export interface TaskModelRow {
  purpose: string
  /** Human name for the task; falls back to the purpose key server-side. */
  label: string
  /**
   * The override itself, independent of whether the task can currently run.
   * `resolved` goes null when a configured model loses the capability to do
   * the work, and that is exactly when an override most needs clearing, so
   * the clear affordance keys on this rather than on resolved.overridden.
   */
  override: string | null
  /**
   * The EFFECTIVE model: the override when there is one, the call site's own
   * pick when there is not. Never derive it from `sanctioned`, which is the
   * sanctioned SET rather than the router's answer. Null is a real state, not
   * an edge: a configured model that can no longer do the work (a datasheet
   * changed, a provider dropped a capability), and then `error` carries the
   * sentence and the task cannot run at all.
   */
  resolved: {
    model: string
    provider: string
    reason: string
    overridden: boolean
    /** Null when the model carries no per-call price. */
    est_cost_usd: string | null
    params: Record<string, string>
  } | null
  error?: string | null
  /** The set the call site sanctioned, not the effective choice. */
  sanctioned: string[]
  override_is_outside_sanctioned: boolean
  /**
   * What happens to work already done. 'mixes': completed rows keep the
   * previous model's answer and the catalog holds both. 'reruns': the task
   * re-does them. A per-task enum rather than copy, so it stays right if a
   * handler changes.
   */
  on_model_change: 'mixes' | 'reruns'
  /** Task-wide prose rationale with no sample size; '' when there is none. */
  notes: string
  /** Inputs behind the cycle figures, for the caption under one. */
  cost_basis: {
    per_cycle: number
    est_prompt_tokens: number
    max_output_tokens: number
    batched: boolean
  } | null
  candidates: TaskModelCandidate[]
}

export interface TaskModelChange {
  id: number
  /** null means the override was CLEARED at that moment. */
  model: string | null
  overrode_sanctioned: boolean
  reason: string | null
  created_at: string
  changed_by_email: string | null
}

export async function listTaskModels(): Promise<{ tasks: TaskModelRow[] }> {
  const r = await adminFetch<{ tasks: TaskModelRow[] }>(
    'GET',
    '/admin/task-models',
  )
  return { tasks: toArray<TaskModelRow>(r?.tasks) }
}

export async function getTaskModelHistory(
  purpose: string,
): Promise<TaskModelChange[]> {
  // The envelope is {purpose, changes}. Reading `rows` here returned an
  // empty list for every task and rendered "never been changed", which is a
  // silent wrong answer rather than a visible failure.
  const r = await adminFetch<{ changes?: TaskModelChange[] }>(
    'GET',
    `/admin/task-models/${encodeURIComponent(purpose)}/history`,
  )
  return toArray<TaskModelChange>(r?.changes)
}

/** `model: null` clears the override and returns the task to its call site. */
export async function setTaskModel(
  purpose: string,
  model: string | null,
  reason?: string,
): Promise<unknown> {
  return adminFetch(
    'PUT',
    `/admin/task-models/${encodeURIComponent(purpose)}`,
    reason ? { model, reason } : { model },
  )
}
