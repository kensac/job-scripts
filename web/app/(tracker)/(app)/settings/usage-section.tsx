'use client'

import { useCallback, useEffect, useState } from 'react'
import {
  Btn,
  Ledger,
  LedgerHead,
  Notice,
  Panel,
  PanelHead,
  Skeleton,
  sortRows,
  Td,
  Th,
  Tr,
  type SortState,
} from '@/app/admin/ui/kit'
import { fmtCost, fmtDate, fmtInt, humanize } from '@/app/admin/lib/format'
import { getUsage } from '@/lib/jobs/tracker/client'
import type { UsageInfo } from '@/lib/jobs/tracker/types'

/** The account's usage read, with the retry its failure offers. */
export function useUsage() {
  const [usage, setUsage] = useState<UsageInfo | null>(null)
  // Swallowing this left the page in its loading shape forever, which
  // reads as spend still being fetched rather than spend we failed to fetch.
  const [failed, setFailed] = useState(false)
  const load = useCallback(() => {
    setFailed(false)
    getUsage()
      .then(setUsage)
      .catch(() => setFailed(true))
  }, [])
  useEffect(load, [load])
  return { usage, failed, retry: load }
}

/**
 * The limits that apply to this account: the weekly allowance on the
 * shared key, how many filters may run, how long postings stay. Sits
 * under the key that decides the first of them.
 */
export function UsageLimits({
  usage,
  failed,
  retry,
}: ReturnType<typeof useUsage>) {
  const budget = usage?.weekly_token_budget ?? 0
  return (
    // The target of /job-tracker/usage, which redirects here.
    <Panel>
      <div id="usage" className="scroll-mt-4" />
      <PanelHead title="Limits" />
      {failed && (
        <Notice
          tone="danger"
          className="mt-3"
          actions={
            <Btn variant="outline" onClick={retry}>
              Try again
            </Btn>
          }
        >
          Could not load your usage.
        </Notice>
      )}
      {!failed && usage === null && (
        <div className="mt-3 space-y-2">
          <Skeleton className="h-3.5 w-full" />
          <Skeleton className="h-3.5 w-4/5" />
          <Skeleton className="h-3.5 w-3/5" />
        </div>
      )}
      {usage && (
        <ul className="mt-2 space-y-1.5 text-sm text-[var(--x-slate)]">
          {usage.key_source === 'owner' && (
            <li>
              {budget > 0
                ? `${fmtInt(budget)} tokens a week on the shared key, counted over the last seven days. When they run out AI filtering pauses until older usage ages out; your own key has no limit.`
                : 'No weekly limit on the shared key.'}
            </li>
          )}
          {usage.key_source === 'byo' && (
            <li>No weekly limit: your own key pays your provider directly.</li>
          )}
          {usage.key_source === null && (
            <li>
              No AI key is active for your account, so AI filtering is off.
            </li>
          )}
          {usage.limits && (
            <>
              <li>
                {usage.limits.enabled_filters === 1
                  ? 'One filter enabled at a time; fold several conditions into one prompt.'
                  : `${fmtInt(usage.limits.enabled_filters)} filters enabled at a time.`}
              </li>
              <li>
                {usage.limits.max_age_days === null
                  ? 'Postings of any age stay on your board.'
                  : `Postings stay on your board for ${fmtInt(usage.limits.max_age_days)} days; older ones drop off.`}
              </li>
            </>
          )}
        </ul>
      )}
    </Panel>
  )
}

/**
 * What the AI has cost: all time by purpose and model, and the last 30
 * days by day. Renders nothing until there is spend to show; a failed
 * read is said once, in Limits.
 */
