import type { Schema } from '@jobtracker/api-client'
import { adminApi, data } from './client'

/**
 * One alert. `subject_kind` says what `subject` refers to, because it
 * differs per detector: a source for the feed alerts, a host for
 * reachability, a provider:user pair for token alerts, a task kind for a
 * parked batch. Null means a detector nobody has mapped, and it is
 * deliberately not defaulted: linking every subject to the sources page
 * sent three of five kinds to a page that selects nothing. `message` is
 * written to be shown verbatim.
 */
export type HealthAlert = Schema<'HealthAlert'>
export type ContentMixRow = Schema<'ContentMix'>
export type HealthReport = Schema<'DataHealth'>

/** Data-health alerts: upstream breaks reported, not discovered. */
export function getHealth(): Promise<HealthReport> {
  return data(adminApi().GET('/v1/admin/health'))
}

/** Run the detectors now instead of waiting for the hourly task. */
export function runHealthCheck(): Promise<Schema<'HealthRun'>> {
  return data(adminApi().POST('/v1/admin/health/check'))
}

export type FailureRow = Schema<'FailurePivot'>
export type FailureItem = Schema<'FailedCheck'>

/**
 * Failure hotspots per worker and URL host, for spotting IP-blocking:
 * one worker failing on hosts the others handle fine. With worker/host
 * the response also carries the individual failure items (drill-down).
 */
export function getFailures(
  hours: number,
  worker?: string,
  host?: string,
): Promise<Schema<'FailureBreakdown'>> {
  return data(
    adminApi().GET('/v1/admin/failures', {
      params: {
        query: { hours, worker: worker || undefined, host: host || undefined },
      },
    }),
  )
}
