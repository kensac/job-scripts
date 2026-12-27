import { AdminApiError, adminFetch, pageInfo, toArray } from './client'
import type { Connection } from '../connection'

export interface AdminSourceRequest {
  id: string
  url: string
  note: string | null
  status: 'open' | 'added' | 'dismissed'
  resolution_note: string | null
  requester_email: string | null
  requester_name: string | null
  created_at: string
}

/** The requests inbox (job-scripts `GET /admin/source-requests`), newest
 * first: the `first` requests after the cursor `after`. `total_count` is
 * the whole selection, which the Requests count reads. */
export async function listSourceRequestsAdmin(
  status: 'open' | 'added' | 'dismissed' | 'all',
  first: number,
  after: string | null = null,
): Promise<Connection<AdminSourceRequest>> {
  const q = new URLSearchParams({ status, first: String(first) })
  if (after) q.set('after', after)
  const r = await adminFetch<Partial<Connection<AdminSourceRequest>>>(
    'GET',
    `/admin/source-requests?${q}`,
  )
  return {
    nodes: toArray<AdminSourceRequest>(r?.nodes),
    page_info: pageInfo(r?.page_info),
    total_count: r?.total_count ?? null,
  }
}

export function resolveSourceRequest(
  id: string,
  action: 'added' | 'dismissed',
  note: string,
): Promise<void> {
  return adminFetch('POST', `/admin/source-requests/${id}/resolve`, {
    action,
    note,
  })
}

export interface AdminSourceFields {
  description?: string
  /** The employer a company board belongs to. The API requires it for Lever,
   * Ashby and Workday boards, which never name their company. */
  company?: string
  /** Case-insensitive regex a title must match to be ingested; empty takes
   * every posting. What keeps a whole-company board affordable. */
  title_pattern?: string
  /** Hours between pulls (1..168). The API validates bounds and refuses
   * with its own sentence; callers pass raw input through rather than
   * validating twice. */
  ingest_interval_hours?: number
  /** Pull at least every N hours (optional, 1..168); null clears it. */
  pull_cap_hours?: number | null
}

export function createAdminSource(
  name: string,
  listingsUrl: string,
  fields: AdminSourceFields = {},
  active = true,
): Promise<void> {
  return adminFetch('POST', '/admin/sources', {
    name,
    listings_url: listingsUrl,
    active,
    ...fields,
  })
}

export function patchAdminSource(
  name: string,
  patch: AdminSourceFields & { listings_url?: string; active?: boolean },
): Promise<void> {
  return adminFetch(
    'PATCH',
    `/admin/sources/${encodeURIComponent(name)}`,
    patch,
  )
}

export interface SourceSwitchResult {
  /** Echoes what was sent; null when that setter was not in the request. */
  active: boolean | null
  ingest_interval_hours: number | null
  /** Every source the selectors matched. */
  selected: string[]
  /** The subset not already at the requested values. Surfaces render BOTH
   *  numbers ("12 selected, 9 switched off"): a row already there was not
   *  changed, and reporting it as changed would be the old
   *  claimed-a-write-that-did-not-happen bug in aggregate. */
  changed: string[]
}

/**
 * POST /admin/sources/switch: one write sets a whole category of boards.
 * The selection is the union of the selectors given; at least one setter
 * (active, ingest_interval_hours) is required. The API refuses an empty
 * selection (400 NO_SELECTION), a setter-less request (400
 * NOTHING_TO_SET) and an unknown group (404); each carries its reason
 * for the caller to surface.
 */
export async function switchAdminSources(p: {
  active?: boolean
  ingest_interval_hours?: number
  kind?: string
  group?: string
  names?: string[]
}): Promise<SourceSwitchResult> {
  const r = await adminFetch<SourceSwitchResult>(
    'POST',
    '/admin/sources/switch',
    p,
  )
  return {
    active: typeof r?.active === 'boolean' ? r.active : null,
    ingest_interval_hours:
      typeof r?.ingest_interval_hours === 'number'
        ? r.ingest_interval_hours
        : null,
    selected: toArray<string>(r?.selected),
    changed: toArray<string>(r?.changed),
  }
}

