import type { FilterOptions, ListParams, ListResult, QueryRow } from '../types'
import { AdminApiError, adminFetch, filterableEcho, toArray } from './client'

export async function listQueries(p: ListParams): Promise<ListResult> {
  const q = new URLSearchParams()
  if (p.check_type) q.set('check_type', p.check_type)
  if (p.status) q.set('status', p.status)
  if (p.config) q.set('config', p.config)
  if (p.url) q.set('url', p.url)
  if (p.q) q.set('q', p.q)
  if (p.deep && p.q) q.set('deep', 'true')
  if (p.prompt_hash) q.set('prompt_hash', p.prompt_hash)
  if (p.reason_group) q.set('reason_group', p.reason_group)
  if (p.evidence_missing) q.set('evidence_missing', 'true')
  if (p.sources && p.sources.length > 0) q.set('sources', p.sources.join(','))
  if (p.user) q.set('user', p.user)
  if (p.sort) q.set('sort', p.sort)
  if (p.dir) q.set('dir', p.dir)
  q.set('page', String(p.page))
  q.set('page_size', String(p.pageSize))
  const r = await adminFetch<{
    rows: QueryRow[]
    total: number
    page: number
    page_size: number
    has_more?: boolean
    sorts?: ListResult['sorts']
    sortable?: string[]
    filterable?: unknown
  }>('GET', `/admin/queries?${q}`)
  return {
    rows: toArray(r?.rows),
    total: r?.total ?? 0,
    page: r?.page ?? p.page,
    pageSize: r?.page_size ?? p.pageSize,
    hasMore: Boolean(r?.has_more),
    ...(Array.isArray(r?.sorts) ? { sorts: r.sorts } : {}),
    ...(Array.isArray(r?.sortable) ? { sortable: r.sortable } : {}),
    ...filterableEcho(r?.filterable),
  }
}

export async function getQuery(id: number): Promise<QueryRow | null> {
  try {
    return await adminFetch<QueryRow>('GET', `/admin/queries/${id}`)
  } catch (e) {
    if (e instanceof AdminApiError && e.status === 404) return null
    throw e
  }
}

export async function getFilterOptions(): Promise<FilterOptions> {
  const r = await adminFetch<FilterOptions>('GET', '/admin/options')
  return {
    check_types: toArray(r?.check_types),
    statuses: toArray(r?.statuses),
    configs: toArray(r?.configs),
  }
}

export interface QueryOptions {
  sources: string[]
  check_types: string[]
  statuses: string[]
  /** Pipeline contexts seen in the last 30 days (dead legacy names drop out). */
  contexts: string[]
  workers: string[]
}

/** Filter vocabularies generated from live data; nothing hardcoded. */
export async function getQueryOptions(): Promise<QueryOptions> {
  const r = await adminFetch<Partial<QueryOptions>>(
    'GET',
    '/admin/queries/options',
  )
  return {
    sources: toArray(r?.sources),
    check_types: toArray(r?.check_types),
    statuses: toArray(r?.statuses),
    contexts: toArray(r?.contexts),
    workers: toArray(r?.workers),
  }
}

/**
 * Manually re-run one check on one job. Writes a REAL verdict (context
 * 'manual') that becomes the latest for that check, so board visibility
 * re-derives from it immediately.
 *
 * Since API 775c993 this re-fetches the live posting
 * (ATS resolve + scrape, 10-20s typical) before judging; a posting that
 * turns out to be gone comes back rejected with a closure_signal and no
 * model call: currently 'ats_gone' (the ATS reports it deleted); unknown
 * values render as a generic closure.
 */
export async function runCheck(
  jobId: number,
  check: string,
  model?: string,
): Promise<{
  check: string
  status: string
  reason: string
  tokens: number
  refetched?: boolean
  closure_signal?: string
  /** The model that actually ran; absent on API deployments predating
   *  the picker. */
  model?: string
}> {
  return adminFetch('POST', '/admin/checks/run', {
    job_id: jobId,
    check,
    with_reason: true,
    // Omitted = the stored default for this check option; the API also
    // stores a given model as the option's next default on success.
    ...(model !== undefined ? { model } : {}),
  })
}

/**
 * GET /admin/checks/options: which models this caller may run manual
 * checks on, and the remembered default per check option (the option key
 * is exactly the check string the drawer sends: "closed", "clearance",
 * "filter:<id>", "hash:<prompt_hash>").
 */
export async function getCheckOptions(): Promise<{
  models: string[]
  defaults: Record<string, string>
}> {
  const r = await adminFetch<{
    models?: string[]
    defaults?: Record<string, string>
  }>('GET', '/admin/checks/options')
  return {
    models: toArray<string>(r?.models),
    defaults: r?.defaults && typeof r.defaults === 'object' ? r.defaults : {},
  }
}
