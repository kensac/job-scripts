import { adminFetch, filterableEcho, pageInfo, toArray } from './client'
import type { Connection } from '../connection'
import type { Rate } from './sources'

/**
 * The company view over the posting catalog, agreed field by field with the
 * backend session that owns /v1/admin.
 *
 * IDENTITY CAVEAT, and it colours every number below. There is no company
 * table, id, or slug: `company` is free text extracted per posting, and
 * `company_key` is `lower(btrim(company))` and nothing more. So "Stripe" and
 * "Stripe, Inc." are two rows here, roles are undercounted, and application
 * history is fragmented across spellings. Everything on this endpoint is
 * therefore keyed on a NAME, not on a resolved company, and a distinct
 * company count is an UPPER BOUND on the number of real companies. Resolving
 * that is an entity-resolution project, not a field, so the UI says "this
 * name" rather than implying a resolution we have not done.
 *
 * OPTIONAL MEANS BELOW ITS SAMPLE FLOOR, and that is the whole contract: the
 * server is the single authority on what is well powered, and omits anything
 * that is not. The client renders what arrives and nothing it does not.
 * Never substitute a dash, a zero, or an "unknown" for a missing key, since
 * all three read as measurements. Expect absence to be the common case:
 * `open` is omitted for roughly 92% of names, and `applications` for very
 * nearly all of them (one user, ~1.7k board rows, 95% from one import).
 *
 * There is deliberately NO closure or time-to-close field. Only 162 names
 * have any observed closure at all and 4 reach n>=10, so a per-company
 * median would be noise with a decimal point. An earlier attempt measured
 * feed staleness rather than posting lifespan and read as a clean 5-day
 * figure, which is exactly the failure this shape exists to prevent.
 */
export interface AdminCompany {
  /** As extracted, for display. Never treat as a resolved entity. */
  company_name: string
  /** casefold+trim of the same string; a join key, not an identity. */
  company_key: string
  /** Postings we have seen under this NAME. */
  total_postings_seen: number
  /**
   * Derived from the `closed` check (an AI verdict against the posting URL,
   * which observes the posting itself and runs uniformly across boards), NOT
   * from the feed's `active` flag, which only reports whether a board still
   * lists something and is never cleared. Omitted below n_checked >= 5.
   */
  open?: {
    n_open: number
    n_checked: number
    last_checked_at: string | null
  }
  /**
   * A fact about OUR extraction, not about the employer's disclosure: the
   * pipeline cannot separate "the posting stated no pay" from "the posting
   * stated pay and we missed it". Word it as what we found, never as what
   * they publish. Amounts are annualised, matching comp_min/comp_max.
   */
  comp: {
    n_extracted: number
    n_total: number
    /**
     * `currency` is null for the great majority of rows: only 452 of 11,442
     * extracted amounts carry one. That null is its OWN bucket and is never
     * folded into USD, because an amount whose currency was never captured
     * is not a dollar figure, so it must not be rendered with a $ on it.
     */
    by_currency: Array<{
      currency: string | null
      n: number
      min: number | null
      max: number | null
    }>
  }
  /**
   * Sums to total_postings_seen. NOT from `jobs.extraction_status`, which
   * only holds 'done' or NULL, has no failure value, and tracks upload field
   * extraction rather than pay. These are derived from whether an amount
   * actually landed. `ran_found_nothing` is the closest this schema gets to
   * "the posting stated no pay" and is STILL not separable from "the posting
   * stated pay and we failed to read it", which is why every rendering of
   * these is worded as a fact about our extraction.
   */
  extraction: {
    found_pay: number
    ran_found_nothing: number
    not_attempted: number
  }
  /** The administrator's own application history under this name. Usually absent. */
  applications?: {
    n: number
    last_applied_at: string | null
    statuses: Record<string, number>
    /**
     * Absent when there is nothing to say. `replied` and `reached_outcome`
     * are Rates and their `value` is null for nearly every company, which is
     * the honest answer rather than missing data: of 1,283 companies with an
     * application, 449 have two and TWO have thirty. A company with three
     * applications and one reply does not have a 33% response rate, it has
     * one reply, so the counts are what get rendered.
     */
    responses?: {
      replied: Rate
      reached_outcome: Rate
      /**
       * TRACKER-DATED APPLICATIONS ONLY, which is not a precision caveat:
       * for all 1,783 mail-derived applications `applied_at` IS the first
       * matched message's timestamp, so a duration measured from it is zero
       * whenever a rejection arrives with nothing before it. Those are
       * excluded rather than averaged in, so `n` is usually far below
       * applications.n and must reach the reader with the figure. Median and
       * p90 rather than a mean because the tail is long: over the tracker
       * applications with a clean duration the mean is 30.5 days and the
       * median 7.9, so the mean describes the tail, not the wait.
       */
      days_to_first_outcome: {
        n: number
        median: number | null
        p90: number | null
        below_floor: boolean
        basis: string
      }
    }
  }
  /**
   * One title repeated under several URLs on a SINGLE source at ONE
   * location, separated by more than 14 days. Location is part of the key
   * because without it a chain listing one role across its estate read as
   * a single enormous repost (Sainsbury's "Trading Assistant" came out at
   * 1,056 urls across 120 locations before the fix, and 90 after). Cross-source syndication (15% of multi-URL pairs, our
   * ingest seeing one posting twice) and same-day multi-URL groups (38% of
   * within-source groups, cause unknown: the one-listing-per-location
   * hypothesis was tested and failed) are both excluded server-side rather
   * than hedged about here. Still a casefold text match on company+title.
   */
  repost?: {
    title: string
    url_count: number
    first_posted_at: string
    last_posted_at: string
    span_days: number
  }
}