export interface IngestSummaryRow {
  name: string
  active: boolean
  company: string | null
  ingest_interval_hours: number | null
  groups: string[]
  pulls: number
  failed_pulls: number
  fetched: number
  kept: number
  cached: number
  fetch_failed: number
  gone: number
  /** Null with pulls 0 means no pull in the window: a state to render,
   *  not a missing row. */
  last_pull_at: string | null
  new_jobs: number
}
export interface IngestSummaryReport {
  hours: number
  /** Server-ordered: new_jobs desc, then name. Do not re-sort by default. */
  rows: IngestSummaryRow[]
  totals: {
    pulls: number
    failed_pulls: number
    fetched: number
    kept: number
    cached: number
    fetch_failed: number
    gone: number
    new_jobs: number
  }
}

/** GET /admin/ingest: what the boards delivered over the window (#322). */
export async function getIngestSummary(
  hours = 24,
): Promise<IngestSummaryReport> {
  const r = await adminFetch<IngestSummaryReport>(
    'GET',
    `/admin/ingest?hours=${hours}`,
  )
  return {
    hours: typeof r?.hours === 'number' ? r.hours : hours,
    rows: toArray(r?.rows),
    totals: {
      pulls: r?.totals?.pulls ?? 0,
      failed_pulls: r?.totals?.failed_pulls ?? 0,
      fetched: r?.totals?.fetched ?? 0,
      kept: r?.totals?.kept ?? 0,
      cached: r?.totals?.cached ?? 0,
      fetch_failed: r?.totals?.fetch_failed ?? 0,
      gone: r?.totals?.gone ?? 0,
      new_jobs: r?.totals?.new_jobs ?? 0,
    },
  }
}

export interface AdminSource {
  name: string
  listings_url: string | null
  description?: string | null
  /** Employer for a company board; null for an aggregator. */
  company?: string | null
  /** Regex a title must match to be ingested; null takes everything. */
  title_pattern?: string | null
  /** Board format read off the listings URL (greenhouse, lever, ashby,
   *  workday, smartrecruiters, oracle, workable, markdown, sheet_era; the
   *  UI never enumerates these, it reads them off the rows): the category
   *  the switch endpoint
   *  selects by. Absent on API deployments predating it, which is the
   *  feature-detect for the whole category-switch UI. */
  kind?: string
  /** Hours between pulls of this source (1..168, default 1). Absent on
   *  API deployments predating it, which hides every interval control:
   *  the deployed PATCH would silently drop the field otherwise. */
  ingest_interval_hours?: number
  /** Pull at least every N hours (optional): the source's own cap, null for
   *  none. Absent on API deployments predating it, which keep the editor on
   *  ingest_interval_hours. */
  pull_cap_hours?: number | null
  active?: boolean
  created_at?: string | null
  /** Catalog size: how many jobs this source has contributed. */
  jobs?: number
  /** How many users subscribe to this source. */
  subscribers?: number
  /** This source's last finished pull, computed by the API; one still in
   *  flight is `task`. Replaces
   *  scanning recent tasks client-side, which silently blanked any source
   *  that had not ingested inside the scanned window. */
  last_ingest_status?: string | null
  last_ingest_at?: string | null
  /** Why the last pull failed. Nothing surfaced this before. */
  last_ingest_error?: string | null
  /** This board's pull in flight (job-scripts #403): the row's Pull is
   *  disabled from it. Absent on older APIs. */
  task?: {
    id: string | number
    status: string
    created_at?: string | null
  } | null
  /**
   * When this source last contributed a posting we had not seen. The
   * number that retires a source, and the only one that can:
   * last_ingest_at says the fetch worked, this says the fetch found
   * anything. NULL means it never has; the KEY absent means an API
   * deployment predating the field, which must not render as 'never'.
   */
  last_new_posting_at?: string | null
  /** All bundles this source belongs to, active or not, sorted. Absent
   *  on API deployments predating it. */
  groups?: string[]
  /** Present when falling back to the non-admin /sources list. */
  enabled?: boolean
}

