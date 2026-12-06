/**
 * The managed job boards' PUBLIC contract, transcribed from
 * `job-scripts/openapi.json` at the commit that merged it (#598). These
 * describe what the API actually sends; nothing here is aspirational, and
 * a field absent from the spec is absent from these types, so a surface
 * cannot render something the server never promised.
 *
 * The public projection is deliberately narrow. A public job card carries
 * six fields and no more: no sponsor, no prompt, no model, no task id, no
 * cost, no notes, no application state. Widening this type is how that
 * boundary would quietly stop holding, so widen it only alongside the
 * response it mirrors.
 */

export interface PublicCompensation {
  minimum: number | null
  maximum: number | null
  currency: string | null
  period: string | null
  basis: string | null
  text: string | null
}

export interface PublicJobCard {
  /**
   * EVERY FIELD BELOW MARKED OPTIONAL IS OPTIONAL BECAUSE THE DEPLOYMENT
   * MAY NOT HAVE IT YET, not because the contract is unsure.
   *
   * The expanded contract is merged in the API repo and adds `job_id`,
   * `terms`, `ats`, `added_at`, `active` and `closed_verdict`.
   * The API serving production was still sending the original six when
   * this was written, and a page that assumes a field it has not seen
   * crashes on the row that lacks it (this one did, on `terms.length`).
   *
   * So the surfaces read by PRESENCE: a column, a filter, a sort and the
   * per-posting drawer all appear when the data proving them appears, and
   * the page is correct on both deployments with no flag to flip.
   */
  job_id?: number
  company: string | null
  title: string | null
  locations: string[]
  /** Employment terms (internship, full time). */
  terms?: string[]
  ats?: string
  date_posted: string | null
  /** When the posting entered this list, which is what the list is
   *  ordered by. Distinct from `date_posted`. */
  added_at?: string
  active?: boolean
  /**
   * Three-valued and it must stay that way: 'open', 'closed', or null for
   * never checked. Null is NOT open, and rendering it as open would be a
   * claim nobody made. The glossary: closed means a check observed the
   * posting gone.
   */
  closed_verdict?: string | null
  compensation: PublicCompensation
  url: string
}

/** One posting with its cached text, from the per-job endpoint. */
export interface PublicJobDetail {
  job: PublicJobCard
  content: string | null
  content_fetched_at: string | null
  /** What the posting's report form offers, served by the API so the page
   *  keeps no copy. Absent on an API without anonymous reports, and then
   *  the drawer offers none. */
  report_kinds?: PublicReportKind[]
}

export interface PublicReportKind {
  kind: string
  label: string
  /** Whether the API refuses this kind without a message. */
  message_required: boolean
}

/** What the API answers when it stored a note or a report. No id: report
 *  ids are shared with signed-in people's reports. */
export interface FeedbackReceived {
  created_at: string
}

/** The orders the API can actually apply. Client-side sorting of a paged
 *  list would only cover the loaded slice, so every one of these drives
 *  the endpoint's own `sort=`/`dir=`. */
export const JOB_LIST_SORTS = [
  'posted',
  'added',
  'company',
  'title',
  'comp',
] as const
export type JobListSort = (typeof JOB_LIST_SORTS)[number]
export type JobListDir = 'asc' | 'desc'

/** A row of the discovery index. Metadata only, no jobs. */
export interface PublicJobListLink {
  slug: string
  name: string
  description: string
  job_count: number
  updated_at: string | null
}

/** The instance's footer credit; null when it has none. */
export interface PublicListsCredit {
  text: string
  url: string
}

export interface PublicJobListIndex {
  job_lists: PublicJobListLink[]
  /** Absent on an API that predates the setting. */
  credit?: PublicListsCredit | null
}

export interface PublicJobList {
  slug: string
  name: string
  description: string
  job_count: number
  matched_count?: number
  updated_at: string | null
  jobs: PublicJobCard[]
  /** Opaque. Base64 of the server's own keyset; never parsed here. */
  next_cursor: string | null
  has_more: boolean
  /** Counts under every other filter, for the pick menus. Present only
   *  when asked with `with_facets` (job-scripts public list facets). */
  facets?: PublicFacets | null
  /** Whether the list's feedback and report forms are open now. Absent on
   *  an API without them, and then the page offers neither. */
  accepts_feedback?: boolean
  /** The instance's footer credit. Absent on an API that predates it. */
  credit?: PublicListsCredit | null
}

export type FacetValue = { value: string; count: number }

export interface PublicFacets {
  place: FacetValue[]
  company: FacetValue[]
  terms: FacetValue[]
  /** Every value of each, at 0 when none match. Absent on an API without
   *  these filters, and then the page offers neither. */
  sponsorship?: FacetValue[]
  clearance?: FacetValue[]
}

/** What a posting says about sponsorship and clearance, in the API's
 *  values and the menu's order. "Doesn't say" is its own value: a posting
 *  that is silent has not said no. */
export const REQUIREMENT_VALUES = {
  sponsorship: [
    { value: 'offered', label: 'Offers sponsorship' },
    { value: 'unstated', label: "Doesn't say" },
    { value: 'not_offered', label: 'No sponsorship' },
  ],
  clearance: [
    { value: 'none', label: 'No clearance needed' },
    { value: 'unstated', label: "Doesn't say" },
    { value: 'citizenship', label: 'Requires citizenship' },
    { value: 'required', label: 'Requires a clearance' },
  ],
} as const
export type RequirementField = keyof typeof REQUIREMENT_VALUES

/** The repeatable pick parameters, which a URL carries once per value. */
export const PICK_PARAMS = [
  'place',
  'not_place',
  'company',
  'not_company',
  'sponsorship',
  'clearance',
] as const

/** The API's structured refusal: `{ detail: { code, message } }`. */
export interface JobListProblem {
  code: string
  message: string
}

export class JobListApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
  ) {
    super(message)
    this.name = 'JobListApiError'
  }
}

/** The server caps `limit` at 100 and defaults to 50. */
export const JOB_LIST_PAGE_SIZE = 50
export const JOB_LIST_MAX_LIMIT = 100
