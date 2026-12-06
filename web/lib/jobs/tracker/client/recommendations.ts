'use client'

import type { RecommendationsPage, SimilarPostingsPage } from '../types'
import { api, data } from './request'

/**
 * A connection page request: the cursor to read after, null for the first
 * page, and how many nodes to ask for (the server's size when omitted).
 */
export interface PageRequest {
  after: string | null
  first?: number
}

/**
 * The person's recent postings they have not touched, best match first
 * (admin-only). A 400 INVALID_CURSOR means the ranking was recomputed since
 * the cursor was minted, or it was read under the other `keptOnly`: the
 * caller restarts from the first page.
 */
export function listRecommendations(
  page: PageRequest,
  keptOnly: boolean,
): Promise<RecommendationsPage> {
  return data(
    api.GET('/v1/user/recommendations', {
      params: {
        query: {
          after: page.after ?? undefined,
          first: page.first || undefined,
          kept_only: keptOnly || undefined,
        },
      },
    }),
  )
}

/** The person's recent postings nearest to one posting (admin-only). */
export function listSimilarPostings(
  jobId: number,
  page: PageRequest,
): Promise<SimilarPostingsPage> {
  return data(
    api.GET('/v1/user/jobs/{job_id}/similar', {
      params: {
        path: { job_id: jobId },
        query: { after: page.after ?? undefined },
      },
    }),
  )
}

/**
 * Fit the person's taste model again now (admin-only). Local to the
 * worker, so it costs nothing; one at a time, so a second ask while one
 * is queued or running is a 409 FIT_RUNNING. GET /user/recommendations
 * reports `training` until the fit and the ranking after it land.
 */
export function rebuildRecommendations(): Promise<{
  task_id: number
  training: boolean
}> {
  return data(api.POST('/v1/user/recommendations/rebuild'))
}
