import type { Schema } from '@jobtracker/api-client'

/**
 * The For you page's two reads. Both are admin-only: they read the
 * catalog past the person's board.
 */

/** Yearly-normalised pay, as the board's comp columns carry it. */
export type RecommendationPay = Schema<'Pay'>
export type LikeApplication = Schema<'LikeApplication'>
export type RecommendationCopy = Schema<'Copy'>
export type Recommendation = Schema<'Recommendation'>
export type TasteModel = Schema<'TasteModel'>
export type ConnectionPageInfo = Schema<'PageInfo'>

/**
 * `training`: work is under way, a model is being fitted or the person's
 * ranking is being computed after a fit; with a model and no nodes, the
 * ranking is not ready yet. `fit_failed`: why today's fit failed (e.g. too
 * few applications), when it did; `training` is false then and the next
 * try is tomorrow. `unavailable`: why nothing is ranked at all (the
 * instance cannot embed postings); the list is empty and `model` null.
 */
export type RecommendationsPage = Schema<'Recommendations'>

export type SimilarPosting = Schema<'SimilarPosting'>
export type SimilarPostingsPage = Schema<'SimilarPostings'>
