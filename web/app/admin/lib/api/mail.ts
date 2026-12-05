import { adminFetch, filterableEcho, num, toArray } from './client'

/**
 * Confirm and reject rates for one matcher tier.
 *
 * The GROUPING is the point: "is the matcher right" is unanswerable, while
 * "is `ats_company` at medium confidence right" decides whether that tier
 * should keep attaching mail unattended.
 *
 * `confirm_rate` is ABSENT for a tier nobody has reviewed, never zero, and
 * `note` carries the server's own words for that case. Rendering the
 * absence as 0% would say the tier is always wrong, which is the opposite
 * of what "nobody has checked" means - and today every tier is in exactly
 * that state, so it is the first thing anyone sees.
 */
export interface ReviewRate {
  method: string
  confidence?: string
  attached: number
  reviewed: number
  confirmed: number
  rejected: number
  confirm_rate?: number
  note?: string
}

export interface ReviewRates {
  by_method: ReviewRate[]
  /** Attachments no person has ever looked at. */
  never_reviewed: number
  reviewed: number
}

export async function getResolveRates(userId?: number): Promise<ReviewRates> {
  const q = userId === undefined ? '' : `?user_id=${userId}`
  const r = await adminFetch<ReviewRates>('GET', `/admin/resolve/rates${q}`)
  return {
    ...r,
    by_method: toArray(r?.by_method),
    never_reviewed:
      typeof r?.never_reviewed === 'number' ? r.never_reviewed : 0,
    reviewed: typeof r?.reviewed === 'number' ? r.reviewed : 0,
  }
}

/* ------------------------------------------------------------ mail debug */

/**
 * The mail pipeline's audit surface: what arrived, how the model classified
 * it, and which application it was matched to.
 *
 * Two things about the shape drive the UI. The detail returns FULL history
 * for both events and matches, oldest first, because both logs are
 * append-only: a classification corrected on a later pass and a match that
 * changed once a posting reached the board are the interesting cases, and
 * they are invisible in a current-verdict view. And a manual override
 * APPENDS a match rather than editing one, so the matcher's own attempt
 * survives underneath it. A systematically wrong tier stays visible instead
 * of being corrected away a row at a time.
 */
export interface MailRow {
  id: number
  provider_message_id: string | null
  source: string | null
  from_email: string | null
  subject: string | null
  sent_at: string | null
  /** Cheap pre-model filter: true when it fired, with its stated reason. */
  prefilter_hit: boolean | null
  prefilter_reason: string | null
  /** The model's classification, e.g. rejection, interview_invite. */
  kind: string | null
  /** A LABEL or a number depending on the path that wrote it: the
   *  classifier reports 'high', while matchers report a float. Typed as
   *  number alone it crashed the analytics page on .toFixed, and guarded
   *  with typeof === 'number' it silently rendered nothing. */
  confidence: number | string | null
  deadline_at: string | null
  /** True when the model DERIVED the date rather than reading it in the
   *  email. It must never render like a date the sender stated. */
  deadline_inferred: boolean | null
  model: string | null
  /** Null means the matcher looked and found nothing, which is a state
   *  worth filtering for, not an absence. */
  application_id: number | null
  method: string | null
  match_confidence: number | null
  rationale: string | null
  company_name: string | null
  title: string | null
}

export interface MailListResult {
  rows: MailRow[]
  total: number
  page: number
  page_size: number
  /** Absent on APIs predating feat/admin-list-shapes; read by presence. */
  has_more?: boolean
  /** Echo of the applied list filters (job-scripts #360); its presence
   *  says kind, method and source accept comma lists. */
  filters?: Record<string, string[]>
  /** The params this endpoint accepts as filters (job-scripts #362). */
  filterable?: string[]
  /** Multi-column sort echo (job-scripts #483), by presence. */
  sorts?: Array<{ key: string; dir: 'asc' | 'desc' }>
  sortable?: string[]
}

export interface MailListParams {
  /** User id(s), comma list (job-scripts #362). */
  user?: string
  kind?: string
  /** Whether the matcher found an application. False is a first-class cut. */
  matched?: boolean
  source?: string
  prefilter?: boolean
  /**
   * Match method. The wire value for "nothing has run" is `never_attempted`
   * with an underscore; the analytics endpoint synthesizes the SAME state as
   * `never attempted` with a space, so a value taken from one and sent to the
   * other must be translated or it silently matches nothing.
   */
  method?: string
  /**
   * Whether the message was classified as anything other than not-job-related.
   * False also matches messages nothing has classified yet, so it returns
   * more than a "not job related" count taken from classified messages alone.
   */
  jobRelated?: boolean
  q?: string
  sort?: string
  dir?: 'asc' | 'desc'
  page: number
  pageSize: number
}

