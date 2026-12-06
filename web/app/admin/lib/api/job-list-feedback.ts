import type { Schema } from '@jobtracker/api-client'
import { adminApi, data } from './client'

export type JobListFeedbackNote = Schema<'ListFeedbackNote'>
export type JobListFeedbackInbox = Schema<'ListFeedbackInbox'>

export function listJobListFeedback(p: {
  status: 'open' | 'resolved' | 'dismissed' | 'all'
  lists: string[]
  first: number
  after: string | null
}): Promise<JobListFeedbackInbox> {
  return data(
    adminApi().GET('/v1/admin/job-list-feedback', {
      params: {
        query: {
          first: p.first,
          after: p.after || undefined,
          status: p.status,
          list: p.lists.length > 0 ? p.lists.join(',') : undefined,
        },
      },
    }),
  )
}

export async function resolveJobListFeedback(
  id: number,
  action: 'resolved' | 'dismissed',
  note: string,
): Promise<void> {
  await data(
    adminApi().POST('/v1/admin/job-list-feedback/{feedback_id}/resolve', {
      params: { path: { feedback_id: id } },
      body: { action, note },
    }),
  )
}
