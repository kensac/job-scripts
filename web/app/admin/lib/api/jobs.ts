import type {
  ColumnFilter,
  FilterField,
} from '@/lib/jobs/tracker/column-filters'
import type { PostingPath } from '../decision-path'
import type { JobListParams, JobListResult, QueryRow } from '../types'
import { adminFetch, filterableEcho, pageInfo, toArray } from './client'
import type { Connection } from '../connection'

export async function getJobTimeline(url: string): Promise<QueryRow[]> {
  const r = await adminFetch<{ rows: QueryRow[] } | QueryRow[]>(
    'GET',
    `/admin/jobs/timeline?url=${encodeURIComponent(url)}`,
  )
  return toArray(Array.isArray(r) ? r : r?.rows)
}

export async function listJobs(p: JobListParams): Promise<JobListResult> {
  const q = new URLSearchParams()
  if (p.q) q.set('q', p.q)
  if (p.config) q.set('config', p.config)
  if (p.verdict) q.set('verdict', p.verdict)
  if (p.sources) q.set('sources', p.sources)
  if (p.sort) q.set('sort', p.sort)
  if (p.dir) q.set('dir', p.dir)
  q.set('first', String(p.first))
  if (p.after) q.set('after', p.after)
  const r = await adminFetch<Partial<JobListResult>>('GET', `/admin/jobs?${q}`)
  return {
    nodes: toArray(r?.nodes),
    page_info: pageInfo(r?.page_info),
    total_count: r?.total_count ?? 0,
    // By presence: absent on APIs predating multi-sort.
    ...(Array.isArray(r?.sorts) ? { sorts: r.sorts } : {}),
    ...(Array.isArray(r?.sortable) ? { sortable: r.sortable } : {}),
  }
}

export async function getJobResponses(url: string): Promise<QueryRow[]> {
  const r = await adminFetch<{ rows: QueryRow[] } | QueryRow[]>(
    'GET',
    `/admin/jobs/responses?url=${encodeURIComponent(url)}`,
  )
  return toArray(Array.isArray(r) ? r : r?.rows)
}

/** Every published board's and enabled filter's path for one posting, or,
 * with `boardUser`, that person's filters and personal board. */
export async function getJobPath(
  url: string,
  boardUser: string | null,
): Promise<PostingPath> {
  const q = new URLSearchParams({ url })
  if (boardUser) q.set('board_user', boardUser)
  return adminFetch<PostingPath>('GET', `/admin/jobs/path?${q}`)
}

/** One catalog posting (GET /admin/jobs/catalog, posting_inspection.py). */
export type CatalogPosting = {
  job_id: number
  url: string
  company: string | null
  title: string | null
  source: string | null
  locations: string[]
  date_posted: string | null
  added_at: string
  available: boolean
  /** Latest page verification: 'open', 'closed', or null when unchecked. */
  closed: 'open' | 'closed' | null
  /** Null unless the read named a board_user. */
  on_board: boolean | null
}

/** A connection (job-scripts api.connections). `total_count` is null unless
 * the read asked for it with `with_total`: an exact count over the catalog
 * takes over a second. */
export type CatalogPage = {
  nodes: CatalogPosting[]
  page_info: Connection<never>['page_info']
  total_count: number | null
  column_filters: ColumnFilter[]
  filter_fields: FilterField[]
  sorts: { key: string; dir: 'asc' | 'desc' }[]
  sortable: string[]
}

/** Forwards the catalog query string as the API names it; the proxy
 * passes only the keys the endpoint reads. */
export async function listCatalogJobs(
  params: URLSearchParams,
): Promise<CatalogPage> {
  return adminFetch<CatalogPage>('GET', `/admin/jobs/catalog?${params}`)
}

export interface AdminReport {
  id: number
  status: 'open' | 'resolved' | 'dismissed'
  kind: string
  message: string
  corrections: Record<string, string> | null
  job_id: string
  url: string | null
  company: string | null
  title: string | null
  reporter_email: string | null
  job_list_slug?: string | null
  job_list_name?: string | null
  contact?: string | null
  created_at: string
}

export async function listReports(
  status: 'open' | 'resolved' | 'dismissed' | 'all',
  page: number,
  pageSize: number,
  user?: string,
): Promise<{
  rows: AdminReport[]
  has_more: boolean
  /** The kind vocabulary with labels, served by presence (job-scripts
   *  #360); absent on an older API, and the page keeps its fallback. */
  report_kinds?: Array<{ kind: string; label: string }>
  /** Whether POST /admin/jobs/{id}/close exists on this API (#361); the
   *  retire verb renders only when it does. */
  can_close_posting?: boolean
  /** The params this endpoint accepts as filters (job-scripts #362). */
  filterable?: string[]
}> {
  const q = new URLSearchParams({
    status,
    page: String(page),
    page_size: String(pageSize),
  })
  if (user) q.set('user', user)
  const r = await adminFetch<{
    rows: AdminReport[]
    has_more?: boolean
    report_kinds?: unknown
    can_close_posting?: unknown
    filterable?: unknown
  }>('GET', `/admin/reports?${q}`)
  const kinds = toArray<{ kind?: unknown; label?: unknown }>(
    r?.report_kinds,
  ).filter(
    (k): k is { kind: string; label: string } =>
      typeof k.kind === 'string' && typeof k.label === 'string',
  )
  return {
    rows: toArray(r?.rows),
    has_more: Boolean(r?.has_more),
    ...(Array.isArray(r?.report_kinds) ? { report_kinds: kinds } : {}),
    ...(typeof r?.can_close_posting === 'boolean'
      ? { can_close_posting: r.can_close_posting }
      : {}),
    ...filterableEcho(r?.filterable),
  }
}

