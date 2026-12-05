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

export type JobStatus = (typeof JOB_STATUSES)[number]

export interface JobRow {
  job_id: string
  company: string
  size: string | null
  locations: string[]
  source: string
  /** The applicant tracking system behind the posting: a known name
   *  (ashby, greenhouse, lever, workable, workday, ...) or the bare host
   *  for everything else. Absent on APIs predating the ATS filter. */
  ats?: string
  url: string
  title: string
  terms: string[]
  recruiter: string | null
  connection1: string | null
  connection2: string | null
  documents: string | null
  date_applied: string | null
  status: JobStatus | null
  notes: string | null
  hidden: boolean
  date_posted: string | null
  /** When the job entered the catalog (timestamptz); drives default sort. */
  added_at?: string | null
  /** The URL as submitted, before normalisation. */
  raw_url?: string | null
  /**
   * FEED state, not a closure observation: ingest writes whatever the board
   * reported (`active = EXCLUDED.active`) and nothing ever clears it, so this
   * means "the board still lists this posting". Not comparable across
   * sources (jobright_* boards read ~100% active, fulltime ~15%). Use
   * `postingState()` rather than reading this directly to decide what a row
   * may claim.
   */
  active?: boolean
  /**
   * The `closed` check's verdict, which observes the POSTING rather than the
   * feed and runs uniformly across boards. null, and absent on deployments
   * predating the field, both mean nobody has checked, which must stay
   * distinct from 'closed'.
   */
  closed_verdict?: 'open' | 'closed' | null
  /** Scraper state as reported by the API (e.g. pending, done, failed). */
  extraction_status?: string | null
  /** Compensation, extracted from the posting when present. */
  comp_min?: number | null
  comp_max?: number | null
  comp_text?: string | null
  /**
   * The currency the posting stated, served by the jobs endpoints.
   * Null on the overwhelming majority: 452 of
   * 11,442 extracted amounts carry one, which is why nothing may assume
   * dollars from an amount alone. comp_period and comp_basis are NOT served,
   * so an hourly rate and a salary remain indistinguishable client-side.
   */
  comp_currency?: string | null
  /**
   * What the posting actually stated. comp_min and comp_max are ALWAYS
   * annualised, so an hourly rate and a salary arrive as the same shape and
   * render identically without this: $45/hr becomes roughly $94k and looks
   * like a salary that was never offered. Null on older rows where
   * extraction recorded no period, which means unstated rather than yearly.
   */
  comp_period?: 'year' | 'month' | 'week' | 'day' | 'hour' | null
  /** Free text describing the basis; null when the posting stated none. */
  comp_basis?: string | null
  /** True while the scraper/AI extraction has not finished for this row. */
  pending?: boolean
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

/**
 * Posting-intelligence signals on the job detail. Contract (job-scripts-ad):
 * ABSENCE BY OMISSION - a signal below its server-side sample floor, or
 * without its prerequisite data, is a MISSING key, never null or zero.
 * The client renders what arrives and nothing it doesn't; no verdict or
 * score fields exist by design (the user judges, the UI presents).
 */
export interface JobSignals {
  /** Dead-on-arrival rate for the job's board. Floor n>=30. */
  board_reliability?: {
    source: string
    dead_on_arrival: number
    sample_n: number
  }
  /** Purely observational; omitted whenever date_posted is unknown. */
  posting_age?: { posted_at: string; days_listed: number }
  /** Same company+title text under multiple URLs, scoped to a SINGLE
   *  source and separated in time (span_days > 14): cross-source
   *  syndication and same-day multi-URL rows are excluded server-side,
   *  not hedged about. Dates come from date_posted (no reseed artefact).
   *  The remaining uncertainty is the match itself: casefold text, NOT
   *  resolved corporate identity. */
  repost?: {
    title: string
    url_count: number
    first_posted_at: string
    last_posted_at: string
    span_days: number
  }
}

/** GET /user/jobs/{id}/detail: everything behind one board row. */
export interface JobDetail {
  /** Absent on older API deployments; the pane renders nothing then. */
  signals?: JobSignals
  job: {
    id: number
    url: string
    raw_url: string | null
    company: string | null
    title: string | null
    locations: string[]
    terms: string[]
    source: string
    /** See JobRow.ats. Absent on APIs predating the ATS filter. */
    ats?: string
    /** Feed state; see the note on JobRow.active. */
    active: boolean
    /** See JobRow.closed_verdict. Absent until ad's signals PR merges. */
    closed_verdict?: 'open' | 'closed' | null
    date_posted: string | null
    comp_min: number | null
    comp_max: number | null
    comp_text: string | null
    /**
     * The same three fields JobRow carries, and they were missing here too.
     * Two shapes describing the same posting dropped the same columns at the
     * same boundary, which is how one surface can be honest about a currency
     * while the one next to it is not.
     */
    comp_currency?: string | null
    comp_period?: 'year' | 'month' | 'week' | 'day' | 'hour' | null
    comp_basis?: string | null
    created_at: string | null
  }
  row: {
    status: JobStatus | null
    date_applied: string | null
    notes: string | null
    size: string | null
    recruiter: string | null
    connection1: string | null
    connection2: string | null
    documents: string | null
    hidden: boolean
    created_at: string | null
    updated_at: string | null
  } | null
  history: Array<{
    old_status: string | null
    new_status: string | null
    created_at: string
  }>
  /** Full cached posting text; can be tens of KB. */
  content: string | null
  content_fetched_at: string | null
  checks: Array<{
    check_type: string
    status: string
    reason: string | null
    model: string | null
    created_at: string
  }>
  filter_verdicts: Array<{
    name: string
    enabled: boolean
    status: string | null
    reason: string | null
    model: string | null
    created_at: string | null
  }>
  /**
   * The person's application to this posting, at the stage its mail puts
   * it (one at most; a dismissed one is null). Absent on an API that
   * predates it, which renders nothing rather than "not applied".
   */
  application?: {
    application_id: number
    stage: string
    event_count: number
    last_event_at: string | null
  } | null
}

export type ReportKind = 'stale' | 'wrong_data' | 'closed' | 'other'

/**
 * GET /user/funnel. `reached`/`of` are shipped instead of a percentage on
 * purpose: "299 of 714" is the honest prose, and a client that divides
 * them re-creates the worse number this endpoint replaces. Entries under
 * `min_sample` applications carry below_sample_floor and must render as
 * counts, never as rates. `excluded_stages` are stages deliberately not
 * counted (with the reason), which is a different thing from a stage
 * nobody reached.
 */
export interface FunnelStage {
  stage: string
  reached: number
  of: number
}

export interface FunnelEntry {
  applications: number
  stages: FunnelStage[]
  below_sample_floor: boolean
}

export interface FunnelResponse {
  overall: FunnelEntry
  /** Sorted by applications descending. Applications with no tracked
   *  posting arrive under the literal source "(not from a tracked
   *  posting)", never null. */
  by_source: Array<FunnelEntry & { source: string }>
  excluded_stages: Array<{ stage: string; reason: string }>
  min_sample: number
}

export interface StatsResponse {
  totals: {
    /** Postings the person can see: the board, less what they hid. */
    visible: number
    /** Postings the person acted on (person state). */
    acted_on: number
    /** The old user_jobs counts, still served. */
    applied: number
    hidden: number
  }
  /** status '' = rows the user has not touched (shown as "Not Applied"). */
  by_status: Array<{ status: JobStatus | ''; count: number }>
  by_source: Array<{
    source: string
    total: number
    with_status: number
    applied: number
  }>
  applied_by_week: Array<{ week: string; count: number }>
  /** Per-source status breakdown; '' status = rows the user has not touched. */
  by_source_status?: Array<{ source: string; status: string; count: number }>
}