/**
 * POST /admin/sources/{name}/pattern-preview (#323): what a candidate
 * title pattern would admit, judged against every title the board has
 * listed (catalog plus screened). Writes nothing; the pattern that goes
 * live is whichever one the admin chooses after seeing both sides.
 */
export interface PatternPreview {
  source: string
  title_pattern: string
  /** Every title judged: catalog plus screened. */
  titles: number
  admitted: number
  excluded: number
  /** Screened titles the candidate would admit. */
  would_add: number
  /** Catalog titles the candidate would no longer admit. */
  would_drop: number
  samples: { admitted: string[]; excluded: string[] }
}

export async function previewSourcePattern(
  name: string,
  titlePattern: string,
  samples = 25,
): Promise<PatternPreview> {
  const r = await adminFetch<PatternPreview>(
    'POST',
    `/admin/sources/${encodeURIComponent(name)}/pattern-preview`,
    { title_pattern: titlePattern, samples },
  )
  return {
    source: r?.source ?? name,
    title_pattern: r?.title_pattern ?? titlePattern,
    titles: r?.titles ?? 0,
    admitted: r?.admitted ?? 0,
    excluded: r?.excluded ?? 0,
    would_add: r?.would_add ?? 0,
    would_drop: r?.would_drop ?? 0,
    samples: {
      admitted: toArray<string>(r?.samples?.admitted),
      excluded: toArray<string>(r?.samples?.excluded),
    },
  }
}

export interface ScreenedPosting {
  url: string
  company: string | null
  title: string
  locations: string[]
  date_posted: string | null
  /** The pattern that screened it, as it stood at the time. */
  pattern: string | null
  first_seen_at: string | null
  last_seen_at: string | null
}

/** GET /admin/sources/{name}/screened: the postings the board lists that
 *  its pattern did not admit, newest listing first (#323). */
export async function listScreenedPostings(
  name: string,
  limit = 100,
  offset = 0,
): Promise<{ rows: ScreenedPosting[]; total: number; has_more: boolean }> {
  const q = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  })
  const r = await adminFetch<{
    rows?: ScreenedPosting[]
    total?: number
    has_more?: boolean
  }>('GET', `/admin/sources/${encodeURIComponent(name)}/screened?${q}`)
  return {
    rows: toArray(r?.rows),
    total: typeof r?.total === 'number' ? r.total : 0,
    has_more: Boolean(r?.has_more),
  }
}

/**
 * Every source name, for pickers and filters (shape=names). The API also
 * sends each name's active flag, kind and bundles; no caller reads them, so
 * they stop here instead of riding to the browser (8,375 names: 1 MB with
 * them, a quarter of that without). Falls back to the full list on an API
 * predating the shape.
 */
export async function listAdminSourceNames(): Promise<string[]> {
  try {
    const r = await adminFetch<{ sources?: unknown }>(
      'GET',
      '/admin/sources?shape=names',
    )
    return toArray<{ name?: unknown }>(r?.sources)
      .map((s) => s.name)
      .filter((name): name is string => typeof name === 'string')
  } catch (e) {
    if (e instanceof AdminApiError && e.status === 404) {
      const { sources } = await listAdminSources()
      return sources.map((s) => s.name)
    }
    throw e
  }
}

/** An active source whose most recent pull failed. */
export interface FailingPull {
  name: string
  error: string | null
  at: string | null
}

/**
 * The catalog in numbers (shape=counts): totals, active sources per board
 * kind, and pull health over the active sources by their latest pull, with
 * the failing ones listed. What a dashboard panel needs, without the 4.4 MB
 * ledger.
 */
