import { adminFetch } from './client'
import type { LedgerRow, SpendCap } from './spend'

/**
 * GET /admin/overview: the admin home's one read (job-scripts
 * routers/admin/overview.py). Counts only; the detail behind each figure is
 * on the page that owns it. The backlog, heartbeats, batches, inbox and
 * fleet budget are read live; the per-kind finished counts and the spend
 * trend are served stale for admin_stats_cache_seconds and say when they
 * were counted (`kinds_computed_at`, `spend.computed_at`).
 */
export interface AdminOverview {
  generated_at: string
  /** The window every "recent" count covers. */
  recent_hours: number
  kinds_computed_at: string
  attention: {
    alerts_critical: number
    alerts_warning: number
    reports_open: number
    list_feedback_open: number
    source_requests_open: number
  }
  fleet: {
    workers: number
    alive: number
    busy: number
    /** Distinct releases among live workers; more than one is a roll in progress. */
    releases: string[]
    /** Whether the instance runs several workers (job-scripts api.fleet_mode). */
    fleet_mode: boolean
  }
  /** Failing kinds first, then the deepest backlog (server order). */
  kinds: Array<{
    kind: string
    pending: number
    oldest_pending_minutes: number | null
    /** running, waiting and awaiting_batch together */
    in_flight: number
    done_recent: number
    failed_recent: number
    last_failed_at: string | null
  }>
  batches: {
    in_flight: number
    in_flight_requests: number
    oldest_in_flight_at: string | null
    completed_recent: number
    failed_recent: number
    expired_recent: number
  }
  spend: {
    days: number
    computed_at: string
    totals: LedgerRow
    by_day: Array<LedgerRow & { day: string }>
    spend_cap: SpendCap
  }
}

export async function getOverview(): Promise<AdminOverview> {
  return adminFetch<AdminOverview>('GET', '/admin/overview')
}
