'use client'

import type {
  Recommendation,
  RecommendationsPage,
  SimilarPostingsPage,
} from '../types'
import { call, toArray } from './request'

/**
 * A connection page request: the cursor to read after, null for the first
 * page, and how many nodes to ask for (the server's size when omitted).
 */
export interface PageRequest {
  after: string | null
  first?: number
}

function query({ after }: PageRequest): string {
  return after ? `?${new URLSearchParams({ after })}` : ''
}

/**
 * The person's recent postings they have not touched, best match first
 * (admin-only). A 400 INVALID_CURSOR means the ranking was recomputed since
 * the cursor was minted, or it was read under the other `keptOnly`: the
 * caller restarts from the first page.
 */
export async function listRecommendations(
  page: PageRequest,
  /** Only postings every enabled filter kept. A cursor belongs to the
   *  setting it was read under; the other setting refuses it. */
  keptOnly: boolean,
): Promise<RecommendationsPage> {
  const q = new URLSearchParams()
  if (page.after) q.set('after', page.after)
  if (page.first) q.set('first', String(page.first))
  if (keptOnly) q.set('kept_only', 'true')
  const qs = q.toString()
  const r = await call<RecommendationsPage>(
    'GET',
    `/user/recommendations${qs ? `?${qs}` : ''}`,
  )
  // copies is never missing on a row: an API from before it was folded
  // server-side sends none, and the row then lists no copies.
  return {
    ...r,
    nodes: toArray<Recommendation>(r.nodes).map((n) => ({
      ...n,
      copies: toArray(n.copies),
    })),
  }
}

/** The person's recent postings nearest to one posting (admin-only). */
export async function listSimilarPostings(
  jobId: number,
  page: PageRequest,
): Promise<SimilarPostingsPage> {
  const r = await call<SimilarPostingsPage>(
    'GET',
    `/user/jobs/${jobId}/similar${query(page)}`,
  )
  return { ...r, nodes: toArray(r.nodes) }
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
  return call('POST', '/user/recommendations/rebuild')
}
