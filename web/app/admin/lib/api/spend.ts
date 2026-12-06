import { adminFetch, filterableEcho, num, toArray } from './client'

export type SpendReach = 'reachable' | 'unreachable' | 'no_posting'

/** One row of the recorded ledger (job-scripts #489). */
export interface LedgerRow {
  calls: number
  ledger_rows: number
  priced_calls: number
  unpriced_calls: number
  unknown_model_calls: number
  cost_usd: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  cached_tokens: number
  /** Null means no grouped row has a known cache-write count. A non-null sum
   * is the known subtotal even when other rows remain unknown. */
  cache_write_tokens?: number | null
  /** Rows whose cache-write token count is unavailable, not free. */
  cache_write_unknown_calls?: number
  batched_calls: number
  models: number
  first_call: string | null
  last_call: string | null
}

export interface SpendCap {
  enabled: boolean
  spent_usd: number
  /** Held by batches submitted and not yet collected: counted against the
   *  cap with spent_usd, and not yet in the ledger. Absent from an API
   *  older than reservations. */
  reserved_usd?: number
  cap_usd: number
  headroom_usd: number | null
  used_fraction: number | null
  projected_usd: number | null
  projected_exceeds: boolean
  scope?: string
  excludes?: string
  shared_key_possible?: boolean
  shared_key_note?: string
}

/**
 * GET /admin/spend: the cost story over a window. Money fields are
 * server-priced decimals; display them verbatim and NEVER sum them
 * client-side (totals.cost_usd is the authority). unrealized_savings_usd
 * is ALREADY the saving (half of what batchable sync calls cost), not a
 * number to halve again.
 */