/** One name as the list ranks it; `GET /admin/company` reads it in full. */
export interface ListedCompany {
  company_key: string
  company_name: string
  total_postings_seen: number
  /** Postings where our extractor found a pay range. */
  comp_extracted_n: number
  /** The calling admin's applications under the name; 0 when none. */
  applications: number
}

/** One name in full, with the classification backlog its replies depend on. */
export interface AdminCompanyDetail {
  company: AdminCompany
  coverage: { messages_awaiting_classification: number; min_sample: number }
}

export function getAdminCompany(key: string): Promise<AdminCompanyDetail> {
  return adminFetch<AdminCompanyDetail>(
    'GET',
    `/admin/company?${new URLSearchParams({ key })}`,
  )
}

/** A connection (job-scripts api.connections) over the company names. */
export interface AdminCompanies {
  nodes: ListedCompany[]
  page_info: Connection<never>['page_info']
  /** Distinct company NAMES matching the query, an upper bound on companies. */
  total_count: number
  /** Server-authored qualifications to show verbatim; may be empty. */
  caveats: string[]
  /** The params this endpoint accepts as filters (job-scripts #363); a
   *  lens renders only when its name is here. */
  filterable?: string[]
  /**
   * Silence is only evidence once the mailbox is read. A company showing no
   * replies may simply not have been classified yet, so the backlog travels
   * with the numbers that depend on it.
   */
  coverage?: {
    messages_awaiting_classification: number
    min_sample: number
  }
}

export interface CompanyListParams {
  applied?: boolean
  has_comp?: boolean
  repost?: boolean
  q?: string
  sort?: string
  dir?: 'asc' | 'desc'
  first: number
  after: string | null
}

export async function listAdminCompanies(
  params: CompanyListParams,
): Promise<AdminCompanies> {
  const qs = new URLSearchParams({ first: String(params.first) })
  if (params.after) qs.set('after', params.after)
  if (params.q) qs.set('q', params.q)
  if (params.sort) qs.set('sort', params.sort)
  if (params.dir) qs.set('dir', params.dir)
  // The three cuts (job-scripts #363): names with an application by the
  // calling admin, names with a pay range read, names that re-list.
  if (params.applied) qs.set('applied', 'true')
  if (params.has_comp) qs.set('has_comp', 'true')
  if (params.repost) qs.set('repost', 'true')
  const r = await adminFetch<AdminCompanies & { filterable?: unknown }>(
    'GET',
    `/admin/companies?${qs.toString()}`,
  )
  return {
    nodes: toArray<ListedCompany>(r?.nodes),
    page_info: pageInfo(r?.page_info),
    total_count: r?.total_count ?? 0,
    caveats: toArray<string>(r?.caveats),
    coverage: r?.coverage,
    ...filterableEcho(r?.filterable),
  }
}