export function resolveReport(
  id: number,
  action: 'resolved' | 'dismissed',
  note: string,
): Promise<void> {
  return adminFetch('POST', `/admin/reports/${id}/resolve`, { action, note })
}

export function patchAdminJob(
  jobId: string,
  patch: Partial<{
    company: string
    title: string
    locations: string[]
    terms: string[]
    active: boolean
  }>,
): Promise<void> {
  return adminFetch('PATCH', `/admin/jobs/${jobId}`, patch)
}

export function reparseJob(jobId: string): Promise<{ task_id?: string }> {
  return adminFetch('POST', `/admin/jobs/${jobId}/reparse`)
}

/**
 * Retire a posting for everyone (job-scripts #361): writes a rejected
 * closed verdict for its url, the same row the closed check writes, so it
 * leaves every board on the next read and reverify never re-opens it. A
 * verdict, not a flag: `active` (whether the board still lists it) is a
 * different fact and is untouched.
 */
export function closeAdminJob(
  jobId: string,
  reason?: string,
): Promise<{ job_id?: string; posting_closed?: boolean; reason?: string }> {
  return adminFetch('POST', `/admin/jobs/${jobId}/close`, {
    ...(reason ? { reason } : {}),
  })
}

export interface AdminLocation {
  /** The raw location string as postings carry it; the row key. */
  text: string
  country: string | null
  region: string | null
  city: string | null
  remote: boolean
  /** Which model classified it; the string "admin" for a hand
   *  correction, null only for a writer that named no model. */
  model: string | null
  classified_at: string
  /** Open postings carrying this exact string: what placing it would let
   *  location criteria reach. */
  open_postings: number
  /**
   * Every place the string names, in the order written (job-scripts
   * #369); the single country/region/city columns are its first entry.
   * By presence: an older API serves the columns alone.
   */
  places?: Array<{
    country: string | null
    region: string | null
    city: string | null
  }>
}

/**
 * GET /admin/locations, a connection. `unplaced` reads the strings the
 * classifier could not place, most open postings first; otherwise every
 * string, newest classification first. `unplaced_count` and
 * `unplaced_open_postings` size the worklist whatever the filters.
 */
export interface AdminLocations {
  nodes: AdminLocation[]
  page_info: Connection<never>['page_info']
  total_count: number
  total_all: number
  unplaced_count: number
  unplaced_open_postings: number
}

export async function listAdminLocations(p: {
  q?: string
  unplaced: boolean
  first: number
  after: string | null
}): Promise<AdminLocations> {
  const q = new URLSearchParams({ first: String(p.first) })
  if (p.after) q.set('after', p.after)
  if (p.q) q.set('q', p.q)
  if (p.unplaced) q.set('unplaced', 'true')
  const r = await adminFetch<Partial<AdminLocations>>(
    'GET',
    `/admin/locations?${q}`,
  )
  return {
    nodes: toArray(r?.nodes),
    page_info: pageInfo(r?.page_info),
    total_count: r?.total_count ?? 0,
    total_all: r?.total_all ?? 0,
    unplaced_count: r?.unplaced_count ?? 0,
    unplaced_open_postings: r?.unplaced_open_postings ?? 0,
  }
}

/** PUT /admin/locations/{text}: hand-correct one string's place. The
 *  API validates (ISO-2 uppercase country, US state / CA province
 *  region) and refuses with its own sentence. */
export function putAdminLocation(
  text: string,
  patch: {
    country: string | null
    region: string | null
    city: string | null
    remote: boolean
    /** The whole list for a multi-place string (max 20); wins over the
     *  single fields when both are sent. Sent only when the row served
     *  `places`, so an older API never receives a key it would drop. */
    places?: Array<{ country: string; region?: string; city?: string }>
  },
): Promise<void> {
  return adminFetch(
    'PUT',
    `/admin/locations/${encodeURIComponent(text)}`,
    patch,
  )
}

export interface JobProfilePopulation {
  value: string
  count: number
}

export interface JobProfileTaskStatus {
  id: number
  status: string
  progress: { done?: number; total?: number; label?: string } | null
  error: string | null
  created_at: string
  finished_at: string | null
}

export interface JobProfileReport {
  classifier_version: string
  model: string
  classifications: number
  distinct_jobs: number
  superseded_observations: number
  output_tokens_p95: number | null
  output_tokens_p99: number | null
  output_tokens_max: number | null
  finish_reasons: JobProfilePopulation[]
  role_families: JobProfilePopulation[]
  career_stages: JobProfilePopulation[]
  latest_task: JobProfileTaskStatus | null
}

export function getJobProfileReport(): Promise<JobProfileReport> {
  return adminFetch('GET', '/admin/job-profiles/report')
}

export function runJobProfiles(): Promise<{ task_id: number }> {
  return adminFetch('POST', '/admin/job-profiles/run')
}
