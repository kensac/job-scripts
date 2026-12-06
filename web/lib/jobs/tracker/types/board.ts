import type { Schema } from '@jobtracker/api-client'

/**
 * The status taxonomy, in funnel order. Mirrors DEFAULT_STATUSES in the
 * API (src/api/routers/jobs.py), which is the source of truth: the board
 * loads the live list (canon plus anything already in use) from
 * GET /user/jobs/options, and this constant is only the pre-options
 * fallback and the type. The previous list here was the CodePath sheet's
 * taxonomy, thirteen names sharing five with the server's ten, so the
 * In-play tab counted rows its own fetch could never return and a
 * 'Rejected' row belonged to no tab at all.
 */
export const JOB_STATUSES = [
  'Application Submitted',
  'Follow-up',
  'Recruiter Screen',
  'Online Assessment',
  'Interview',
  'Final Round',
  'Offer',
  'Accepted',
  'Rejected',
  'No Longer Interested',
] as const

// The board's rows, a posting's detail, the funnel and the stats are the
// API's contract types (packages/api-client). The status is the server's
// string: JOB_STATUSES above is only the list shown before the options load.

/**
 * One board row as the grid holds it. The API serves job_id as a number,
 * but AG Grid's row ids are strings, so the client coerces it once at the
 * edge (client/board.ts), and derives `pending` from the scrape state.
 */
export type JobRow = Omit<Schema<'BoardRow'>, 'job_id'> & {
  job_id: string
  /** Still being read: the grid renders it as a muted row. */
  pending: boolean
}

/** Fields the user can edit inline; everything else comes from scraping. */
export type JobPatch = Partial<
  Pick<
    JobRow,
    | 'status'
    | 'date_applied'
    | 'notes'
    | 'hidden'
    | 'recruiter'
    | 'connection1'
    | 'connection2'
    | 'documents'
    | 'size'
  >
>

/**
 * `closure_signal` is present only when the on-demand re-fetch found the
 * posting gone rather than reaching the model: 'ats_gone' (the ATS reports it
 * deleted); unknown values render as a generic closure.
 */
export interface ExplainResult {
  check: string
  status: 'passed' | 'rejected'
  reason: string
  refetched?: boolean
  closure_signal?: string
}

export type JobSignals = Schema<'Signals'>
export type JobDetail = Schema<'JobDetail'>

export type ReportKind = 'stale' | 'wrong_data' | 'closed' | 'other'

export type FunnelStage = Schema<'Funnel'>['stages'][number]
export type FunnelEntry = Schema<'Funnel'>
export type FunnelResponse = Schema<'FunnelReport'>
export type StatsResponse = Schema<'Stats'>