export interface AdminSpend {
  window: { days: number; from: string | null; to: string | null }
  totals: {
    cost_usd: number
    calls: number
    unpriced_calls: number
    prompt_tokens: number
    completion_tokens: number
    cached_tokens: number
    reasoning_tokens: number
    cache_write_tokens?: number | null
    cache_write_unknown_calls?: number
    first_call: string | null
    last_call: string | null
  }
  batching: {
    batched_calls: number
    sync_calls: number
    batched_cost_usd: number
    sync_cost_usd: number
    batchable_sync_calls: number
    unrealized_savings_usd: number
    /** "verdict_metadata_hypothesis" (job-scripts #489): the saving is a
     *  hypothesis drawn from verdict metadata, a diagnostic, never a
     *  verified saving. Absent on older APIs. */
    basis?: string
  }
  by_check_type: Array<{
    check_type: string
    calls: number
    cost_usd: number
    prompt_tokens: number
    completion_tokens: number
    reasoning_tokens: number
    cached_tokens: number
    batched_calls: number
    /** Verdicts written by a joint call whose cost is booked to another
     *  check type; explains a near-zero cost that is NOT cheapness. */
    joint_call_rows: number
    cache_write_tokens?: number | null
    cache_write_unknown_calls?: number
  }>
  by_model: Array<{
    model: string
    calls: number
    cost_usd: number
    total_tokens: number
    unpriced_calls: number
  }>
  /**
   * Every AI call, grouped by the purpose that made it, from `api_usage`.
   *
   * This is the only place non-posting work appears at all. `by_check_type`
   * comes from `ai_queries`, the VERDICT log, which is URL-keyed and
   * structurally blind to any call that is not about a job posting, so mail
   * classification cannot show up there no matter what it costs. It is the
   * largest line in the window.
   *
   * `models` is a COUNT of distinct models, not a list. `unpriced_calls` is
   * work whose rate nobody looked up, so it is cost UNKNOWN rather than zero.
   */
  by_purpose?: Array<{
    purpose: string
    calls: number
    unpriced_calls: number
    cost_usd: number
    prompt_tokens: number
    completion_tokens: number
    batched_calls: number
    models: number
    first_call: string | null
    last_call: string | null
    cache_write_tokens?: number | null
    cache_write_unknown_calls?: number
  }>
  /**
   * Whether the posting a call was about can be reached by any user, from
   * the gate that now decides which postings the AI sweeps touch at all.
   *
   * Two of the three buckets are easy to misread. `reachable` is a posting
   * a person can open: it came from a board somebody subscribes to and an
   * admin has not switched off, or it did not come from a board at all (a
   * sheet import or an upload), or it already sits on somebody's board -
   * so "reachable" is not "subscribed", and sheet_import is the case that
   * proves it. `unreachable` is the number that should be zero.
   * `no_posting` is work whose url has no `jobs` row at all: the
   * requirements and embedding sweeps are url-keyed deliberately, because
   * a job-keyed sweep would silently drop the fifth of the corpus whose
   * row is gone and whose page can never be scraped again. It is neither
   * reachable nor waste, its source cannot be named because the row that
   * named it is gone, and it is never folded into `unreachable`.
   *
   * A bucket with no calls is ABSENT from an array that is itself present,
   * so an absent bucket there means zero calls and renders as zero. The
   * key missing ENTIRELY is an older API that was never asked, which is
   * not the same claim and renders nothing.
   */
  by_reach?: Array<{
    reach: SpendReach
    calls: number
    unpriced_calls: number
    cost_usd: number
    total_tokens: number
  }>
  /**
   * One row per (source, reach), ordered by `total_tokens` descending -
   * tokens rather than cost, because cost is understated wherever a call
   * is unpriced. `source` is `''` where reach is `no_posting`, the row
   * that would have named it being gone.
   */
  by_source_reach?: Array<{
    source: string
    reach: SpendReach
    calls: number
    unpriced_calls: number
    cost_usd: number
    total_tokens: number
  }>
  /**
   * Where this week's spend on the instance's keys sits against the weekly
   * dollar cap (`weekly_spend_cap_usd`), as a position rather than a
   * total: "how much room is left" is the question someone deciding whether
   * to start a backfill actually has, and it was answerable nowhere.
   *
   * `scope` and `excludes` are FACTS about what the cap counts and are
   * rendered as such. `shared_key_possible` is a deployment property this
   * process cannot verify from inside itself, so it renders as a possibility
   * and its wording comes from `shared_key_note` rather than from copy here:
   * the day the keys are split the flag goes false and any sentence naming
   * the other services would have become a stale claim.
   *
   * Optional throughout, because the disclosure fields arrive with a pin
   * bump and an older API answers without them.
   */
  spend_cap?: SpendCap
  /**
   * The recorded estimates (job-scripts #489): every usage record in
   * `api_usage`, priced by the recorded rate. A record is a request or a
   * whole batch aggregate, so counts are RECORDS, never provider calls;
   * `ledger_rows` is the preferred name and `calls` its alias on the same
   * basis. `unpriced_calls` and `unknown_model_calls` are work whose cost
   * is unknown, not zero, and travel beside every cost. The rows after
   * `note` arrive by presence; older APIs serve the three totals alone.
   *
   * `spend_total_usd` and `verdict_total_usd` answer different questions
   * and will not agree, which is why both are rendered with the server's
   * own note rather than one being picked and called "the total".
   * `spend_total_usd` covers every call but cannot say which posting a cost
   * was for; `verdict_total_usd` can, and is blind to everything that
   * produced no verdict.
   */
  ledger?: {
    spend_total_usd: number
    verdict_total_usd: number
    note: string
    source?: string
    basis?: string
    timezone?: string
    window_days?: number
    totals?: LedgerRow
    by_purpose?: Array<LedgerRow & { purpose: string }>
    by_model?: Array<LedgerRow & { model: string }>
    by_day?: Array<LedgerRow & { day: string }>
  }
  /** The old verdict-log fields under one name (job-scripts #489);
   *  diagnostics, kept apart from the financial totals. */
  verdict_diagnostics?: Record<string, unknown>
  /** No zero-fill: a day without calls is a MISSING row, not a zero. */
  by_day: Array<{
    day: string
    cost_usd: number
    batched_cost_usd: number
    sync_cost_usd: number
    calls: number
    /** Carried when the rows come from the ledger (a count split). */
    batched_calls?: number
  }>
  waste: {
    failed_calls: number
    failed_cost_usd: number
    superseded_verdicts: number
    superseded_cost_usd: number
  }
  /** Contexts that must answer immediately and can never batch. */
  interactive_contexts: string[]
}

