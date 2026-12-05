'use client'

import {
  PIPELINE_STAGES,
  type AssignTarget,
  type CandidateBoardJob,
  type FullMessage,
  type MailConnection,
  type MailThreadList,
  type MessageCandidate,
  type MessageCandidates,
  type PipelineActionItem,
  type PipelineDetail,
  type PipelineEvent,
  type PipelineList,
  type PipelineMatch,
  type PipelineQuery,
  type PipelineRow,
  type PipelineStage,
  type PipelineSummary,
  type ResolveChoice,
  type ResolveDecision,
  type ResolveHistory,
  type ResolveItem,
  type ResolveQueue,
  type ResolveRequest,
  type ResolveResult,
  type ThreadRead,
  type UserMailList,
} from '../types'
import { call, toArray } from './request'

/**
 * The resolve contract's write path (#271): one POST for every decision a
 * person can make about an item, enumerated by the server. Not deployed
 * until the fleet rolls; callers surface the API's own error until then.
 */
export function resolveItem(
  itemId: string,
  req: ResolveRequest,
): Promise<ResolveResult> {
  return call('POST', `/user/resolve/${itemId}`, req)
}

/**
 * GET /user/resolve/queue: everything waiting on this user, of every kind,
 * already ranked by the server.
 *
 * `kinds` filters SERVER-side on purpose. The ranking spans the whole
 * population before paging, so hiding rows from a loaded page would
 * misrepresent the order and the counts at once - the filter has to go
 * back to the server, which is why this takes kinds rather than the caller
 * doing an `items.filter`.
 *
 * Only the arrays and the counters are normalised. Every optional field on
 * an item is deliberately passed through untouched, because the route
 * omits what does not apply and presence IS the signal: defaulting them
 * here would erase the difference between "no blast radius stated" and
 * "affects exactly one".
 */
export function listResolveQueue(p?: {
  limit?: number
  offset?: number
  /** Repeatable `kind=`; omit entirely for everything. */
  kinds?: readonly string[]
}): Promise<ResolveQueue> {
  const q = pageParams(p)
  for (const k of p?.kinds ?? []) q.append('kind', k)
  const qs = q.toString()
  return call<Record<string, unknown>>(
    'GET',
    `/user/resolve/queue${qs ? `?${qs}` : ''}`,
  ).then((r) => ({
    items: toArray<ResolveItem>(r?.items),
    total: typeof r?.total === 'number' ? r.total : 0,
    by_rank: isCountMap(r?.by_rank) ? r.by_rank : {},
    by_kind: isCountMap(r?.by_kind) ? r.by_kind : {},
  }))
}

/** The optional paging pair; an unset one is left to the server. */
function pageParams(p?: { limit?: number; offset?: number }): URLSearchParams {
  const q = new URLSearchParams()
  if (p?.limit !== undefined) q.set('limit', String(p.limit))
  if (p?.offset !== undefined) q.set('offset', String(p.offset))
  return q
}

/** A `{label: count}` map, or nothing usable. */
function isCountMap(v: unknown): v is Record<string, number> {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}

/**
 * GET /user/resolve/history: what this user (or an administrator acting on
 * their mailbox) has already decided. Append-only, so an overturned answer
 * is still in here alongside the one that overturned it.
 */
export function listResolveHistory(p?: {
  limit?: number
  offset?: number
}): Promise<ResolveHistory> {
  const qs = pageParams(p).toString()
  return call<Record<string, unknown>>(
    'GET',
    `/user/resolve/history${qs ? `?${qs}` : ''}`,
  ).then((r) => ({
    decisions: toArray<ResolveDecision>(r?.decisions),
    total: typeof r?.total === 'number' ? r.total : 0,
  }))
}

/* ------------------------------------------------------------- pipeline */

function n(v: unknown): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : 0
}

function str(v: unknown): string | null {
  return typeof v === 'string' ? v : null
}

/** The tier is named `strongest_tier` on the wire, which is the honest name:
 *  it is the strongest among the application's current matches, not a
 *  property the application itself has. */
function toRow(a: Record<string, unknown>): PipelineRow {
  return {
    id: n(a.id),
    job_id: typeof a.job_id === 'number' ? a.job_id : null,
    company_name: str(a.company_name),
    title: str(a.title),
    applied_at: str(a.applied_at),
    stage: (str(a.stage) as PipelineRow['stage']) ?? null,
    event_count: n(a.event_count),
    last_event_at: str(a.last_event_at),
    source_provenance: str(a.source_provenance),
    tier: str(a.strongest_tier),
    confidence:
      typeof a.tier_confidence === 'number' ? a.tier_confidence : null,
    dismissed_at: str(a.dismissed_at),
    board_status: str(a.board_status),
  }
}