export interface AdminSourceCounts {
  sources: number
  active: number
  by_kind: Record<string, number>
  pulled_ok_24h: number
  stale: number
  failing: FailingPull[]
  bundles: number
}

export function getAdminSourceCounts(): Promise<AdminSourceCounts> {
  return adminFetch('GET', '/admin/sources?shape=counts')
}

/**
 * One stored source row, every column (title_pattern included, which
 * shape=full stopped carrying once the catalog passed 1,700 rows and the
 * repeated bundle regex was half the body). NOT_FOUND for an unknown
 * name; 404 also on a deploy predating the endpoint, which the drawer
 * reads as "the list row is all there is".
 */
export function getAdminSource(name: string): Promise<AdminSource> {
  return adminFetch('GET', `/admin/sources/${encodeURIComponent(name)}`)
}

/**
 * Source list for management. Prefers GET /v1/admin/sources; if that is not
 * deployed yet (404), falls back to the public /v1/sources list (which has
 * no global active flag, so `active` comes back undefined).
 */
export async function listAdminSources(): Promise<{
  sources: AdminSource[]
  adminShape: boolean
}> {
  try {
    const r = await adminFetch<{ sources: AdminSource[] }>(
      'GET',
      '/admin/sources',
    )
    return { sources: toArray(r?.sources), adminShape: true }
  } catch (e) {
    if (e instanceof AdminApiError && e.status === 404) {
      const r = await adminFetch<{ sources: AdminSource[] }>('GET', '/sources')
      return { sources: toArray(r?.sources), adminShape: false }
    }
    throw e
  }
}

export interface IngestTask {
  source: string
  task_id: string
}

/**
 * Off-cycle pull: workers already ingest every active source hourly; this
 * triggers an extra run now. Omit sources to pull all active ones.
 */
export async function startIngest(sources?: string[]): Promise<{
  tasks: IngestTask[]
  /** Boards skipped because a pull was already queued or running
   *  (job-scripts #403); absent on older APIs. */
  in_flight?: IngestTask[]
}> {
  const r = await adminFetch<{ tasks: IngestTask[]; in_flight?: unknown }>(
    'POST',
    '/admin/ingest',
    sources && sources.length > 0 ? { sources } : {},
  )
  return {
    tasks: toArray(r?.tasks),
    ...(Array.isArray(r?.in_flight)
      ? { in_flight: r.in_flight as IngestTask[] }
      : {}),
  }
}

/** What still hangs off a source when a delete is refused. */
export interface SourceAttachment {
  jobs: number
  subscribers: number
  board_rows: number
}

/**
 * Permanent source deletion. Without force the API refuses (409
 * SOURCE_IN_USE) while anything still references the source; that refusal
 * comes back as `blocked` with the attached counts so the UI can show what
 * would be orphaned instead of a generic error. `force` overrides
 * deliberately; there is no undo.
 */
export async function deleteAdminSource(
  name: string,
  force = false,
): Promise<
  | { ok: true; was_attached: boolean }
  | { blocked: SourceAttachment; message: string }
> {
  try {
    const r = await adminFetch<{ ok?: boolean; was_attached?: boolean }>(
      'DELETE',
      `/admin/sources/${encodeURIComponent(name)}${force ? '?force=true' : ''}`,
    )
    return { ok: true, was_attached: Boolean(r?.was_attached) }
  } catch (e) {
    if (e instanceof AdminApiError && e.code === 'SOURCE_IN_USE') {
      const d = e.detail as {
        attached?: Partial<SourceAttachment>
        detail?: { attached?: Partial<SourceAttachment> } | string
        error?: { attached?: Partial<SourceAttachment> }
      } | null
      const a =
        (typeof d?.detail === 'object' ? d.detail?.attached : undefined) ??
        d?.attached ??
        d?.error?.attached
      return {
        blocked: {
          jobs: a?.jobs ?? 0,
          subscribers: a?.subscribers ?? 0,
          board_rows: a?.board_rows ?? 0,
        },
        message: e.message,
      }
    }
    throw e
  }
}