/**
 * GET /admin/spend/provider (job-scripts #486): what the provider itself
 * reports as billed for completed UTC days, apart from the ledger's
 * estimates. `total_usd` and `daily` are null or empty unless `status`
 * is available; any other status means billing data is UNAVAILABLE,
 * never zero. Money may arrive as a number or, if the API serialises
 * its Decimal as text, a string; the panel reads both.
 */
export interface ProviderCosts {
  provider: string
  basis: string
  status: 'available' | 'not_configured' | 'unavailable' | string
  reason:
    | null
    | 'NOT_CONFIGURED'
    | 'INVALID_WINDOW'
    | 'REQUEST_TIMEOUT'
    | 'REQUEST_FAILED'
    | 'INVALID_RESPONSE'
    | 'PAGINATION_LIMIT'
    | string
  scope: 'organization' | 'projects' | string
  project_ids: string[]
  window_basis: string
  /** Unix seconds; the end is today 00:00 UTC, exclusive. */
  start_time: number | null
  end_time: number | null
  fetched_at: string | null
  total_usd: number | string | null
  daily: Array<{
    start_time: number
    end_time: number
    total_usd: number | string | null
    items: Array<{
      amount_usd: number | string | null
      project_id: string | null
      line_item: string | null
    }>
  }>
}

export async function getProviderCosts(days = 30): Promise<ProviderCosts> {
  const r = await adminFetch<ProviderCosts>(
    'GET',
    `/admin/spend/provider?days=${days}`,
  )
  return {
    ...r,
    project_ids: toArray<string>(r?.project_ids),
    daily: toArray<ProviderCosts['daily'][number]>(r?.daily).map((d) => ({
      ...d,
      items: toArray(d?.items),
    })),
  }
}

/**
 * GET /admin/spend/balance (job-scripts #1387): each AI provider's
 * reported spend over completed UTC days and the money left. Money left
 * is never provider-reported (neither provider exposes a balance): every
 * headroom names its `derivation`, and one with `unavailable` set has no
 * amount, which is unknown, never zero. `spend` is null unless `status`
 * is available.
 */
export interface ProviderBalance {
  provider: 'openai' | 'anthropic' | string
  status: 'available' | 'not_configured' | 'unavailable' | string
  reason: string | null
  scope: 'organization' | 'projects' | string
  fetched_at: string
  spend: {
    yesterday_usd: number
    last_7_days_usd: number
    last_30_days_usd: number
    month_to_date_usd: number
    daily_rate_usd: number
    item_basis: 'model' | 'line_item' | string
    by_item: Array<{ item: string; amount_usd: number }>
    daily: Array<{ day: string; total_usd: number }>
  } | null
  /** OpenAI's hard spend limit as the provider reports it. */
  limit: {
    status: string
    reason: string | null
    threshold_usd: number | null
    interval: string | null
    enforcement: string | null
  } | null
  headrooms: Array<{
    basis: 'prepaid' | 'spend_limit' | string
    label: string | null
    derivation:
      | 'configured_prepaid_minus_reported_spend'
      | 'provider_limit_minus_reported_month_spend'
      | string
      | null
    amount_usd: number | null
    spent_usd: number | null
    granted_usd: number | null
    granted_on: string | null
    limit_usd: number | null
    runway_days: number | null
    ends_on: string | null
    unavailable: string | null
    alert: { severity: 'warning' | 'critical' | string; message: string } | null
  }>
}

