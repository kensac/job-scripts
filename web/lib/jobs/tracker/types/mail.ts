/**
 * One verb the server offers on an item awaiting a decision (the resolve
 * contract, #271). `eligible: false` arrives WITH a printable reason;
 * omitted `affects` MEANS a one-item blast radius, not "unknown" (a verb
 * that can reach further always carries the count).
 */
export interface ResolveChoice {
  choice: string
  label: string
  eligible: boolean
  /**
   * Why this verb is refused, and the ONE `reason` in this contract that is
   * a FRAGMENT rather than a sentence ("no application at this company
   * yet"). It is typeset inline beside a greyed button, so it is lowercase
   * and unstopped on purpose. Every other field named `reason` here -
   * `implies.reason`, `ResolveResult.reason` - is a whole capitalised
   * sentence meant to stand alone. Render this one in a phrase and those
   * ones as prose; swapping the two reads as a typo either way.
   */
  reason?: string
  affects?: { messages: number }
  /**
   * Present when pressing this verb must collect an argument first, so the
   * client never has to know WHICH verb takes one. Presence, not value,
   * exactly like `affects` and `reason`.
   *
   * It travels with `target_source` always, and it is sent whether or not
   * the verb is eligible: needing a target is a property of the verb, not
   * of this row's luck, and learning it only from eligible rows would be
   * learning it from a sample.
   */
  needs_target?: true
  /**
   * Where the options come from, read as a key into the payload rather
   * than compared against a known value: the queue row names `candidates`
   * while the message-candidates picker names `applications`.
   */
  target_source?: string
}

/**
 * POST /user/resolve/{item}. Item ids are typed and prefixed
 * ("message:123") so new row producers need no route change. `target` is
 * the bare application id (assign_application only), NOT an AssignTarget
 * object: verified against src/api/routers/resolve.py, whose
 * ResolveRequest is `target: int | None`.
 */
export interface ResolveRequest {
  choice: string
  target?: number
  note?: string
}

/**
 * One item awaiting a person's decision, from GET /user/resolve/queue.
 *
 * Every optional here is read by PRESENCE, never by value: the route ships
 * `response_model_exclude_none=True`, so a field that does not apply is
 * absent rather than null. That is why the client normaliser deliberately
 * leaves these alone instead of defaulting them - a `?? ''` on one of them
 * silently converts "does not apply" into "empty".
 */
export interface ResolveItem {
  /**
   * Opaque and typed ("message:123", "match:456", "proposal:12:99",
   * "action:7"). POST it back verbatim; nothing here parses it, so a fifth
   * producer needs no change on this side.
   */
  id: string
  kind: string
  /** Higher first. The server has already sorted; do not re-sort. */
  rank: number
  /** A printable sentence saying WHY it ranks there. Rendered, not derived. */
  rank_reason: string
  /**
   * The verbs, and the whole interface: buttons render from this array in
   * server order and eligibility is never computed here. A fifth decision
   * type should cost this app zero changes.
   */
  choices: ResolveChoice[]
  message?: {
    id: number
    subject?: string
    from_email?: string
    sent_at?: string
    classified_as?: string
    extracted_company?: string
    extracted_title?: string
  }
  /** unmatched_message only: applications this message might belong to. */
  candidates?: Array<{
    id: number
    company_name?: string
    title?: string
    applied_at?: string
  }>
  application?: {
    id: number
    company_name?: string
    title?: string
    stage?: string
    on_board: boolean
    /**
     * The posting on the board, when there is one. OMITTED when the
     * application has no posting (mail predating the catalog is the normal
     * case), so read presence, not value: only a present job_id can open
     * the job detail drawer.
     */
    job_id?: number
  }
  /**
   * What answering reaches BEYOND this row, known before the click.
   * `board_updated: false` means the application has no board row, so a
   * status answer is recorded and nothing moves; `reason` says why. The
   * old endpoint reported a status it had not written, and re-inventing
   * that claim here would undo the fix.
   */
  implies?: {
    board_status: string
    from_status?: string
    board_updated: boolean
    /** A whole sentence, used alone. Never appended to copy of ours. */
    reason?: string
  }
  match?: {
    id: number
    method: string
    confidence?: string
    rationale?: string
    created_at?: string
  }
  /**
   * `settles_on` is load-bearing, not decoration. EMPTY means nothing that
   * ever arrives can close this and only the person can. NON-EMPTY means an
   * incoming message of one of those kinds closes it on its own. That
   * distinction is why respond_to_offer accumulates items that never close,
   * so the two cases must not look alike.
   */
  action?: {
    id: number
    kind: string
    due_at?: string | null
    settles_on: string[]
  }
}

