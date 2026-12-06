/**
 * The For you page's two reads, transcribed from the API's
 * `src/api/routers/recommendations.py` (job-scripts). Both are admin-only:
 * they read the catalog past the person's board.
 */

/** Yearly-normalised pay, as the board's comp columns carry it. */
export interface RecommendationPay {
  min: number | null
  max: number | null
  period: string | null
  currency: string | null
}

/** The application a posting is nearest to, and how near (cosine). */
export interface LikeApplication {
  job_id: number
  title: string
  company: string
  similarity: number
}

/** Another listing of the same job as a recommendation. */
export interface RecommendationCopy {
  job_id: number
  url: string
  company: string
  title: string
  locations: string[]
}

export interface Recommendation {
  job_id: number
  url: string
  company: string
  title: string
  locations: string[]
  posted: string | null
  pay: RecommendationPay | null
  /** The share of the person's pool this posting ranks above, 0..1. */
  match: number
  like: LikeApplication | null
  /** A near copy of something the person applied to. */
  applied_copy: boolean
  /**
   * What the person's enabled filters said: every one kept it, or not all
   * have judged it yet (rejected postings never reach this list); null when
   * no filter is switched on. Absent on an API older than job-scripts #1565.
   */
  filter?: 'kept' | 'unchecked' | null
  /**
   * The other listings of the same job (reposted, another city, another
   * board) ranked below it, folded into this row by the server: a posting
   * with a copy ranked above it is never a row of its own.
   */
  copies: RecommendationCopy[]
}

export interface TasteModel {
  id: number
  trained_at: string
  /** How many applications the model learned from. */
  applied: number
  held_out_roc_auc: number
  /** Share of held-out applications that rank inside `top_share`. */
  held_out_in_top_share: number
  top_share: number
}

export interface ConnectionPageInfo {
  end_cursor: string | null
  has_next_page: boolean
}

export interface RecommendationsPage {
  nodes: Recommendation[]
  page_info: ConnectionPageInfo
  total_count: number
  model: TasteModel | null
  /**
   * Work is under way: a model is being fitted (there is none, or the one
   * shown is a day old), or the person's ranking is being computed after
   * a fit. With a model and no nodes, the ranking is not ready yet.
   */
  training: boolean
  /**
   * Why today's fit failed (e.g. too few applications), when it did; null
   * otherwise. `training` is false then: the next try is tomorrow. Absent
   * on an API older than job-scripts #1560, read as null.
   */
  fit_failed?: string | null
  /**
   * Why nothing is ranked at all: the instance cannot embed postings (no
   * embedding model, or none a worker can run). The list is empty and
   * `model` null then; null when ranking is possible.
   */
  unavailable?: string | null
}

export interface SimilarPosting {
  job_id: number
  url: string
  company: string
  title: string
  locations: string[]
  posted: string | null
  pay: RecommendationPay | null
  similarity: number
}

export interface SimilarPostingsPage {
  nodes: SimilarPosting[]
  page_info: ConnectionPageInfo
  total_count: number
}