/**
 * The stage counts, read tolerantly. They arrive on the list response,
 * which derived them from the same rows, so the page asks once.
 *
 * The API may nest them under `stages` or carry them as top-level fields;
 * this reads either rather than guessing one and silently rendering zeros
 * if the other arrives. A missing stage is genuinely zero here, since the
 * server derives every stage from the same code that derives the list.
 */
function toPipelineSummary(r: Record<string, unknown>): PipelineSummary {
  // `counts` omits stages with no applications rather than sending
  // zeros, so the six are rendered from our own list and a missing key
  // is a real zero. Reading only what the API sent would make a stage
  // he happens to have none of vanish from the page.
  const counts = (r?.counts ?? {}) as Record<string, unknown>
  const meta = toArray<Record<string, unknown>>(r?.stages).filter(
    (m): m is { key: string; label: string; terminal: boolean } =>
      typeof m.key === 'string' &&
      typeof m.label === 'string' &&
      typeof m.terminal === 'boolean',
  )
  // The served vocabulary when there is one, else our own list, so a
  // stage the server added still gets its zero.
  const keys: string[] =
    meta.length > 0 ? meta.map((m) => m.key) : [...PIPELINE_STAGES]
  const stages: Partial<Record<PipelineStage, number>> = {}
  for (const k of keys) {
    stages[k as PipelineStage] =
      typeof counts[k] === 'number' ? (counts[k] as number) : 0
  }
  return {
    ...(Array.isArray(r?.stages) ? { stage_meta: meta } : {}),
    total: n(r?.total),
    dismissed: n(r?.dismissed),
    with_evidence: n(r?.with_evidence),
    without_evidence: n(r?.without_evidence),
    stages,
  }
}

export function listPipeline(p: PipelineQuery): Promise<PipelineList> {
  const q = new URLSearchParams({ first: String(p.first) })
  if (p.after) q.set('after', p.after)
  // Comma-separated: a lens is a SET of stages, so "over" is one request
  // rather than three that have to be paged and merged.
  if (p.stage) q.set('stage', p.stage)
  if (p.sort) q.set('sort', p.sort)
  if (p.dir) q.set('dir', p.dir)
  if (p.provenance) q.set('provenance', p.provenance)
  if (p.tier) q.set('tier', p.tier)
  if (p.q) q.set('q', p.q)
  // The summary counts closed applications, so the table has to be able to
  // show them or the count links to a view that cannot contain them.
  q.set('include_closed', 'true')
  return call<Record<string, unknown>>('GET', `/user/pipeline?${q}`).then(
    (r) => {
      const info = (r?.page_info ?? {}) as Record<string, unknown>
      return {
        nodes: toArray<Record<string, unknown>>(r?.nodes).map(toRow),
        page_info: {
          end_cursor: str(info.end_cursor),
          has_next_page: info.has_next_page === true,
        },
        total_count: n(r?.total_count),
        // By presence: the echo is the capability probe for list filters.
        ...(r?.filters && typeof r.filters === 'object'
          ? { filters: r.filters as Record<string, string[]> }
          : {}),
        summary: toPipelineSummary(
          (r?.summary ?? {}) as Record<string, unknown>,
        ),
      }
    },
  )
}

/** The detail returns the application's fields FLAT rather than nested, so
 *  the row is rebuilt from the top level. */
export function getPipelineApplication(id: number): Promise<PipelineDetail> {
  return call<Record<string, unknown>>('GET', `/user/pipeline/${id}`).then(
    (r) => ({
      application: toRow(r ?? {}),
      events: toArray<PipelineEvent>(r?.events),
      matches: toArray<PipelineMatch>(r?.matches),
      action_items: toArray<PipelineActionItem>(r?.actions),
      dismissed_at: (r?.dismissed_at as string) ?? null,
      dismissed_reason: (r?.dismissed_reason as string) ?? null,
    }),
  )
}

/**
 * Corrections. All four append rather than edit, so a mistake is a newer
 * row and the reversal is another one; nothing is ever deleted, and the
 * stage recomputes from what remains.
 */
export function detachPipelineMatch(
  id: number,
  matchId: number,
  note?: string,
): Promise<unknown> {
  return call('POST', `/user/pipeline/${id}/matches/${matchId}/detach`, {
    note: note ?? '',
  })
}

export function reattachPipelineMatch(
  id: number,
  matchId: number,
  note?: string,
): Promise<unknown> {
  return call('POST', `/user/pipeline/${id}/matches/${matchId}/reattach`, {
    note: note ?? '',
  })
}

