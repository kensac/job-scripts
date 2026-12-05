'use client'

import { rememberStatusMeta, type StatusMeta } from '../status-meta'
import {
  TrackerApiError,
  type ExplainResult,
  type FunnelResponse,
  type JobDetail,
  type JobPatch,
  type JobRow,
  type ReportKind,
  type StatsResponse,
} from '../types'
import { call, coalesce, toArray } from './request'

/**
 * Row normalisation: the API serialises job_id as a number, but AG Grid's
 * row map keys are strings (getRowId output) - a numeric id makes every
 * later getRowNode(jobId) lookup miss silently, so edits persist without
 * the grid reacting. Coerce once at the edge. Also maps scraper state to
 * the pending flag the grid renders as a muted row.
 */
function mapPending(r: JobRow): JobRow {
  return {
    ...r,
    job_id: String(r.job_id),
    pending:
      r.pending ??
      (r.extraction_status != null &&
        r.extraction_status !== 'done' &&
        r.extraction_status !== 'failed'),
  }
}

export interface JobOptions {
  statuses: string[]
  not_applied_sentinel: string
  sources: string[]
  /** ATS labels counted over the visible board, most first; the filter
   *  control lists only these. Absent on APIs predating the ATS filter. */
  ats?: Array<{ ats: string; count: number }>
  /** Per-status meaning (job-scripts #360), by presence; see status-meta. */
  status_meta?: StatusMeta[]
  /** The report-kind vocabulary with labels, by presence. */
  report_kinds?: Array<{ kind: string; label: string }>
}

/** ATS labels with their counts; malformed entries are dropped. */
function atsCounts(v: unknown): Array<{ ats: string; count: number }> {
  return toArray<Record<string, unknown>>(v)
    .filter(
      (a): a is { ats: string; count: number } =>
        typeof a.ats === 'string' && typeof a.count === 'number',
    )
    .map((a) => ({ ats: a.ats, count: a.count }))
}

const inflightOptions = { p: null as Promise<JobOptions> | null }

/**
 * Board control options, generated from data server-side: the status
 * canon plus anything already in use on this user's rows, and their
 * subscribed sources. One source of truth for the pill menu, the status
 * filter, and bulk set-status.
 */

export function getJobOptions(): Promise<JobOptions> {
  return coalesce(inflightOptions, () =>
    call<Record<string, unknown>>('GET', '/user/jobs/options').then((o) => {
      const meta = toArray<Record<string, unknown>>(o?.status_meta)
        .filter(
          (m) => typeof m.name === 'string' && typeof m.terminal === 'boolean',
        )
        .map((m): StatusMeta => ({
          name: m.name as string,
          terminal: m.terminal as boolean,
          outcome:
            m.outcome === 'won' ||
            m.outcome === 'lost' ||
            m.outcome === 'withdrawn'
              ? m.outcome
              : null,
        }))
      // The first answer teaches every surface that reads a status.
      rememberStatusMeta(meta)
      const kinds = toArray<Record<string, unknown>>(o?.report_kinds).filter(
        (k): k is { kind: string; label: string } =>
          typeof k.kind === 'string' && typeof k.label === 'string',
      )
      return {
        statuses: toArray<string>(o?.statuses),
        not_applied_sentinel:
          typeof o?.not_applied_sentinel === 'string'
            ? o.not_applied_sentinel
            : 'not_applied',
        sources: toArray<string>(o?.sources),
        // By presence: the ATS filter renders only where the API counts it.
        ...(Array.isArray(o?.ats)
          ? {
              ats: atsCounts(o?.ats),
            }
          : {}),
        ...(Array.isArray(o?.status_meta) ? { status_meta: meta } : {}),
        ...(Array.isArray(o?.report_kinds) ? { report_kinds: kinds } : {}),
      }
    }),
  )
}

export interface JobsQuery {
  column_filters?: import('../column-filters').ColumnFilter[]
  /** Server-side sort; a comma-separated key list once the API echoes
   *  `sorts` (multi-column), a single key everywhere else. */
  sort?: string
  /** Matching comma-separated directions; a missing entry means desc. */
  dir?: string
  offset: number
  limit: number
  /** Ask for the filtered total (first block only; costs a count query). */
  with_total?: boolean
  /** Ask for the ATS facets under every other filter on (first block
   *  only), so the ATS select's counts agree with what choosing one
   *  shows. Absent on APIs predating it; the options' board-wide counts
   *  stand in. */
  with_facets?: boolean
  /** Status names; 'not_applied' is the sentinel for untouched rows. */
  statuses?: string[]
  search?: string
  source?: string
  /** Exact, lower-case ATS label from the options' `ats` list. */
  ats?: string
  include_hidden?: boolean
}