export async function listMail(p: MailListParams): Promise<MailListResult> {
  const q = new URLSearchParams()
  if (p.kind) q.set('kind', p.kind)
  if (p.matched !== undefined) q.set('matched', String(p.matched))
  if (p.source) q.set('source', p.source)
  if (p.prefilter !== undefined) q.set('prefilter', String(p.prefilter))
  if (p.method) q.set('method', p.method)
  if (p.jobRelated !== undefined) q.set('job_related', String(p.jobRelated))
  if (p.user) q.set('user', p.user)
  if (p.q) q.set('q', p.q)
  if (p.sort) q.set('sort', p.sort)
  if (p.dir) q.set('dir', p.dir)
  q.set('page', String(p.page))
  q.set('page_size', String(p.pageSize))
  const r = await adminFetch<Partial<MailListResult>>('GET', `/admin/mail?${q}`)
  return {
    rows: toArray<MailRow>(r?.rows),
    total: num(r?.total),
    page: num(r?.page) || p.page,
    page_size: num(r?.page_size) || p.pageSize,
    // Served since feat/admin-list-shapes; read by presence, so an older
    // API leaves it undefined and the page keeps its derived fallback.
    ...(typeof r?.has_more === 'boolean' ? { has_more: r.has_more } : {}),
    ...(Array.isArray(r?.sorts) ? { sorts: r.sorts } : {}),
    ...(Array.isArray(r?.sortable) ? { sortable: r.sortable } : {}),
    ...(r?.filters && typeof r.filters === 'object'
      ? { filters: r.filters }
      : {}),
    ...filterableEcho(r?.filterable),
  }
}

/** One append to the classification log. Oldest first; never collapsed. */
export interface MailEvent {
  [k: string]: unknown
  id?: number
  kind?: string | null
  confidence?: number | string | null
  model?: string | null
  created_at?: string | null
  /**
   * Why this classification was written, when it supersedes an earlier one.
   * The log is append-only and latest-wins, so a correction arrives as a NEW
   * event rather than an edit, and without this the chain shows two verdicts
   * with nothing saying the second retracted the first. Rendered as whatever
   * value arrives rather than matched against known reasons: the set will
   * grow, and a client that recognises only today's strings goes quiet on
   * tomorrow's.
   */
  detail?: { reason?: string | null } | null
}

/** One append to the match log, including manual overrides. */
export interface MailMatch {
  [k: string]: unknown
  id?: number
  application_id?: number | null
  method?: string | null
  match_confidence?: number | null
  rationale?: string | null
  company_name?: string | null
  title?: string | null
  job_id?: number | null
  created_at?: string | null
}

export interface MailDetail {
  message: MailRow | null
  events: MailEvent[]
  matches: MailMatch[]
  /** What matcher tier 1 would compare against. Present so a missed exact
   *  link can be diagnosed without re-running the matcher to guess why. */
  canonical_urls: string[]
}

export async function getMailDetail(id: number): Promise<MailDetail> {
  const r = await adminFetch<Partial<MailDetail>>('GET', `/admin/mail/${id}`)
  return {
    message: (r?.message as MailRow) ?? null,
    events: toArray<MailEvent>(r?.events),
    matches: toArray<MailMatch>(r?.matches),
    canonical_urls: toArray<string>(r?.canonical_urls),
  }
}

/**
 * Appends a manual match, or records why there is none.
 *
 * `outcome` separates the two reasons an admin leaves a message
 * unattached: 'no_application_found' is a failure to find one, while
 * 'not_an_application' is agreeing the message belongs to none, such as a
 * recruiter approach. Without it an admin's correct refusal was filed
 * beside the matcher's genuine misses, which is the distinction this
 * fleet has been separating everywhere else.
 */
export function setMailMatch(
  id: number,
  applicationId: number | null,
  outcome?: 'no_application_found' | 'not_an_application',
): Promise<unknown> {
  return adminFetch('POST', `/admin/mail/${id}/match`, {
    application_id: applicationId,
    ...(outcome ? { outcome } : {}),
  })
}

/* -------------------------------------------------------- mail analytics */

