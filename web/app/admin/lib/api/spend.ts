import type { Schema } from '@jobtracker/api-client'
import { adminApi, data } from './client'

export type SpendReach = Schema<'VerdictReachSpend'>['reach']

/** One row of the recorded ledger (job-scripts #489). A null
 *  `cache_write_tokens` means no grouped row has a known cache-write count;
 *  a non-null sum is the known subtotal even when other rows remain
 *  unknown. `cache_write_unknown_calls` are rows whose count is
 *  unavailable, not free. */
export type LedgerRow = Schema<'LedgerBucket'>

/**
 * Where this week's spend on the instance's keys sits against the weekly
 * dollar cap (`weekly_spend_cap_usd`), as a position rather than a total.
 * `scope` and `excludes` are FACTS about what the cap counts and are
 * rendered as such. `shared_key_possible` is a deployment property this
 * process cannot verify from inside itself, so it renders as a possibility
 * and its wording comes from `shared_key_note` rather than from copy here.
 */
export type SpendCap = Schema<'SpendCap'>

/**
 * GET /admin/spend: the cost story over a window. Money fields are
 * server-priced; display them verbatim and NEVER sum them client-side
 * (totals.cost_usd is the authority). `batching.unrealized_savings_usd`
 * is ALREADY the saving (half of what batchable sync calls cost), not a
 * number to halve again, and its `basis` says it is a hypothesis drawn
 * from verdict metadata, never a verified saving.
 *
 * - `by_purpose`: every AI call, grouped by the purpose that made it, from
 *   `api_usage`. The only place non-posting work appears: `by_check_type`
 *   comes from the verdict log, which is URL-keyed and blind to any call
 *   that is not about a posting. `models` is a COUNT of distinct models;
 *   `unpriced_calls` is cost UNKNOWN rather than zero.
 * - `by_reach`: whether the posting a call was about can be reached by any
 *   user. `reachable` is not "subscribed" (a sheet import or upload is
 *   reachable); `unreachable` is the number that should be zero;
 *   `no_posting` is work whose url has no `jobs` row at all, neither
 *   reachable nor waste, and never folded into `unreachable`. A bucket with
 *   no calls is absent and renders as zero.
 * - `by_source_reach`: one row per (source, reach), by `total_tokens`
 *   (cost is understated wherever a call is unpriced). `source` is `''`
 *   where reach is `no_posting`.
 * - `ledger`: the recorded estimates. Counts are RECORDS, never provider
 *   calls. `spend_total_usd` and `verdict_total_usd` answer different
 *   questions and will not agree, so both render with the server's `note`.
 * - `by_day`: no zero-fill; a day without calls is a MISSING row.
 * - `interactive_contexts`: contexts that must answer immediately and can
 *   never batch.
 */
export type AdminSpend = Schema<'Spend'>

export function getAdminSpend(days = 30): Promise<AdminSpend> {
  return data(
    adminApi().GET('/v1/admin/spend', { params: { query: { days } } }),
  )
}

/**
 * GET /admin/spend/provider (job-scripts #486): what the provider itself
 * reports as billed for completed UTC days, apart from the ledger's
 * estimates. `total_usd` and `daily` are null or empty unless `status` is
 * available; any other status means billing data is UNAVAILABLE, never
 * zero. `start_time` and `end_time` are Unix seconds; the end is today
 * 00:00 UTC, exclusive.
 */
export type ProviderCosts = Schema<'ProviderCosts'>

export function getProviderCosts(days = 30): Promise<ProviderCosts> {
  return data(
    adminApi().GET('/v1/admin/spend/provider', { params: { query: { days } } }),
  )
}

/**
 * One provider's reported spend and the money left. Every headroom names
 * its `derivation`, and one with `unavailable` set has no amount, which is
 * unknown, never zero. `spend` is null unless `status` is available.
 */
export type ProviderBalance = Schema<'ProviderBalance'>
export type ProviderBalances = Schema<'ProviderBalances'>

export function getProviderBalances(): Promise<ProviderBalances> {
  return data(adminApi().GET('/v1/admin/spend/balance'))
}

/** One priced (or unpriced) row of the call ledger, behind a purpose. */
export type SpendCall = Schema<'UsageCall'>

/**
 * GET /admin/spend/calls: the calls behind a purpose (or a model), so a
 * spend total can be opened rather than only read. `unpriced` is its own
 * cut because a null cost is not a cheap call.
 */
export type SpendCalls = Schema<'SpendCalls'>

export function listSpendCalls(p: {
  purpose?: string
  model?: string
  batched?: boolean
  unpriced?: boolean
  user?: string
  days?: number
  limit?: number
  offset?: number
}): Promise<SpendCalls> {
  return data(
    adminApi().GET('/v1/admin/spend/calls', {
      params: {
        query: {
          purpose: p.purpose || undefined,
          model: p.model || undefined,
          batched: p.batched,
          unpriced: p.unpriced,
          user: p.user || undefined,
          days: p.days || undefined,
          limit: p.limit ?? 100,
          offset: p.offset || undefined,
        },
      },
    }),
  )
}
