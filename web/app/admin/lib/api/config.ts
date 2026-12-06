import type { Schema } from '@jobtracker/api-client'
import { adminApi, adminFetch, data } from './client'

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
export type TaskModelCandidate = Schema<'ModelCandidate'>
export type TaskModelEvidence = TaskModelCandidate['evidence'][number]
export type TaskModelRow = Schema<'TaskModel'>
export type TaskModelChange = Schema<'TaskModelChange'>

export function listTaskModels(): Promise<Schema<'TaskModelList'>> {
  return data(adminApi().GET('/v1/admin/task-models'))
}

export function getTaskModelHistory(
  purpose: string,
): Promise<TaskModelChange[]> {
  return data(
    adminApi().GET('/v1/admin/task-models/{purpose}/history', {
      params: { path: { purpose } },
    }),
  ).then((r) => r.changes)
}

/**
 * Repoint a task. A model that costs well over the current one is refused
 * 409 COST_ACKNOWLEDGEMENT_REQUIRED, with the server's figures in its
 * message, until it is sent again with `acknowledgeCost`.
 */
export function setTaskModel(
  purpose: string,
  model: string | null,
  reason: string | undefined,
  acknowledgeCost: boolean,
): Promise<TaskModelRow> {
  return data(
    adminApi().PUT('/v1/admin/task-models/{purpose}', {
      params: { path: { purpose } },
      body: { model, reason, acknowledge_cost: acknowledgeCost },
    }),
  )
}
