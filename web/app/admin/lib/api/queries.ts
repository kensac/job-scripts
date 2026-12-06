import type { FilterOptions, ListParams, ListResult, QueryRow } from '../types'
import type { Schema } from '@jobtracker/api-client'
import {
  AdminApiError,
  adminApi,
  adminFetch,
  data,
  filterableEcho,
  toArray,
} from './client'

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

export type QueryOptions = Schema<'QueryFilterOptions'>

export function getQueryOptions(): Promise<QueryOptions> {
  return data(adminApi().GET('/v1/admin/queries/options'))
}

/**
 * Re-run one check on one posting, with its reason. The answer is the
 * verdict, or, when the re-fetch found the posting gone, what said so.
 */
export function runCheck(
  jobId: number,
  check: string,
  model?: string,
): Promise<Schema<'CheckRerun'> | Schema<'PostingGone'>> {
  return data(
    adminApi().POST('/v1/admin/checks/run', {
      body: { job_id: jobId, check, with_reason: true, model },
    }),
  )
}

export function getCheckOptions(): Promise<Schema<'RecheckOptions'>> {
  return data(adminApi().GET('/v1/admin/checks/options'))
}