export interface JobsWindow {
  filter_fields?: import('../column-filters').FilterField[]
  column_filters?: import('../column-filters').ColumnFilter[]
  rows: JobRow[]
  has_more: boolean
  offset: number
  total?: number
  /** The canonical filters the server applied, echoed by presence
   *  (job-scripts #483): status names (`not_applied` for the untouched
   *  rows), source names and ATS labels. The page renders its lens and
   *  chips from these rather than from the request it sent. */
  filters?: { status?: string[]; source?: string[]; ats?: string[] }
  /** Lens counts: ATS labels counted under the page's other filters
   *  (status, source, search, hidden) but not the ATS filter itself. By
   *  presence, and only when asked with `with_facets`. */
  facets?: {
    ats: Array<{ ats: string; count: number }>
    /** Place and company picks, counted under every other condition
     *  but the field's own. By presence (job-scripts #1476). */
    place?: import('../column-filters').FacetValue[]
    company?: import('../column-filters').FacetValue[]
  }
  /** The sorts actually applied, in order. Present only on APIs that
   *  accept comma-separated multi-sort; its presence IS the capability
   *  probe, so the stacking control renders from it. */
  sorts?: Array<{ key: string; dir: 'asc' | 'desc' }>
  /** The whitelisted sort keys, echoed with `sorts`. */
  sortable?: string[]
  /** When the board membership this window reads from was computed (ISO);
   *  present once the API serves the board as a computed table. */
  board_computed_at?: string
}

/** An echoed filter is a list of strings; a scalar echo (an older API's
 *  exact-match string) reads as a one-item list, and anything else is
 *  left out. */
function echoedFilters(
  f: Record<string, unknown>,
): NonNullable<JobsWindow['filters']> {
  const list = (v: unknown): string[] | undefined =>
    Array.isArray(v)
      ? v.filter((x): x is string => typeof x === 'string')
      : typeof v === 'string' && v !== ''
        ? [v]
        : undefined
  const out: NonNullable<JobsWindow['filters']> = {}
  const status = list(f.status ?? f.statuses)
  const source = list(f.source ?? f.sources)
  const ats = list(f.ats)
  if (status) out.status = status
  if (source) out.source = source
  if (ats) out.ats = ats
  return out
}

/**
 * One offset window of the user's board, sorted and filtered server-side
 * (no client-side sorting: the grid runs the Infinite Row Model over this).
 */
export async function listJobsWindow(p: JobsQuery): Promise<JobsWindow> {
  const q = new URLSearchParams()
  if (p.sort) q.set('sort', p.sort)
  if (p.dir) q.set('dir', p.dir)
  q.set('offset', String(p.offset))
  q.set('limit', String(p.limit))
  if (p.with_total) q.set('with_total', 'true')
  if (p.with_facets) q.set('with_facets', 'true')
  if (p.statuses && p.statuses.length > 0) {
    q.set('statuses', p.statuses.join(','))
  }
  if (p.search) q.set('search', p.search)
  // Board sets travel as `statuses` and `sources` (job-scripts #483);
  // the scalar `source` stays beside it for the API before that, which
  // ignores the set param, and the newer one reads the same value twice.
  if (p.source) {
    q.set('source', p.source)
    q.set('sources', p.source)
  }
  if (p.ats) q.set('ats', p.ats)
  if (p.include_hidden) q.set('include_hidden', 'true')
  if (p.column_filters?.length)
    q.set('column_filters', JSON.stringify(p.column_filters))
  const w = await call<
    JobsWindow & { next_cursor?: unknown; offset?: unknown }
  >('GET', `/user/jobs?${q}`)
  if (w && typeof w === 'object' && !('offset' in w) && 'next_cursor' in w) {
    // The pre-windowing cursor shape is an error, not something to
    // emulate: emulating it walks the whole board (up to 200 pages of
    // 1,000 rows) into browser memory, a main-thread stall, and no
    // deployed API has answered in this shape for a long time.
    throw new TrackerApiError(
      'API_TOO_OLD',
      'the tracker API is too old to serve the board; it needs a redeploy',
      500,
    )
  }
  const raw = w as JobsWindow
  if (p.column_filters?.length && !Array.isArray(raw.filter_fields)) {
    throw new TrackerApiError(
      'API_TOO_OLD',
      'Column filters require the updated tracker API.',
      503,
    )
  }
  return {
    ...(Array.isArray(raw.filter_fields)
      ? {
          filter_fields: raw.filter_fields,
          column_filters: raw.column_filters ?? [],
        }
      : {}),
    rows: toArray<JobRow>(w?.rows).map(mapPending),
    has_more: Boolean(w?.has_more),
    offset: typeof w?.offset === 'number' ? w.offset : p.offset,
    total: typeof w?.total === 'number' ? w.total : undefined,
    // By presence: absent on APIs predating multi-sort.
    ...(Array.isArray(raw?.sorts) ? { sorts: raw.sorts } : {}),
    ...(raw?.filters && typeof raw.filters === 'object'
      ? { filters: echoedFilters(raw.filters as Record<string, unknown>) }
      : {}),
    ...(Array.isArray(raw?.facets?.ats)
      ? {
          facets: {
            ats: atsCounts(raw.facets.ats),
            ...(Array.isArray(raw.facets.place)
              ? { place: raw.facets.place }
              : {}),
            ...(Array.isArray(raw.facets.company)
              ? { company: raw.facets.company }
              : {}),
          },
        }
      : {}),
    ...(Array.isArray(raw?.sortable) ? { sortable: raw.sortable } : {}),
    ...(typeof raw?.board_computed_at === 'string'
      ? { board_computed_at: raw.board_computed_at }
      : {}),
  }
}