/**
 * The queue, ranked across the whole population before paging. Both maps
 * describe the FULL population rather than the returned page, which is why
 * filtering re-fetches: slicing a loaded page client-side would
 * misrepresent the order and the counts at once.
 */
export interface ResolveQueue {
  items: ResolveItem[]
  total: number
  /** Rank reason sentence -> count. */
  by_rank: Record<string, number>
  /** Item kind -> count. Drives the filter chips. */
  by_kind: Record<string, number>
}

/**
 * POST /user/resolve/{item} response. `board_updated` is the honest half:
 * most applications have no board row at all, so accepting a status
 * proposal on one records the answer and moves nothing. When it is false
 * the surface says what `reason` says and must never claim a move.
 */
export interface ResolveResult {
  ok: boolean
  choice: string
  application_id?: number
  board_updated?: boolean
  board_status?: string
  /**
   * A whole sentence saying what actually happened ("Recorded. This
   * application is not on your board, so no status moved."), reported as
   * given. It already leads with the outcome, so prefixing it with our own
   * "Decision recorded" says it twice.
   */
  reason?: string
}

/**
 * One entry in GET /user/resolve/history. The log is append-only:
 * `superseded_by` present means this answer was later overturned, and BOTH
 * are shown, because a decision that vanishes when reversed takes the
 * evidence that the rule was wrong with it. `by` is "you" or
 * "administrator", the latter being an administrator correcting another
 * user's mailbox, which is deliberately visible to that user.
 */
export interface ResolveDecision {
  id: string
  at: string
  /**
   * "match" | "proposal" | "action" | "classification" today, but typed
   * open because the server sends a plain `str` (DecisionRow.kind) and the
   * whole point of this contract is that a fifth producer costs this app
   * nothing. A closed union here would invite an exhaustive switch that
   * breaks on the first new kind rather than rendering it.
   */
  kind: string
  /** The raw verb id, humanised for display. */
  decision: string
  by: string
  summary: string
  application_id?: number
  superseded_by?: string
  supersedes?: string
}

export interface ResolveHistory {
  decisions: ResolveDecision[]
  total: number
}

/* ------------------------------------------------------------- pipeline */

/**
 * What actually happened to an application, derived from its mail events.
 *
 * The stage is computed at READ TIME from the event stream and never
 * stored, so it can change without anything being edited: a reclassified
 * message retracts an event and the stage recomputes. Terminal stages beat
 * progress regardless of arrival order, so nothing flows through these in
 * sequence and they must never be drawn as a funnel.
 */
export type PipelineStage =
  | 'applied'
  | 'acknowledged'
  | 'assessment'
  | 'interviewing'
  | 'offer'
  | 'rejected'
  | 'withdrawn'
  | 'closed'

export const PIPELINE_STAGES: PipelineStage[] = [
  'applied',
  'acknowledged',
  'assessment',
  'interviewing',
  'offer',
  // The one stage the person asserts rather than one inferred from what an
  // employer sent: no employer mails to say you pulled out, so its source is
  // the board status ("No Longer Interested", 634 rows). It outranks every
  // event including a later acknowledgement, because ATS systems send those
  // on a schedule and none of them know the candidate has left.
  'rejected',
  'withdrawn',
  'closed',
]

export interface PipelineSummary {
  total: number
  /** Applications the user marked as never having been applications. Kept
   *  in the summary so corrections stay visible: without it the counts
   *  shrink week to week with nothing on screen explaining why. */
  dismissed: number
  with_evidence: number
  without_evidence: number
  /** Count per stage; absent stages are zero. */
  stages: Partial<Record<PipelineStage, number>>
  /** The stage vocabulary in process order with labels and which stages
   *  are terminal (job-scripts #360), by presence. */
  stage_meta?: Array<{ key: string; label: string; terminal: boolean }>
}

export interface PipelineRow {
  id: number
  /** Nullable by design: a 2022 application's posting was never in the
   *  catalog and never will be. Those are real applications with thinner
   *  records, not broken ones. */
  job_id: number | null
  company_name: string | null
  title: string | null
  applied_at: string | null
  stage: PipelineStage | null
  event_count: number
  last_event_at: string | null
  /** 'tracker' means the user entered it; 'apply' means the extension
   *  submitted a form whose posting is not on the board; 'email' means
   *  mail alone produced it, which is the only kind that can be
   *  dismissed. */
  source_provenance: string | null
  /** Strongest tier among the application's current matches, which is a
   *  property of the matches rather than of the application. */
  tier: string | null
  confidence: number | null
  dismissed_at?: string | null
  /** The posting's status on the person's board, when the application
   *  has a posting there; null when it has none to disagree with. */
  board_status: string | null
}

