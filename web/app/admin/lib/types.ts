export interface QueryRow {
  /** Which fleet worker ran this (null on pre-deploy rows). */
  worker?: string | null
  /** Catalog job behind this url (null when the url left the catalog). */
  job_id?: number | null
  /** The job's source board. */
  source?: string | null
  /** For custom checks: which filter (display) and its verdict-cache key. */
  filter_name?: string | null
  prompt_hash?: string | null
  id: number
  created_at: string
  config_name: string | null
  url: string | null
  check_type: string | null
  status: string | null
  reason: string | null
  model: string | null
  reasoning_effort: string | null
  company: string | null
  job_title: string | null
  instructions: string | null
  input_content: string | null
  parsed_json: string | null
  prompt_tokens: number | null
  completion_tokens: number | null
  total_tokens: number | null
  cached_tokens: number | null
  reasoning_tokens: number | null
  duration_ms: number | null
  error: string | null
}

export interface ListParams {
  /** Comma list of user ids (job-scripts #362): a user's rows are the
   *  custom verdicts their filters produced. */
  user?: string
  check_type?: string
  status?: string
  config?: string
  url?: string
  q?: string
  /** Restrict to these job sources (CSV on the wire). */
  sources?: string[]
  /** Trigram-search page content (input_content) too, not just metadata. */
  deep?: boolean
  /** One prompt version, which is the scope every filter-insight count is
   *  computed over. Paired with check_type it also puts
   *  idx_ai_queries_prompt_hash (check_type, prompt_hash) to work, so the
   *  reason regex scans one version's rows rather than the whole log. */
  prompt_hash?: string
  /** Rejection-reason taxonomy key, from the filter-insight breakdown. The
   *  API matches it with the same predicate the classifier uses, so a count
   *  there drills to exactly the rows it counted. */
  reason_group?: string
  /** Restrict to rejections whose reason decided on absent data rather than
   *  on data that fell short. */
  evidence_missing?: boolean
  sort?: string
  dir?: 'asc' | 'desc'
  page: number
  pageSize: number
}

export interface ListResult {
  rows: QueryRow[]
  total: number
  page: number
  pageSize: number
  hasMore: boolean
  /** The params this endpoint accepts as filters (job-scripts #362), by
   *  presence; "user" in it is what renders the user filter. */
  filterable?: string[]
  /** The sorts applied, in order, and the keys that may be sorted on
   *  (job-scripts #483). Presence of `sorts` is the multi-sort probe. */
  sorts?: Array<{ key: string; dir: 'asc' | 'desc' }>
  sortable?: string[]
}

export interface FilterOptions {
  check_types: string[]
  statuses: string[]
  configs: string[]
}

export interface JobSummary {
  url: string
  company: string | null
  job_title: string | null
  config_name: string | null
  checks: number
  passed: number
  rejected: number
  failed: number
  total_tokens: number
  last_seen: string
  verdict: 'passed' | 'rejected' | 'other'
}

export interface JobListParams {
  /** Comma-separated source names (the endpoint takes a set). */
  sources?: string
  q?: string
  config?: string
  verdict?: string
  /** Server-side sort: a comma-separated key list on multi-sort APIs
   *  (accepted keys per the `sortable` echo), a single key otherwise. */
  sort?: string
  /** Matching comma-separated directions; a missing entry means desc. */
  dir?: string
  first: number
  after: string | null
}

/** The checked postings connection (job-scripts `GET /admin/jobs`). */
export interface JobListResult {
  nodes: JobSummary[]
  page_info: { end_cursor: string | null; has_next_page: boolean }
  total_count: number
  /** Echo of the sorts applied, in order; present only on APIs that
   *  accept comma-separated multi-sort (its presence is the probe). */
  sorts?: Array<{ key: string; dir: 'asc' | 'desc' }>
  /** The whitelisted sort keys, echoed beside `sorts`. */
  sortable?: string[]
}