/**
 * Where the mail pipeline is wrong, as distributions rather than examples.
 *
 * Three things about this payload will render wrong if treated as ordinary
 * rows, and each is handled explicitly in the UI rather than left to the
 * reader:
 *
 * `matching.method` carries THREE states that look alike and mean different
 * things. 'unmatched' is the matcher failing to find a home; the API's
 * synthesized 'never attempted' means no match row exists at all; and
 * 'not_an_application' is the matcher correctly REFUSING to give one, because
 * a recruiter approach belongs to no application. Collapsing them loses the
 * difference between a failure, an absence and a correct decision.
 *
 * `prefilter.job_related_a_gate_would_have_dropped` is a COUNTERFACTUAL, not
 * an error count. The prefilter deliberately gates nothing, because a
 * filtered-out email is the one unrecoverable loss in this pipeline: the
 * posting closes and the thread does not come back. That number exists to
 * decide whether a gate could ever be affordable, so rendering it as failures
 * inverts its meaning.
 *
 * The sections do NOT share a denominator. `classification` counts every
 * message; `matching` and `sender_domains` both exclude not_job_related. They
 * must be labelled with the population each describes, since side by side
 * they invite a subtraction that means nothing.
 */
export interface MailAnalytics {
  /** null when the call asked for the whole corpus. */
  window_days: number | null
  /**
   * Never windowed, by design and with a test asserting it: how much mail
   * exists, when it starts, and how much is still unclassified are properties
   * of an eight-year import rather than of a slice of it. Every other section
   * DOES follow the window, so with one active these two describe different
   * populations and the UI says so.
   */
  corpus: {
    messages: number
    /** Messages with no classification event at all: the backlog. */
    unclassified: number
    oldest: string | null
    newest: string | null
    by_source: Array<{ source: string; messages: number }>
  }
  /**
   * The denominator each section actually counts over, served rather than
   * inferred: a frontend encoding exclusions it cannot see is the same drift
   * that the server-built drill links exist to prevent. Absent on deployments
   * before this was added, in which case the UI drops the exact figures
   * rather than substituting its own.
   */
  populations?: Partial<
    Record<
      'classification' | 'matching' | 'prefilter' | 'sender_domains',
      {
        messages: number
        excludes: string[]
        /** sender_domains only: the list is a LIMIT, and these say by how much. */
        domains_shown?: number
        domains_total?: number
      }
    >
  >
  classification: Array<{
    kind: string
    model: string | null
    /**
     * A categorical label - 'high' / 'medium' / 'low' - not a score. It was
     * typed as a number here and rendered with .toFixed(2), which threw on
     * every load and left the page on skeletons forever.
     *
     * Worth knowing before anyone builds a control on it: 99.79% of events
     * are 'high', and every error in a hand-judged sample was 'high'. The
     * field is effectively constant and there is no threshold to derive.
     */
    confidence: string | null
    messages: number
    /** The field the matcher compares on. A rise here is a matching failure
     * that has not happened yet. */
    no_company: number
    inferred_deadlines: number
  }>
  matching: Array<{ kind: string; method: string; messages: number }>
  prefilter: {
    cells: Array<{
      prefilter_hit: boolean
      job_related: boolean
      messages: number
    }>
    job_related_a_gate_would_have_dropped: number
    job_related_total: number
  }
  /** Top 40 by volume, not the whole set. */
  sender_domains: Array<{ domain: string; messages: number; matched: number }>
}

export async function getMailAnalytics(days = 0): Promise<MailAnalytics> {
  const r = await adminFetch<MailAnalytics>(
    'GET',
    `/admin/mail/analytics?days=${days}`,
  )
  // `corpus` was called `coverage` before it was made unconditionally
  // unwindowed; accept either so the page keeps working across the rollout
  // rather than rendering a corpus of zero, which would read as a measurement.
  const corpus =
    r?.corpus ??
    (r as unknown as { coverage?: MailAnalytics['corpus'] })?.coverage
  return {
    window_days: r?.window_days ?? null,
    corpus: {
      messages: corpus?.messages ?? 0,
      unclassified: corpus?.unclassified ?? 0,
      oldest: corpus?.oldest ?? null,
      newest: corpus?.newest ?? null,
      by_source: toArray(corpus?.by_source),
    },
    populations: r?.populations,
    classification: toArray(r?.classification),
    matching: toArray(r?.matching),
    prefilter: {
      cells: toArray(r?.prefilter?.cells),
      job_related_a_gate_would_have_dropped:
        r?.prefilter?.job_related_a_gate_would_have_dropped ?? 0,
      job_related_total: r?.prefilter?.job_related_total ?? 0,
    },
    sender_domains: toArray(r?.sender_domains),
  }
}