export interface AdminSourceGroup {
  name: string
  members: string[]
  description?: string | null
}

/** The one-click bundles ("source groups"), via the public list endpoint. */
export async function listSourceGroupsAdmin(): Promise<AdminSourceGroup[]> {
  const r = await adminFetch<{ groups: AdminSourceGroup[] }>(
    'GET',
    '/source-groups',
  )
  return toArray(r?.groups)
}

/** Deletes a bundle. Removes only the pack itself, never member sources. */
export function deleteSourceGroup(name: string): Promise<void> {
  return adminFetch(
    'DELETE',
    `/admin/source-groups/${encodeURIComponent(name)}`,
  )
}

export function upsertSourceGroup(
  name: string,
  members: string[],
  description?: string,
): Promise<void> {
  return adminFetch(
    'POST',
    `/admin/source-groups/${encodeURIComponent(name)}`,
    {
      members,
      description,
    },
  )
}

/* ------------------------------------------------------ source analytics */

/**
 * A proportion that refuses to be a bare number.
 *
 * The API returns `value: null` whenever `denominator < min_sample`, and
 * sends the numerator and denominator ALWAYS so the client can render "2 of
 * 7" instead. Never substitute 0 for a null value: a null rate means "not
 * enough data to say", and 0% is a claim the endpoint was built to avoid.
 * `denominator === 0` is a rate that was never measured at all and should
 * render as nothing.
 */
export interface Rate {
  value: number | null
  numerator: number
  denominator: number
  below_floor: boolean
}

export interface FunnelStage {
  checked: number
  passed: number
  rejected: number
  pass_rate: Rate
  /** How much of the board this stage has actually seen. */
  coverage: Rate
}

export interface CustomFunnelStage extends FunnelStage {
  /** One job judged by three filters is three evaluations but one job; both
   * denominators are real and they answer different questions. */
  evaluations: number
  evaluations_passed: number
}

export interface SourceAnalyticsRow {
  source: string
  /** False for a board that has postings but no row in `sources`. */
  configured: boolean
  listings_url: string | null
  source_active: boolean | null
  inventory: {
    total: number
    active: number
    inactive: number
    /**
     * NOT comparable across boards. `jobs.active` is written from the feed
     * and never cleared, so a board whose feed lists only live postings sits
     * at 100% forever. `reports_inactive` says which kind of board this is,
     * and only boards that share its value can be compared on this number.
     * The uniform instrument is the closed-check funnel.
     */
    active_share: Rate
    reports_inactive: boolean
  }
  freshness: {
    with_date_posted: Rate
    median_age_days: number | null
    p90_age_days: number | null
    posted_7d: number
    posted_30d: number
    /** Bounded below by the last reseed: this is load time, not discovery. */
    first_loaded_at: string | null
    last_loaded_at: string | null
  }
  ingest: {
    runs: number
    succeeded: number
    failed: number
    last_success_at: string | null
    last_failure_at: string | null
    success_rate: Rate
  }
  funnel: {
    closed: FunnelStage
    clearance: FunnelStage
    custom: CustomFunnelStage
  }
  decay: {
    /** Did the FIRST closed-check already say closed. Well powered, and the
     * one figure on this endpoint that can be stated plainly. */
    dead_on_arrival: Rate
    still_open: Rate
  }
  spend: {
    /**
     * "all_time". Served because /admin/spend defaults to 30 days and this
     * does not, so a reader comparing the two was comparing a lifetime
     * against a month with nothing on either page saying so.
     */
    window?: string
    calls: number
    total_tokens: number
    cost_usd: number
    /** Unpriced calls are the scrape-only checks and any model missing from
     * the price table, so this keeps "cheap" distinct from "partly priced". */
    priced_coverage: Rate
    by_model: Array<{
      model: string
      calls: number
      total_tokens: number
      cost_usd: number | null
    }>
  }
  overlap: {
    keyed_jobs: number
    shared_with_other_source: number
    duplicated_share: Rate
    exclusive: number
  }
  board_yield: {
    /** Postings someone acted on (person state). */
    acted_on: number
    /** Postings someone's filters picked. */
    working_set: number
    /** Postings someone can see (the computed board). */
    visible: number
    with_status: number
    applied: number
    users: number
    apply_rate: Rate
  }
  /**
   * The filter params for the rows behind each number, built server-side so
   * an aggregate and its drill cannot drift apart. These are API paths; the
   * UI translates them to its own routes rather than reconstructing the
   * filter, so the two stay tied together.
   */
  drill: {
    jobs: string
    queries: string
    closed_rejected: string
    clearance_rejected: string
    custom_rejected: string
  }
}

