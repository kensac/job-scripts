'use client'

import type { Schema } from '@jobtracker/api-client'
import { rememberStatusMeta } from '../status-meta'
import {
  type ExplainResult,
  type FunnelResponse,
  type JobDetail,
  type JobPatch,
  type JobRow,
  type ReportKind,
  type StatsResponse,
} from '../types'
import { api, call, coalesce, data, toArray } from './request'

/**
 * Row normalisation: the API serialises job_id as a number, but AG Grid's
 * row map keys are strings (getRowId output) - a numeric id makes every
 * later getRowNode(jobId) lookup miss silently, so edits persist without
 * the grid reacting. Coerce once at the edge. Also maps scraper state to
 * the pending flag the grid renders as a muted row.
 */
function toJobRow(r: Schema<'BoardRow'>): JobRow {
  return {
    ...r,
    job_id: String(r.job_id),
    pending:
      r.extraction_status != null &&
      r.extraction_status !== 'done' &&
      r.extraction_status !== 'failed',
  }
}

/** Board control options: the status canon plus anything already in use
 *  on this user's rows, their subscribed sources, the ATS labels counted
 *  over the visible board, each status's meaning (see status-meta), and
 *  the report-kind vocabulary. */
export type JobOptions = Schema<'BoardOptions'>

const inflightOptions = { p: null as Promise<JobOptions> | null }

/**
 * Board control options, generated from data server-side. One source of
 * truth for the pill menu, the status filter, and bulk set-status.
 */
export function getJobOptions(): Promise<JobOptions> {
  return coalesce(inflightOptions, () =>
    data(api.GET('/v1/user/jobs/options')).then((o) => {
      // The first answer teaches every surface that reads a status.
      rememberStatusMeta(o.status_meta)
      return o
    }),
  )
}

export interface JobsQuery {
  column_filters?: import('../column-filters').ColumnFilter[]
  /** Server-side sort: a comma-separated key list (multi-column). */
  sort?: string
  /** Matching comma-separated directions; a missing entry means desc. */
  dir?: string
  offset: number
  limit: number
  /** Ask for the filtered total (first block only; costs a count query). */
  with_total?: boolean
  /** Ask for the ATS, place and company facets under every other filter
   *  on (first block only), so a select's counts agree with what choosing
   *  one shows. */
  with_facets?: boolean
  /** Status names; 'not_applied' is the sentinel for untouched rows. */
  statuses?: string[]
  search?: string
  source?: string
  /** Exact, lower-case ATS label from the options' `ats` list. */
  ats?: string
  include_hidden?: boolean
}

/**
 * One window of the board. `filters` echoes the canonical filters the
 * server applied (status names, `not_applied` for untouched rows, source
 * names, ATS labels): the page renders its lens and chips from these
 * rather than from the request it sent. `facets` is present only when
 * asked with `with_facets`; `total` only with `with_total`.
 */
export type JobsWindow = Omit<Schema<'Board'>, 'rows'> & { rows: JobRow[] }

/**
 * One offset window of the user's board, sorted and filtered server-side
 * (no client-side sorting: the grid runs the Infinite Row Model over this).
 */
export async function listJobsWindow(p: JobsQuery): Promise<JobsWindow> {
  const w = await data(
    api.GET('/v1/user/jobs', {
      params: {
        query: {
          sort: p.sort || undefined,
          dir: p.dir || undefined,
          offset: p.offset,
          limit: p.limit,
          with_total: p.with_total || undefined,
          with_facets: p.with_facets || undefined,
          statuses: p.statuses?.length ? p.statuses.join(',') : undefined,
          search: p.search || undefined,
          sources: p.source || undefined,
          ats: p.ats || undefined,
          include_hidden: p.include_hidden || undefined,
          column_filters: p.column_filters?.length
            ? JSON.stringify(p.column_filters)
            : undefined,
        },
      },
    }),
  )
  return { ...w, rows: w.rows.map(toJobRow) }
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
  return data(
    api.GET('/v1/user/jobs/{job_id}/detail', {
      params: { path: { job_id: Number(jobId) } },
    }),
  )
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
  return data(api.GET('/v1/user/funnel'))
}

export function getStats(): Promise<StatsResponse> {
  return data(api.GET('/v1/user/stats'))
}
