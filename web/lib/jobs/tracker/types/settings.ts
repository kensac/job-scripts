import type { Schema } from '@jobtracker/api-client'

// The account's settings, models, usage and Gmail link, as the API's
// contract declares them (packages/api-client, generated from openapi.json).
// Nothing here restates a response shape: a field the server adds, renames
// or drops changes these types, and every reader of them fails to compile.

export type TrackerUser = Schema<'BootstrappedUser'>
export type Grants = Schema<'Grants'>
export type BootstrapResponse = Schema<'Bootstrap'>

/**
 * Structured pre-filters, applied instantly in SQL before any AI runs:
 * they gate both board visibility and which jobs AI filters even see.
 * Full-replace semantics on save; an empty object means no filtering.
 * There is deliberately no pay criterion (#297, reverted in #302): 54% of
 * postings state no pay. Pay rules are written into AI filters.
 */
export type JobCriteria = Schema<'Criteria'>

export type TrackerSettings = Schema<'UserSettings'>
/** What `PUT /user/settings` takes; see the Updates and resets table in
 *  docs/agents/frontend.md for what omission and null each mean. */
export type SettingsPut = Schema<'SettingsPut'>

/**
 * Entitlement-filtered by the API: `providers` contains only what the user's
 * current key can actually run, so the UI renders it as-is with no greying
 * or client-side locking. `addable_providers` drives the bring-your-own-key
 * form (which providers a key may be added for).
 */
export type ModelCatalog = Schema<'ModelsResponse'>

export type UsageSpendDay = Schema<'UserSpendDay'>
export type UsageSpendPurpose = Schema<'UserSpendPurpose'>

/** GET /user/usage: the bootstrap grants plus the caller-scoped spend
 *  aggregates. */
export type UsageInfo = Schema<'Usage'>

/** GET /user/gmail/status. available:false (never a 403) when the user's
 *  groups do not include the feature, so the UI renders nothing instead of
 *  handling an error. Three states matter: not connected, connected, and
 *  connected-but-needs_reconnect (Google expired the refresh token; mail
 *  ingest has stopped and reconnecting is the fix). */
export type GmailStatus = Omit<Schema<'GmailStatus'>, 'provider'> & {
  /** Null when the status could not be read. */
  provider: string | null
  /**
   * True when the status could not be READ at all (network, proxy, 5xx),
   * as distinct from a successful read saying the feature is not
   * available. Folding both into available:false would make an outage
   * remove the Gmail panel and tell the reader nothing.
   */
  read_failed?: boolean
}