/** No in_force flag: the stage is derived from ALL of an application's
 *  events, so no single one is the current record and the UI must not
 *  invent that by marking the last row. Only matches carry in_force. */
export interface PipelineEvent {
  [k: string]: unknown
  id?: number
  kind?: string | null
  occurred_at?: string | null
  sent_at?: string | null
  subject?: string | null
  deadline_at?: string | null
  deadline_inferred?: boolean
}

export interface PipelineMatch {
  [k: string]: unknown
  id?: number
  message_id?: number | null
  /** Null with method 'detached' is the correction row for a detach: the
   *  match is not deleted, a newer row supersedes it. */
  application_id?: number | null
  /** Carries the match tier (exact_link, ats_company, company_title,
   *  derived) and 'detached' for a correction row. */
  method?: string | null
  confidence?: number | null
  rationale?: string | null
  from_email?: string | null
  sent_at?: string | null
  /** Null when the message has no classification yet. */
  evidence?: MatchEvidence | null
  in_force?: boolean
  created_at?: string | null
  subject?: string | null
  note?: string | null
}

export interface PipelineActionItem {
  [k: string]: unknown
  id?: number
  kind?: string | null
  /** The event kinds that can ever close this item. EMPTY means nothing
   *  was ever going to: reply_to_recruiter has no closing event, so an
   *  unresolved one is unresolved by construction rather than outstanding,
   *  at any age. The distinction is a property of the kind, not of the
   *  item's age; measured, a 2020 offer and a 2026 offer are in exactly
   *  the same state, so any recency rule would have been wrong. */
  settles_on?: string[]
  due_at?: string | null
  event_id?: number | null
  resolved_at?: string | null
  resolution?: string | null
  resolved_by_event_id?: number | null
}

export interface PipelineDetail {
  application: PipelineRow | null
  events: PipelineEvent[]
  matches: PipelineMatch[]
  action_items: PipelineActionItem[]
  dismissed_at?: string | null
  dismissed_reason?: string | null
}

export interface PipelineQuery {
  /** Comma-separated stage list; a lens is a set. */
  stage?: string
  sort?: string
  dir?: 'asc' | 'desc'
  provenance?: string
  tier?: string
  q?: string
  /** How many applications to read, after the cursor `after`. */
  first: number
  after: string | null
}

/** The applications as a connection (job-scripts `api.connections`). */
export interface PipelineList {
  nodes: PipelineRow[]
  page_info: { end_cursor: string | null; has_next_page: boolean }
  total_count: number
  /**
   * Echo of the list filters applied, present (even as `{}`) on an API
   * that accepts comma lists for provenance and tier (job-scripts #360).
   * Its presence is the probe: with it the controls are multi-selects,
   * without it they stay single so an older API is never sent "a,b".
   */
  filters?: Record<string, string[]>
  /** Counts over every application, before the list's own filters. */
  summary: PipelineSummary
}

/**
 * Candidates for reassigning one message.
 *
 * The default list is not a search ranking. The matcher REFUSES when two
 * applications at one employer are both plausible, which is why such
 * messages are unmatched, so the candidates it declined to choose between
 * are the answer nearly every time. `same_company_candidates` >= 2 means it
 * refused on purpose, which is a different state from finding nothing and
 * must not render like it.
 */
export interface MessageCandidate {
  id: number
  job_id: number | null
  company_name: string | null
  title: string | null
  applied_at: string | null
  source_provenance: string | null
  dismissed_at: string | null
  stage: string | null
  event_count: number
  /** 'same company as this mail' or 'search match'. Different claims, so
   *  they are never merged into one list. */
  reason: string | null
}

/** A tracked posting with no application yet. Fields come from `jobs`, so
 *  they are `company`/`title` rather than the application's `company_name`:
 *  do not share a row renderer between the two lists. */
export interface CandidateBoardJob {
  id: number
  company: string | null
  title: string | null
  url: string | null
  date_applied: string | null
  status: string | null
}

export interface MessageCandidates {
  message: {
    id: number
    subject: string | null
    from_email: string | null
    sent_at: string | null
    extracted_company: string | null
    extracted_title: string | null
  } | null
  applications: MessageCandidate[]
  board_jobs: CandidateBoardJob[]
  /** A count, not the rows. The rows are in `applications`. */
  same_company_candidates: number
  total_applications: number
  /** The server-declared verbs for this message (resolve contract), by
   *  presence; the modal keeps its own two as the fallback. */
  choices?: ResolveChoice[]
}

/** Exactly one of these three shapes. An email may never create a posting,
 *  so there is no job-creating variant and the UI offers none. */