export interface SourceAnalytics {
  /** The boards after the cursor that match the search, in the requested
   * order: a connection (job-scripts api.connections). */
  nodes: SourceAnalyticsRow[]
  page_info: { end_cursor: string | null; has_next_page: boolean }
  /** How many boards match the search in all. */
  total_count: number
  min_sample: number
  /** Server-authored qualifications, rendered verbatim. */
  caveats: string[]
  /** The first boards with no postings at all, whatever the search. */
  no_postings: string[]
  no_postings_total: number
}

export type SourceAnalyticsSort =
  'source' | 'total' | 'still_open' | 'doa' | 'clearance' | 'cost' | 'apply'

export interface SourceAnalyticsQuery {
  first: number
  after?: string
  minSample: number
  q?: string
  sort: SourceAnalyticsSort
  dir: 'asc' | 'desc'
}

export async function getSourceAnalytics(
  query: SourceAnalyticsQuery,
): Promise<SourceAnalytics> {
  const params = new URLSearchParams({
    first: String(query.first),
    min_sample: String(query.minSample),
    sort: query.sort,
    dir: query.dir,
  })
  if (query.q) params.set('q', query.q)
  if (query.after) params.set('after', query.after)
  const r = await adminFetch<SourceAnalytics>(
    'GET',
    `/analytics/sources?${params}`,
  )
  return {
    nodes: toArray<SourceAnalyticsRow>(r?.nodes),
    page_info: {
      end_cursor: r?.page_info?.end_cursor ?? null,
      has_next_page: r?.page_info?.has_next_page ?? false,
    },
    total_count: r?.total_count ?? 0,
    min_sample: r?.min_sample ?? query.minSample,
    caveats: toArray<string>(r?.caveats),
    no_postings: toArray<string>(r?.no_postings),
    no_postings_total: r?.no_postings_total ?? 0,
  }
}

// ---- Host budgets (job-scripts #384): the pace the fleet learns ---------

export interface HostBudget {
  host: string
  /** One fleet egress address (server-1, server-2, desktop, ...). */
  egress_group: string
  /** The learned gap between pulls from this address; 0 before any. */
  pace_seconds: number
  next_allowed_at: string | null
  /** True while next_allowed_at is ahead. */
  closed: boolean
  ok: number
  refused: number
  updated_at: string | null
  /** Refused three or more times with nothing ever accepted (job-scripts
   *  #386): the gap sits at its cap and the address probes the host once
   *  every fifteen minutes. A different state from backing off. Absent
   *  on older APIs. */
  blocked?: boolean
}
export interface HostDeferred {
  host: string
  count: number
  soonest_not_before: string | null
}
export interface HostBudgets {
  budgets: HostBudget[]
  /** Pulls waiting per host, by presence (asked of the API). */
  deferred?: HostDeferred[]
}
export async function listHostBudgets(): Promise<HostBudgets> {
  const r = await adminFetch<{ budgets?: unknown; deferred?: unknown }>(
    'GET',
    '/admin/host-budgets',
  )
  return {
    budgets: toArray<HostBudget>(r?.budgets),
    ...(Array.isArray(r?.deferred)
      ? { deferred: r.deferred as HostDeferred[] }
      : {}),
  }
}