export function UsageSpend({ usage }: { usage: UsageInfo | null }) {
  // Tables sort; cost-first is only the default reading order.
  const [purposeSort, setPurposeSort] = useState<SortState | null>(null)
  const unknownCacheWrites =
    usage?.spend_by_purpose.reduce(
      (sum, row) => sum + (row.cache_write_unknown_calls ?? 0),
      0,
    ) ?? 0
  if (
    !usage ||
    (usage.spend_by_purpose.length === 0 && usage.spend_by_day.length === 0)
  ) {
    return null
  }
  return (
    <section aria-label="Spend" className="mt-4 space-y-4">
      {usage.spend_by_purpose.length > 0 && (
        <Panel flush>
          <PanelHead
            flush
            title="Where it goes"
            description="All-time, by what the AI was doing and which model did it."
          />
          <Ledger minW={560}>
            <LedgerHead>
              <Th sortKey="purpose" sort={purposeSort} onSort={setPurposeSort}>
                Purpose
              </Th>
              <Th sortKey="model" sort={purposeSort} onSort={setPurposeSort}>
                Model
              </Th>
              <Th
                right
                sortKey="calls"
                sort={purposeSort}
                onSort={setPurposeSort}
                defaultDir="desc"
              >
                Calls
              </Th>
              <Th
                right
                sortKey="tokens"
                sort={purposeSort}
                onSort={setPurposeSort}
                defaultDir="desc"
              >
                Tokens
              </Th>
              <Th right>Cache write</Th>
              <Th
                right
                sortKey="cost_usd"
                sort={purposeSort}
                onSort={setPurposeSort}
                defaultDir="desc"
              >
                Cost
              </Th>
            </LedgerHead>
            <tbody>
              {sortRows(
                usage.spend_by_purpose,
                purposeSort,
                (r, key) =>
                  r[
                    key as 'purpose' | 'model' | 'calls' | 'tokens' | 'cost_usd'
                  ],
              ).map((r, i) => (
                <Tr key={i}>
                  <Td>{humanize(r.purpose ?? 'other')}</Td>
                  <Td muted mono>
                    {r.model ?? ''}
                  </Td>
                  <Td num>{fmtInt(r.calls)}</Td>
                  <Td num>{fmtInt(r.tokens)}</Td>
                  <Td num>
                    {r.cache_write_tokens == null ? (
                      <span className="text-[var(--x-warn)]">
                        {r.cache_write_unknown_calls != null
                          ? `${fmtInt(r.cache_write_unknown_calls)} unknown`
                          : 'not reported'}
                      </span>
                    ) : (
                      <>
                        {fmtInt(r.cache_write_tokens)} tokens
                        {(r.cache_write_unknown_calls ?? 0) > 0 && (
                          <span className="block text-[11px] text-[var(--x-warn)]">
                            {fmtInt(r.cache_write_unknown_calls ?? 0)} records
                            unknown
                          </span>
                        )}
                      </>
                    )}
                  </Td>
                  <Td num>{fmtCost(r.cost_usd)}</Td>
                </Tr>
              ))}
            </tbody>
          </Ledger>
          {usage.spend_by_purpose.some((r) => (r.unpriced_calls ?? 0) > 0) && (
            <p className="px-4 py-2 text-xs text-[var(--x-ash)]">
              {fmtInt(
                usage.spend_by_purpose.reduce(
                  (a, r) => a + (r.unpriced_calls ?? 0),
                  0,
                ),
              )}{' '}
              calls ran on models with no published price, so their cost is
              unknown (not zero) and excluded from the totals above.
            </p>
          )}
          {unknownCacheWrites > 0 && (
            <p className="px-4 py-2 text-xs text-[var(--x-warn)]">
              {fmtInt(unknownCacheWrites)} records have no cache-write token
              count. Cache-write usage coverage is incomplete; historical
              premium-model costs may be understated.
            </p>
          )}
        </Panel>
      )}

      {usage.spend_by_day.length > 0 && (
        <Panel flush>
          <PanelHead
            flush
            title="Last 30 days"
            description="Daily AI spend on your account, newest first."
          />
          <Ledger minW={560}>
            <LedgerHead>
              <Th>Day</Th>
              <Th>Key</Th>
              <Th right>Calls</Th>
              <Th right>Tokens</Th>
              <Th right>Cost</Th>
            </LedgerHead>
            <tbody>
              {[...usage.spend_by_day]
                .sort((a, b) => (a.day < b.day ? 1 : -1))
                .map((r, i) => (
                  <Tr key={i}>
                    <Td nowrap muted className="tabular-nums">
                      {fmtDate(r.day)}
                    </Td>
                    <Td muted>
                      {/* A null key_source is an absence: printing
                          "your key" for it asserted the user paid for
                          spend nobody attributed. */}
                      {r.key_source === 'owner'
                        ? 'shared key'
                        : r.key_source === 'byo'
                          ? 'your key'
                          : 'unattributed'}
                    </Td>
                    <Td num>{fmtInt(r.calls)}</Td>
                    <Td num>{fmtInt(r.tokens)}</Td>
                    <Td num>{fmtCost(r.cost_usd)}</Td>
                  </Tr>
                ))}
            </tbody>
          </Ledger>
        </Panel>
      )}
    </section>
  )
}