/** Rejected with 409 for tracker-provenance applications: the user created
 *  those, so no mail correction may remove them. */
export function dismissPipelineApplication(
  id: number,
  note?: string,
): Promise<unknown> {
  return call('POST', `/user/pipeline/${id}/dismiss`, { note: note ?? '' })
}

export function restorePipelineApplication(
  id: number,
  note?: string,
): Promise<unknown> {
  return call('POST', `/user/pipeline/${id}/restore`, { note: note ?? '' })
}

/** Candidates for reassigning one message. */
export function getMessageCandidates(
  messageId: number,
  q?: string,
  limit = 20,
): Promise<MessageCandidates> {
  const params = new URLSearchParams({ limit: String(limit) })
  if (q) params.set('q', q)
  return call<Record<string, unknown>>(
    'GET',
    `/user/messages/${messageId}/candidates?${params}`,
  ).then((r) => {
    const msg = (r?.message ?? null) as Record<string, unknown> | null
    return {
      message: msg
        ? {
            id: n(msg.id),
            subject: str(msg.subject),
            from_email: str(msg.from_email),
            sent_at: str(msg.sent_at),
            extracted_company: str(msg.extracted_company),
            extracted_title: str(msg.extracted_title),
          }
        : null,
      applications: toArray<Record<string, unknown>>(r?.applications).map(
        (a): MessageCandidate => ({
          id: n(a.id),
          job_id: typeof a.job_id === 'number' ? a.job_id : null,
          company_name: str(a.company_name),
          title: str(a.title),
          applied_at: str(a.applied_at),
          source_provenance: str(a.source_provenance),
          dismissed_at: str(a.dismissed_at),
          stage: str(a.stage),
          event_count: n(a.event_count),
          reason: str(a.reason),
        }),
      ),
      board_jobs: toArray<Record<string, unknown>>(r?.board_jobs).map(
        (j): CandidateBoardJob => ({
          id: n(j.id),
          company: str(j.company),
          title: str(j.title),
          url: str(j.url),
          date_applied: str(j.date_applied),
          status: str(j.status),
        }),
      ),
      same_company_candidates: n(r?.same_company_candidates),
      total_applications: n(r?.total_applications),
      ...(Array.isArray(r?.choices)
        ? { choices: toArray<ResolveChoice>(r?.choices) }
        : {}),
    }
  })
}

/**
 * Assign a message to an application, to a tracked posting (which creates
 * the application), or to a new job-less application. Returns the id to
 * refetch rather than the object, because the application may not have
 * existed a moment ago.
 */
export function assignMessage(
  messageId: number,
  target: AssignTarget,
): Promise<{
  ok: boolean
  application_id: number | null
  /** How many messages actually moved. `whole_thread` defaults TRUE, so an
   *  assignment from a single row can move a whole conversation, and the
   *  UI must be able to say what it did rather than implying it moved one. */
  messages_assigned: number | null
}> {
  return call<Record<string, unknown>>(
    'POST',
    `/user/messages/${messageId}/assign`,
    target,
  ).then((r) => ({
    ok: r?.ok === true,
    application_id:
      typeof r?.application_id === 'number' ? r.application_id : null,
    messages_assigned:
      typeof r?.messages_assigned === 'number' ? r.messages_assigned : null,
  }))
}

/** The whole message behind a match, fetched only when asked for. */
export function getFullMessage(messageId: number): Promise<FullMessage> {
  return call<Record<string, unknown>>(
    'GET',
    `/user/messages/${messageId}`,
  ).then((r) => ({
    id: n(r?.id),
    provider_message_id: str(r?.provider_message_id),
    provider_thread_id: str(r?.provider_thread_id),
    source: str(r?.source),
    from_email: str(r?.from_email),
    from_name: str(r?.from_name),
    to_emails: toArray<string>(r?.to_emails),
    subject: str(r?.subject),
    sent_at: str(r?.sent_at),
    body_text: str(r?.body_text),
    body_html: str(r?.body_html),
    blocked_remote_content:
      typeof r?.blocked_remote_content === 'number'
        ? r.blocked_remote_content
        : 0,
    prefilter_hit:
      typeof r?.prefilter_hit === 'boolean' ? r.prefilter_hit : null,
    prefilter_reason: str(r?.prefilter_reason),
  }))
}

/** The classifier's kinds, served rather than copied.
 *
 * A client-side list drifts silently the moment the backend adds a kind: the
 * filter simply stops offering it and every page still looks correct. The
 * endpoint exists so the vocabulary has one owner.
 */