export type AssignTarget =
  | { application_id: number }
  | { job_id: number }
  | { company_name: string; title: string }

/**
 * Why a message was attached to an application.
 *
 * Subject and sender show that mail exists; this shows what the match was
 * made ON. Almost every field here is a model's reading rather than an
 * observation, and the two must not render alike: `from_domain` is the one
 * fact no model produced, and hand validation found half of all derived
 * applications came from an ATS domain, which a person recognises instantly.
 */
export interface MatchEvidence {
  /** What the classifier read, and therefore what tiers 2 and 3 actually
   *  compared. If this extraction is wrong the match is wrong, and the
   *  conclusion looks identical either way. */
  extracted_company: string | null
  extracted_title: string | null
  classified_as: string | null
  classifier_confidence: string | null
  classifier_model: string | null
  /** Observed, not inferred. */
  from_domain: string | null
  /**
   * The WHOLE message with offsets into it, rather than an excerpt. An
   * excerpt followed by a button to read the same message again showed the
   * text twice and made the reader do the joining; offsets keep the body
   * exactly as the sender wrote it and let the UI mark the mention in
   * place.
   *
   * `start` is null whenever the company never appears verbatim, which is
   * common and is not a failure: a classifier reads a company off a
   * signature or a logo as often as out of a sentence. Then the message
   * renders unmarked rather than implying something was found.
   */
  mention: {
    text: string | null
    start: number | null
    end: number | null
    term: string | null
  } | null
  body_chars?: number | null
}

/** The whole message, for when the excerpt is not enough. */
export interface FullMessage {
  id: number
  provider_message_id: string | null
  provider_thread_id: string | null
  source: string | null
  from_email: string | null
  from_name: string | null
  to_emails: string[]
  subject: string | null
  sent_at: string | null
  body_text: string | null
  /**
   * Sanitised display markup (#266/#272), or null when the message had no
   * markup (the common case until the backfill runs). Server-side nh3
   * allowlisting already removed scripts, styles, handlers and javascript:
   * URLs, and remote sources are MOVED to data-blocked-src/-srcset rather
   * than loaded; the client's half of the contract is to render this only
   * inside a sandboxed iframe and never load remote content by default.
   */
  body_html: string | null
  /** How many remote fetches were stripped; the cost of "load images". */
  blocked_remote_content: number
  prefilter_hit: boolean | null
  prefilter_reason: string | null
}

/**
 * One row of the user's own mail: what arrived and where it went.
 *
 * Deliberately not the admin debug view with different auth. That one
 * answers why the classifier decided something and needs the message body
 * to do it; this answers what arrived and where it landed, and should not
 * grow into a debugger.
 */
export interface UserMailRow {
  id: number
  subject: string | null
  from_email: string | null
  sent_at: string | null
  source: string | null
  kind: string | null
  confidence: number | null
  /** What the classifier read out of the mail, as against `company_name`,
   *  which is the application it actually reached. */
  extracted_company: string | null
  application_id: number | null
  method: string | null
  company_name: string | null
  title: string | null
}

/** A list as a connection (job-scripts `api.connections`). */
export interface MailConnection<T> {
  nodes: T[]
  page_info: { end_cursor: string | null; has_next_page: boolean }
  total_count: number
}

export type UserMailList = MailConnection<UserMailRow>

/**
 * The unit a person actually thinks in: the exchange, not the message.
 *
 * Thread-rooted from the API rather than grouped client-side, because
 * grouping a page of messages yields partial threads at every page
 * boundary. `needs_attention` is the correctable pile (job-related mail
 * that reached no application) and deliberately NOT "unread": no such
 * concept exists, and inventing one would be a second inbox to maintain.
 */
export interface MailThread {
  thread_id: string
  subject: string | null
  participants: string[]
  kinds: string[]
  message_count: number
  started_at: string | null
  last_activity_at: string | null
  needs_attention: boolean
  latest_message_id: number | null
  application_id: number | null
}

export type MailThreadList = MailConnection<MailThread>

export interface ThreadMessage {
  id: number
  subject: string | null
  from_email: string | null
  from_name: string | null
  sent_at: string | null
  body_text: string | null
  /** Sanitised markup and its blocked-remote count, the same contract as
   *  FullMessage; absent on an older API, and the entry renders text. */
  body_html?: string | null
  blocked_remote_content?: number
  kind: string | null
  application_id: number | null
  company_name: string | null
  title: string | null
}

export interface ThreadRead {
  messages: ThreadMessage[]
  total: number
  /** One key holds 474 messages (a mailing list reusing a thread id), so
   *  the reader caps and says so rather than pretending it showed all. */
  truncated: boolean
}
