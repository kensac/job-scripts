'use client'

import { Band, Hint, Metric, Panel, Signal } from '../../ui/kit'
import type { AdminSpend } from '../../lib/api'
import { fmtCost, fmtInt, fmtPct } from '../../lib/format'
import { CheckTypePanel, ModelPanel, PurposePanel } from './breakdowns'
import { ReachPanel } from './reach-panel'
import { ReasoningPanel } from './reasoning-panel'
import { ledgerDays, SpendChart } from './spend-chart'

/**
 * The spend story, built around its thesis: scheduled work paying the
 * synchronous rate is money on the table (the Batch API bills identical
 * calls at exactly half). Everything else - reasoning share, per-check
 * cost, models, waste - supports or nuances that headline.
 */
export function SpendView({ data }: { data: AdminSpend }) {
  const t = data.totals
  const b = data.batching
  // job-scripts #489 names the basis: the batch saving is a hypothesis
  // drawn from verdict metadata, shown as a diagnostic, never as a
  // verified saving.
  const hypothesis = typeof b.basis === 'string'
  // The recorded ledger, when the API serves its rows: counts are records
  // (a request or a whole batch aggregate), and unpriced or unknown-model
  // work sits beside every cost as "unknown", not zero.
  const ledger = data.ledger
  const ledgerRows = ledger?.totals
  const unknownLedgerCacheWrites = ledgerRows?.cache_write_unknown_calls
  const unknownVerdictCacheWrites = t.cache_write_unknown_calls
  // A window figure scaled to 30 days. It derives the batch saving's
  // "about" figure and the run-rate; everything else displays
  // server-priced values verbatim.
  const perMonth = (usd: number) =>
    data.window.days > 0 ? usd * (30 / data.window.days) : usd
  const monthly = perMonth(b.unrealized_savings_usd)
  const cacheRate = fmtPct(t.cached_tokens, t.prompt_tokens)

  return (
    <div className="space-y-4">
      {/* The thesis and the two other headline figures as one band, one
          fact per slot, the derivation behind each caption. Three panels
          each holding a number and a sentence left most of every row
          blank: text that does not occupy the full rows. */}
      <Band>
        {b.unrealized_savings_usd > 0 ? (
          <Metric
            label={
              hypothesis
                ? 'Batch saving hypothesis'
                : 'Paid above the batch rate'
            }
            value={fmtCost(b.unrealized_savings_usd)}
            danger={!hypothesis}
            caption={
              <Hint
                text={`${fmtInt(b.batchable_sync_calls)} batchable records cost ${fmtCost(b.sync_cost_usd)} of the window's ${fmtCost(t.cost_usd)}. ${hypothesis ? "A hypothesis drawn from verdict metadata (the provider's published batch discount applied to those records): a diagnostic, not a verified saving." : "The saving is the provider's published batch discount applied to those records, not a projection."}${data.interactive_contexts.length > 0 ? ` Interactive work (${data.interactive_contexts.join(', ')}) must answer immediately and is excluded.` : ''}`}
              >
                {hypothesis
                  ? `diagnostic, not a verified saving; about ${fmtCost(monthly)}/month if it held`
                  : `in ${data.window.days} days; batching would recover about ${fmtCost(monthly)}/month`}
              </Hint>
            }
          />
        ) : (
          <Metric
            label="Paid above the batch rate"
            value={fmtCost(0)}
            caption="everything batchable is batching"
          />
        )}
        {/* The cap existed only inside the check that enforced it, so
            the first anyone saw of it was work stopping. "How much room is
            left" is the question someone starting a backfill actually has.
            Scope and exclusions are the server's own words. */}
        {data.spend_cap?.enabled && (
          <Metric
            label="Spend cap headroom"
            value={fmtCost(data.spend_cap.headroom_usd ?? 0)}
            caption={
              <Hint
                text={`${fmtCost(data.spend_cap.spent_usd)} spent this week${data.spend_cap.reserved_usd ? ` and ${fmtCost(data.spend_cap.reserved_usd)} held by batches still running` : ''} against a ${fmtCost(data.spend_cap.cap_usd)} cap.${data.spend_cap.scope ? ` A cap on ${data.spend_cap.scope}, not on the bill.` : ''}${data.spend_cap.excludes ? ` It excludes ${data.spend_cap.excludes}.` : ''}`}
              >
                of this week&rsquo;s {fmtCost(data.spend_cap.cap_usd)}
              </Hint>
            }
          />
        )}
        {/* Every call, not only the ones that produced a verdict. The page
            read `by_check_type` alone for months, which comes from the
            URL-keyed verdict log and cannot see mail classification at all,
            the largest line here and more than everything else combined. */}
        {ledger && (
          <Metric
            label={ledgerRows ? 'Every record, estimated' : 'Every AI call'}
            value={fmtCost(ledger.spend_total_usd)}
            caption={
              <Hint
                text={`${ledger.note}. The check-type breakdown and the totals band are drawn from the verdict log, so they describe the smaller of the two; the purpose table is the whole bill.${ledgerRows ? ` ${fmtInt(ledgerRows.ledger_rows)} records (a request or a whole batch aggregate each); ${fmtInt(ledgerRows.unpriced_calls)} unpriced and ${fmtInt(ledgerRows.unknown_model_calls)} of an unknown model are cost unknown, not zero.` : ''}`}
              >
                {ledgerRows
                  ? `${fmtInt(ledgerRows.ledger_rows)} records · ${fmtInt(ledgerRows.unpriced_calls)} unpriced · ${fmtInt(ledgerRows.unknown_model_calls)} unknown model · verdict log ${fmtCost(ledger.verdict_total_usd)}`
                  : `${fmtCost(ledger.verdict_total_usd)} of it produced a posting verdict`}
              </Hint>
            }
          />
        )}
      </Band>
      {/* Derived from the window, one figure each, every one a ratio the
          raw totals do not state: the bill as a run-rate, what a thousand
          verdicts cost, how much of the work batched, how much of the input
          was cached, and how much of the money went where nobody can open
          the posting. */}
      <Band cols={6}>
        <Metric
          label="Monthly run-rate"
          value={fmtCost(perMonth(ledger?.spend_total_usd ?? t.cost_usd))}
          caption={`from ${fmtInt(data.window.days)} days of every call`}
        />
        {/* Per thousand: one verdict costs a few thousandths of a cent, which
            rounds to 0.00 per verdict. Unpriced verdicts have no cost to add,
            so they leave the denominator too. */}
        <Metric
          label="Cost per 1,000 verdicts"
          value={
            t.calls > t.unpriced_calls
              ? fmtCost((t.cost_usd / (t.calls - t.unpriced_calls)) * 1000)
              : ''
          }
          caption="priced posting verdicts"
        />
        <Metric
          label="Batched share"
          value={fmtPct(b.batched_calls, b.batched_calls + b.sync_calls)}
          caption="of records at the half rate"
        />
        <Metric
          label="Cache hit rate"
          value={cacheRate}
          caption="of input tokens served from cache"
        />
        <Metric
          label="Spent unreachably"
          value={
            data.by_reach
              ? fmtPct(
                  data.by_reach.find((r) => r.reach === 'unreachable')
                    ?.cost_usd ?? 0,
                  data.by_reach.reduce((s, r) => s + r.cost_usd, 0),
                )
              : ''
          }
          danger={Boolean(
            data.by_reach?.find((r) => r.reach === 'unreachable')?.cost_usd,
          )}
          caption="on postings no user can open"
        />
      </Band>
      {/* A deployment property this process cannot confirm from inside
          itself, so it reads as a possibility. Driven off the flag: the day
          the keys are split it stops being said. */}
      {data.spend_cap?.enabled &&
        data.spend_cap.shared_key_possible &&
        data.spend_cap.shared_key_note && (
          <Signal hedged>{data.spend_cap.shared_key_note}.</Signal>
        )}
      {unknownLedgerCacheWrites != null && unknownLedgerCacheWrites > 0 && (
        <Signal hedged>
          {fmtInt(unknownLedgerCacheWrites)} ledger records have no cache-write
          token count. Cache-write usage coverage is incomplete; historical
          premium-model costs may be understated.
        </Signal>
      )}
      {unknownVerdictCacheWrites != null && unknownVerdictCacheWrites > 0 && (
        <Signal hedged>
          {fmtInt(unknownVerdictCacheWrites)} verdict records have no
          cache-write token count. This is separate from the usage ledger
          coverage above; historical premium-model costs may be understated.
        </Signal>
      )}

      {/* Absent keys are an older API that was never asked, which is not a
          measurement of zero: the panel does not render at all. */}
      {data.by_reach && (
        <ReachPanel
          buckets={data.by_reach}
          sources={data.by_source_reach}
          days={data.window.days}
        />
      )}

      <PurposePanel data={data} />

      <ReasoningPanel totals={t} byCheckType={data.by_check_type} />

      <Panel>
        <h2 className="mb-2 text-sm text-[var(--x-ink)]">Cost per day</h2>
        <SpendChart
          days={ledger?.by_day ? ledgerDays(ledger.by_day) : data.by_day}
          basis={ledger?.by_day ? 'ledger' : 'verdict'}
        />
      </Panel>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <CheckTypePanel rows={data.by_check_type} />
        <ModelPanel data={data} />
      </div>

      <Band cols={6}>
        <Metric
          label="Verdict cost"
          value={fmtCost(t.cost_usd)}
          caption="posting work only"
        />
        <Metric label="Records" value={fmtInt(t.calls)} />
        <Metric
          label="Cache hit rate"
          value={cacheRate}
          caption="of input tokens"
        />
        <Metric
          label="Failed calls"
          value={fmtInt(data.waste.failed_calls)}
          caption={`${fmtCost(data.waste.failed_cost_usd)} spent on failures`}
          danger={data.waste.failed_calls > 0}
        />
        <Metric
          label="Superseded verdicts"
          value={fmtInt(data.waste.superseded_verdicts)}
          caption={`${fmtCost(data.waste.superseded_cost_usd)} re-spent`}
        />
        <Metric
          label="Batched calls"
          value={fmtInt(b.batched_calls)}
          caption={`vs ${fmtInt(b.sync_calls)} synchronous`}
        />
      </Band>
      {t.unpriced_calls > 0 && (
        <p className="text-xs text-[var(--x-warn)]">
          {fmtInt(t.unpriced_calls)} verdict records have no recorded cost.
          Usage or pricing evidence is incomplete, so the verdict subtotal
          excludes them. Ledger coverage is reported separately above.
        </p>
      )}
    </div>
  )
}