/* ------------------------------------------------- admin corrections */

/**
 * Candidates for re-matching one message, resolved against the MESSAGE
 * OWNER's applications rather than the caller's. That distinction is the
 * whole reason this exists separately from the user endpoint: on a
 * cross-user admin page, ranking against the admin's own applications
 * would be correct exactly when the admin is the owner and silently wrong
 * every other time.
 */
export interface AdminCandidates {
  message: {
    id: number
    subject: string | null
    from_email: string | null
    sent_at: string | null
    extracted_company: string | null
    extracted_title: string | null
  } | null
  applications: Array<{
    id: number
    company_name: string | null
    title: string | null
    stage: string | null
    event_count: number
    applied_at: string | null
    /** 'same company as this mail' or 'search match'. Different claims. */
    reason: string | null
  }>
  board_jobs: Array<{
    id: number
    company: string | null
    title: string | null
    status: string | null
  }>
  /** Two or more means the matcher DECLINED to choose, which is a
   *  different state from finding nothing and is usually the answer. */
  same_company_candidates: number
  total_applications: number
}

export async function getAdminMailCandidates(
  messageId: number,
  q?: string,
  limit = 20,
): Promise<AdminCandidates> {
  const params = new URLSearchParams({ limit: String(limit) })
  if (q) params.set('q', q)
  const r = await adminFetch<Record<string, unknown>>(
    'GET',
    `/admin/mail/${messageId}/candidates?${params}`,
  )
  const m = (r?.message ?? null) as Record<string, unknown> | null
  const str = (v: unknown) => (typeof v === 'string' ? v : null)
  return {
    message: m
      ? {
          id: num(m.id),
          subject: str(m.subject),
          from_email: str(m.from_email),
          sent_at: str(m.sent_at),
          extracted_company: str(m.extracted_company),
          extracted_title: str(m.extracted_title),
        }
      : null,
    applications: toArray<Record<string, unknown>>(r?.applications).map(
      (a) => ({
        id: num(a.id),
        company_name: str(a.company_name),
        title: str(a.title),
        stage: str(a.stage),
        event_count: num(a.event_count),
        applied_at: str(a.applied_at),
        reason: str(a.reason),
      }),
    ),
    board_jobs: toArray<Record<string, unknown>>(r?.board_jobs).map((j) => ({
      id: num(j.id),
      company: str(j.company),
      title: str(j.title),
      status: str(j.status),
    })),
    same_company_candidates: num(r?.same_company_candidates),
    total_applications: num(r?.total_applications),
  }
}

/** Both classify and its revert move the derived stage, so both report
 *  which applications changed: a correction can move an application
 *  nobody is currently looking at. */
export interface ClassifyResult {
  ok: boolean
  affected_application_ids: number[]
}

function toClassifyResult(r: Record<string, unknown>): ClassifyResult {
  return {
    ok: r?.ok !== false,
    affected_application_ids: toArray<number>(r?.affected_application_ids),
  }
}

export async function classifyAdminMail(
  messageId: number,
  body: { kind: string; company?: string; role_title?: string; note?: string },
): Promise<ClassifyResult> {
  const r = await adminFetch<Record<string, unknown>>(
    'POST',
    `/admin/mail/${messageId}/classify`,
    body,
  )
  return toClassifyResult(r)
}

export async function revertAdminMailClassification(
  messageId: number,
): Promise<ClassifyResult> {
  const r = await adminFetch<Record<string, unknown>>(
    'POST',
    `/admin/mail/${messageId}/classify/revert`,
    {},
  )
  return toClassifyResult(r)
}

/** The classification vocabulary, served rather than hardcoded: a local
 *  copy is what went stale and lost two providers on the settings page. */
export async function getMessageKinds(): Promise<string[]> {
  const r = await adminFetch<Record<string, unknown>>(
    'GET',
    '/user/message-kinds',
  )
  const list = Array.isArray(r?.kinds) ? r.kinds : r
  return toArray<unknown>(list)
    .map((k) =>
      typeof k === 'string' ? k : ((k as { kind?: string })?.kind ?? ''),
    )
    .filter(Boolean)
}
