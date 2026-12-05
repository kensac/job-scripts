import { adminFetch, filterableEcho, pageInfo, toArray } from './client'
import type { Connection } from '../connection'

/**
 * Notes visitors leave about a public list as a whole
 * (`/v1/admin/job-list-feedback`). A visitor's report about one posting is
 * not here: it is a posting report and reads on the reports page.
 */
export interface JobListFeedbackNote {
  id: number
  job_list_slug: string
  job_list_name: string
  message: string
  /** The address the visitor typed, null when they left none. The only
   *  thing that identifies them. */
  contact: string | null
  status: 'open' | 'resolved' | 'dismissed'
  resolution_note: string | null
  created_at: string
  resolved_at: string | null
}

/** A connection over the notes, newest first. */
export interface JobListFeedbackInbox {
  nodes: JobListFeedbackNote[]
  page_info: Connection<never>['page_info']
  total_count: number
  filterable?: string[]
}

export async function listJobListFeedback(p: {
  status: 'open' | 'resolved' | 'dismissed' | 'all'
  /** Board slugs; empty reads every list. */
  lists: string[]
  first: number
  after: string | null
}): Promise<JobListFeedbackInbox> {
  const q = new URLSearchParams({ first: String(p.first) })
  if (p.after) q.set('after', p.after)
  q.set('status', p.status)
  if (p.lists.length > 0) q.set('list', p.lists.join(','))
  const r = await adminFetch<{
    nodes?: unknown
    page_info?: unknown
    total_count?: unknown
    filterable?: unknown
  }>('GET', `/admin/job-list-feedback?${q}`)
  return {
    nodes: toArray<JobListFeedbackNote>(r?.nodes),
    page_info: pageInfo(r?.page_info),
    total_count: typeof r?.total_count === 'number' ? r.total_count : 0,
    ...filterableEcho(r?.filterable),
  }
}

export function resolveJobListFeedback(
  id: number,
  action: 'resolved' | 'dismissed',
  note: string,
): Promise<void> {
  return adminFetch('POST', `/admin/job-list-feedback/${id}/resolve`, {
    action,
    note,
  })
}