export interface PatchJobResult {
  ok?: boolean
  /** Fields the server filled in on its own (e.g. date_applied stamped
   * when a real status lands on an undated row). */
  autofilled?: Partial<JobRow>
}

export function patchJob(
  jobId: string,
  patch: JobPatch,
): Promise<PatchJobResult> {
  return call('PATCH', `/user/jobs/${jobId}`, patch)
}

/**
 * Drop the user's row for this job (not the shared listing). Unlike hide,
 * the job comes back on the next filter run if it still passes.
 */
export function deleteJob(jobId: string): Promise<void> {
  return call('DELETE', `/user/jobs/${jobId}`)
}

/**
 * One request for a whole selection (PATCH /user/jobs with job_ids).
 * `skipped` lists ids the caller may not touch (another user's private
 * upload, unknown id) and is an outcome, not an error. Absent on older
 * APIs: callers probe by presence (a 404/405 means fan out per row).
 */
export function bulkPatchJobs(
  jobIds: number[],
  patch: JobPatch,
): Promise<{ ok: boolean; updated: number; skipped: number[] }> {
  return call('PATCH', '/user/jobs', { job_ids: jobIds, patch })
}

/** Bulk remove of the user's own rows; same presence contract. */
export function bulkDeleteJobs(
  jobIds: number[],
): Promise<{ ok: boolean; deleted: number }> {
  return call('DELETE', '/user/jobs', { job_ids: jobIds })
}

export interface UploadResult {
  accepted: Array<{ job_id: string | number; url: string }>
  /** URLs the server refused (SSRF guard, bad scheme, ...), with why. */
  rejected: Array<{ url: string; error: string }>
}

export function uploadUrls(urls: string[]): Promise<UploadResult> {
  return call<Partial<UploadResult>>('POST', '/uploads', { urls }).then(
    (r) => ({
      accepted: toArray(r?.accepted),
      rejected: toArray(r?.rejected),
    }),
  )
}

export function reportJob(
  jobId: string,
  report: {
    kind: ReportKind
    message: string
    corrections?: Record<string, string>
  },
): Promise<{ ok: boolean }> {
  return call('POST', `/user/jobs/${jobId}/report`, report)
}

export function getJobDetail(jobId: string | number): Promise<JobDetail> {
  return call('GET', `/user/jobs/${jobId}/detail`)
}

/**
 * Re-runs one check on demand with the reason-ful schema and higher reasoning
 * effort, and returns WHY. Routine verdicts are recorded with lean schemas
 * that omit reasons to save output tokens, so for most rows this is the only
 * way to get an explanation. It costs a real AI call against the user's own
 * budget and re-fetches the live posting, so it is always user-initiated.
 */
export function explainCheck(
  jobId: string | number,
  check: string,
): Promise<ExplainResult> {
  return call('POST', `/user/jobs/${jobId}/explain`, { check })
}

export function getUserFunnel(): Promise<FunnelResponse> {
  return call<Record<string, unknown>>('GET', '/user/funnel').then((r) => {
    const entry = (e: Record<string, unknown> | undefined) => ({
      applications: typeof e?.applications === 'number' ? e.applications : 0,
      stages: toArray<FunnelResponse['overall']['stages'][number]>(e?.stages),
      below_sample_floor: Boolean(e?.below_sample_floor),
    })
    return {
      overall: entry(r?.overall as Record<string, unknown> | undefined),
      by_source: toArray<Record<string, unknown>>(r?.by_source).map((b) => ({
        source: String(b.source ?? ''),
        ...entry(b),
      })),
      excluded_stages: toArray<FunnelResponse['excluded_stages'][number]>(
        r?.excluded_stages,
      ),
      min_sample: typeof r?.min_sample === 'number' ? r.min_sample : 0,
    }
  })
}

export function getStats(): Promise<StatsResponse> {
  return call<StatsResponse>('GET', '/user/stats').then((s) => ({
    totals: {
      visible: s?.totals?.visible ?? 0,
      acted_on: s?.totals?.acted_on ?? 0,
      applied: s?.totals?.applied ?? 0,
      hidden: s?.totals?.hidden ?? 0,
    },
    by_status: toArray<StatsResponse['by_status'][number]>(s?.by_status),
    by_source: toArray<StatsResponse['by_source'][number]>(s?.by_source),
    // The API names the weekly count `applied`; older shapes said `count`.
    // Normalise here so the UI never renders "undefined".
    applied_by_week: toArray<{
      week: string
      applied?: number
      count?: number
    }>(s?.applied_by_week).map((w) => ({
      week: w.week,
      count: w.count ?? w.applied ?? 0,
    })),
    by_source_status: toArray<
      NonNullable<StatsResponse['by_source_status']>[number]
    >(s?.by_source_status),
  }))
}