export interface ProviderBalances {
  providers: ProviderBalance[]
  alert_usd: number
  alert_days: number
}

export async function getProviderBalances(): Promise<ProviderBalances> {
  const r = await adminFetch<ProviderBalances>('GET', '/admin/spend/balance')
  return {
    ...r,
    providers: toArray<ProviderBalance>(r?.providers).map((p) => ({
      ...p,
      headrooms: toArray(p?.headrooms),
      spend: p?.spend
        ? {
            ...p.spend,
            by_item: toArray(p.spend.by_item),
            daily: toArray(p.spend.daily),
          }
        : null,
    })),
  }
}

export async function getAdminSpend(days = 30): Promise<AdminSpend> {
  const r = await adminFetch<AdminSpend>('GET', `/admin/spend?days=${days}`)
  return {
    ...r,
    by_check_type: toArray(r?.by_check_type),
    by_purpose: r?.by_purpose ? toArray(r.by_purpose) : undefined,
    by_reach: r?.by_reach ? toArray(r.by_reach) : undefined,
    by_source_reach: r?.by_source_reach
      ? toArray(r.by_source_reach)
      : undefined,
    spend_cap: r?.spend_cap,
    ledger: r?.ledger,
    by_model: toArray(r?.by_model),
    by_day: toArray(r?.by_day),
    interactive_contexts: toArray(r?.interactive_contexts),
  }
}

/* ------------------------------------------------------- spend calls */

/** One priced (or unpriced) row of the call ledger, behind a purpose. */
export interface SpendCall {
  id: number
  created_at: string
  purpose: string | null
  model: string | null
  /** Null when the record did not say whose key paid. */
  key_source: string | null
  batched: boolean
  /** Provider requests this row books: a batch can be more than one. */
  requests: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  cached_tokens: number
  cache_write_tokens?: number | null
  /** Null is "nobody looked the rate up", not cheap. */
  cost_usd: number | null
  user_id: number | null
}

export interface SpendCalls {
  calls: SpendCall[]
  totals: {
    calls: number
    cost_usd: number
    unpriced_calls: number
    prompt_tokens: number
    completion_tokens: number
    cache_write_tokens?: number | null
    cache_write_unknown_calls?: number
  }
  window_days: number
  filters?: Record<string, string[]>
  filterable?: string[]
}

/**
 * GET /admin/spend/calls: the calls behind a purpose (or a model), so a
 * spend total can be opened rather than only read. `unpriced` is its own
 * cut because a null cost is not a cheap call.
 */
export async function listSpendCalls(p: {
  purpose?: string
  model?: string
  batched?: boolean
  unpriced?: boolean
  user?: string
  days?: number
  limit?: number
  offset?: number
}): Promise<SpendCalls> {
  const q = new URLSearchParams()
  if (p.purpose) q.set('purpose', p.purpose)
  if (p.model) q.set('model', p.model)
  if (p.batched !== undefined) q.set('batched', String(p.batched))
  if (p.unpriced !== undefined) q.set('unpriced', String(p.unpriced))
  if (p.user) q.set('user', p.user)
  if (p.days) q.set('days', String(p.days))
  q.set('limit', String(p.limit ?? 100))
  if (p.offset) q.set('offset', String(p.offset))
  const r = await adminFetch<Partial<SpendCalls>>(
    'GET',
    `/admin/spend/calls?${q}`,
  )
  const t = (r?.totals ?? {}) as Partial<SpendCalls['totals']>
  return {
    calls: toArray<SpendCall>(r?.calls),
    totals: {
      calls: num(t.calls),
      cost_usd: num(t.cost_usd),
      unpriced_calls: num(t.unpriced_calls),
      prompt_tokens: num(t.prompt_tokens),
      completion_tokens: num(t.completion_tokens),
    },
    window_days: num(r?.window_days),
    ...(r?.filters && typeof r.filters === 'object'
      ? { filters: r.filters }
      : {}),
    ...filterableEcho(r?.filterable),
  }
}