export function listMessageKinds(): Promise<string[]> {
  return call<Record<string, unknown>>('GET', '/user/message-kinds').then((r) =>
    toArray<unknown>(Array.isArray(r?.kinds) ? r.kinds : r)
      .map((k) =>
        typeof k === 'string' ? k : ((k as { kind?: string })?.kind ?? ''),
      )
      .filter(Boolean),
  )
}

/** A connection's page info, read tolerantly. */
function pageInfo(
  r: Record<string, unknown>,
): MailConnection<never>['page_info'] {
  const info = (r?.page_info ?? {}) as Record<string, unknown>
  return {
    end_cursor: str(info.end_cursor),
    has_next_page: info.has_next_page === true,
  }
}

/** The user's own mail: what arrived and where it went. */
export function listUserMail(p: {
  /** Comma-separated list; a lens is a SET of kinds. */
  kind?: string
  matched?: boolean
  q?: string
  sort?: string
  dir?: 'asc' | 'desc'
  application_id?: number
  first: number
  after: string | null
}): Promise<UserMailList> {
  const q = new URLSearchParams({ first: String(p.first) })
  if (p.after) q.set('after', p.after)
  if (p.kind) q.set('kind', p.kind)
  if (p.matched !== undefined) q.set('matched', String(p.matched))
  if (p.q) q.set('q', p.q)
  if (p.sort) q.set('sort', p.sort)
  if (p.dir) q.set('dir', p.dir)
  if (p.application_id !== undefined)
    q.set('application_id', String(p.application_id))
  return call<Record<string, unknown>>('GET', `/user/mail?${q}`).then((r) => ({
    nodes: toArray<Record<string, unknown>>(r?.nodes).map((m) => ({
      id: n(m.id),
      subject: str(m.subject),
      from_email: str(m.from_email),
      sent_at: str(m.sent_at),
      source: str(m.source),
      kind: str(m.kind),
      confidence: typeof m.confidence === 'number' ? m.confidence : null,
      extracted_company: str(m.extracted_company),
      application_id:
        typeof m.application_id === 'number' ? m.application_id : null,
      method: str(m.method),
      company_name: str(m.company_name),
      title: str(m.title),
    })),
    page_info: pageInfo(r),
    total_count: n(r?.total_count),
    // The wire also carries by_kind; nothing renders it, so it is not
    // normalized here (a parsed field with an invariant comment and no
    // reader is how the last false claim survived two audits).
  }))
}

export function listThreads(p: {
  needs_attention?: boolean
  q?: string
  first: number
  after: string | null
}): Promise<MailThreadList> {
  const q = new URLSearchParams({ first: String(p.first) })
  if (p.after) q.set('after', p.after)
  if (p.needs_attention !== undefined)
    q.set('needs_attention', String(p.needs_attention))
  if (p.q) q.set('q', p.q)
  return call<Record<string, unknown>>('GET', `/user/threads?${q}`).then(
    (r) => ({
      nodes: toArray<Record<string, unknown>>(r?.nodes).map((t) => ({
        thread_id: str(t.thread_id) ?? '',
        subject: str(t.subject),
        participants: toArray<string>(t.participants),
        kinds: toArray<string>(t.kinds),
        message_count: n(t.message_count),
        started_at: str(t.started_at),
        last_activity_at: str(t.last_activity_at),
        needs_attention: t.needs_attention === true,
        latest_message_id:
          typeof t.latest_message_id === 'number' ? t.latest_message_id : null,
        application_id:
          typeof t.application_id === 'number' ? t.application_id : null,
      })),
      page_info: pageInfo(r),
      total_count: n(r?.total_count),
    }),
  )
}

/** The exchange around one message, oldest first. */
export function readThread(messageId: number, limit = 50): Promise<ThreadRead> {
  return call<Record<string, unknown>>(
    'GET',
    `/user/messages/${messageId}/thread?limit=${limit}`,
  ).then((r) => ({
    messages: toArray<Record<string, unknown>>(r?.messages).map((m) => ({
      id: n(m.id),
      subject: str(m.subject),
      from_email: str(m.from_email),
      from_name: str(m.from_name),
      sent_at: str(m.sent_at),
      body_text: str(m.body_text),
      // The thread carries the same sanitised markup the single-message
      // read does; dropping it here was why a thread rendered as text
      // while the reader rendered the document.
      ...('body_html' in m ? { body_html: str(m.body_html) } : {}),
      ...(typeof m.blocked_remote_content === 'number'
        ? { blocked_remote_content: m.blocked_remote_content }
        : {}),
      kind: str(m.kind),
      application_id:
        typeof m.application_id === 'number' ? m.application_id : null,
      company_name: str(m.company_name),
      title: str(m.title),
    })),
    total: n(r?.total),
    truncated: r?.truncated === true,
  }))
}
