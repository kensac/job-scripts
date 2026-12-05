import { adminFetch, toArray } from './client'

export interface HealthAlert {
  id?: number
  kind: string
  subject: string | null
  /**
   * What `subject` refers to, because it differs per detector: a source for
   * the feed alerts, a host for reachability, a provider:user pair for token
   * alerts, a task kind for a parked batch. Null means a detector nobody has
   * mapped, and it is deliberately not defaulted: linking every subject to
   * the sources page sent three of five kinds to a page that selects
   * nothing, which reads as a source that has disappeared.
   *
   * Only 'source' is linked; every other kind renders as plain text, so a
   * new value here costs the alerts surface nothing. 'purpose', 'worker'
   * and 'ats' are verified against src/api/health.py's _SUBJECT_KINDS.
   */
  subject_kind?:
    | 'source'
    | 'host'
    | 'provider_user'
    | 'task'
    | 'purpose'
    | 'worker'
    | 'ats'
    | null
  severity: 'critical' | 'warning' | string
  /** Human-readable; written to be shown verbatim. */
  message: string
  detail?: Record<string, unknown> | null
  first_seen: string | null
  last_seen: string | null
  resolved_at: string | null
}

export interface ContentMixRow {
  source: string
  ats_text: number
  scraped: number
  total: number
}

export interface HealthReport {
  open: HealthAlert[]
  recently_resolved: HealthAlert[]
  content_mix: ContentMixRow[]
}

/** Data-health alerts: upstream breaks reported, not discovered. */
export async function getHealth(): Promise<HealthReport> {
  const r = await adminFetch<Partial<HealthReport>>('GET', '/admin/health')
  return {
    open: toArray(r?.open),
    recently_resolved: toArray(r?.recently_resolved),
    content_mix: toArray(r?.content_mix),
  }
}

/** Run the detectors now instead of waiting for the hourly task. */
export async function runHealthCheck(): Promise<{
  open: number
  new: number
}> {
  const r = await adminFetch<{ open?: number; new?: number }>(
    'POST',
    '/admin/health/check',
  )
  return { open: r?.open ?? 0, new: r?.new ?? 0 }
}

export interface FailureRow {
  worker: string | null
  host: string
  check_type: string
  failures: number
  last_failure: string | null
}

export interface FailureItem {
  worker?: string | null
  host?: string
  check_type?: string
  url?: string | null
  reason?: string | null
  error?: string | null
  created_at?: string | null
}

/**
 * Failure hotspots per worker and URL host, for spotting IP-blocking:
 * one worker failing on hosts the others handle fine. With worker/host
 * the response also carries the individual failure items (drill-down).
 */
export async function getFailures(
  hours: number,
  worker?: string,
  host?: string,
): Promise<{ rows: FailureRow[]; items: FailureItem[] }> {
  const q = new URLSearchParams({ hours: String(hours) })
  if (worker) q.set('worker', worker)
  if (host) q.set('host', host)
  const r = await adminFetch<{ rows: FailureRow[]; items?: FailureItem[] }>(
    'GET',
    `/admin/failures?${q}`,
  )
  return { rows: toArray(r?.rows), items: toArray(r?.items) }
}
