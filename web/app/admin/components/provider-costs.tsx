'use client'

import { useEffect, useState } from 'react'
import {
  Band,
  BandSkeleton,
  EmptyText,
  Ledger,
  LedgerHead,
  Metric,
  Panel,
  PanelHead,
  Td,
  Th,
} from '../ui/kit'
import type { ProviderCosts } from '../lib/api'
import { fmtCost, fmtDateTime, fmtDayLocal, fmtInt } from '../lib/format'
import { BASE_PATH } from '@/lib/base-path'

/** A provider money field as a number, or null when it is not one: the
 *  API's Decimal may arrive as a JSON number or as text. (Lives here and
 *  not in lib/api, which is server-only and must not reach the client.) */
function usd(v: number | string | null | undefined): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  if (typeof v === 'string' && v.trim() !== '') {
    const n = Number(v)
    return Number.isFinite(n) ? n : null
  }
  return null
}

/**
 * The provider's own bill for the window (job-scripts #486): reported
 * USD for completed UTC days, scoped to the configured organization or
 * projects. Fetched on its own, apart from the ledger, so the provider's
 * latency or refusal never blocks the estimates below it, and shown
 * apart from them: nothing here is added to an estimate, and no per-user
 * amount is inferred from an organization's bill.
 *
 * A status other than available means the billing data is UNAVAILABLE
 * (no admin key, a timeout, a bad answer): the panel says so and shows no
 * number, because a zero here would read as "nothing was billed".
 */
export function ProviderCostsPanel({
  days,
  reloadKey,
}: {
  days: number
  reloadKey: number
}) {
  const [data, setData] = useState<ProviderCosts | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )

  useEffect(() => {
    let cancelled = false
    setState('loading')
    fetch(`${BASE_PATH}/admin/api/spend/provider?days=${days}`, {
      cache: 'no-store',
    })
      .then(async (r) => {
        if (cancelled) return null
        if (r.status === 404) {
          // An API predating the endpoint: the panel does not exist.
          setState('missing')
          return null
        }
        if (!r.ok) throw new Error(String(r.status))
        return r.json() as Promise<ProviderCosts>
      })
      .then((d) => {
        if (!d || cancelled) return
        setData(d)
        setState('ok')
      })
      .catch(() => {
        if (!cancelled) setState('error')
      })
    return () => {
      cancelled = true
    }
  }, [days, reloadKey])

  if (state === 'missing') return null

  const utcDay = (unix: number | null | undefined) =>
    typeof unix === 'number'
      ? new Date(unix * 1000).toISOString().slice(0, 10)
      : null
  // The window's end is exclusive (today 00:00 UTC): the last billed day
  // is the day before it.
  const lastDay = (unix: number | null | undefined) =>
    typeof unix === 'number' ? utcDay(unix - 86400) : null

  return (
    <Panel className="mb-4">
      <PanelHead
        title={`Provider billing${data ? ` (${data.provider})` : ''}`}
        actions={
          <span className="text-[11px] text-[var(--x-ash)]">
            reported by the provider, apart from the estimates below
          </span>
        }
      />
      {state === 'loading' && (
        <div className="mt-3">
          <BandSkeleton caption />
        </div>
      )}
      {state === 'error' && (
        <p className="mt-2 text-xs text-[var(--x-danger)]">
          Billing data unavailable: the request for it failed.
        </p>
      )}
      {state === 'ok' && data && data.status !== 'available' && (
        <p className="mt-2 text-xs text-[var(--x-slate)]">
          Billing data unavailable
          {data.reason === 'NOT_CONFIGURED'
            ? ': no provider admin key is configured for the API, so nothing was asked.'
            : data.reason === 'REQUEST_TIMEOUT'
              ? ': the provider did not answer in time.'
              : data.reason === 'PAGINATION_LIMIT'
                ? ': the provider answered with more pages than the API reads; narrow the window.'
                : data.reason
                  ? ` (${data.reason.toLowerCase().replace(/_/g, ' ')}).`
                  : '.'}{' '}
          This is not a zero: nothing is known about what was billed.
        </p>
      )}
      {state === 'ok' && data && data.status === 'available' && (
        <>
          <div className="mt-3">
            <Band>
              <Metric
                label="Billed"
                value={
                  usd(data.total_usd) !== null
                    ? fmtCost(usd(data.total_usd) ?? 0)
                    : 'unknown'
                }
                caption={`${fmtInt(data.daily.length)} completed UTC days`}
              />
              <Metric
                label="Scope"
                value={
                  data.scope === 'projects'
                    ? `${fmtInt(data.project_ids.length)} project${data.project_ids.length === 1 ? '' : 's'}`
                    : 'organization'
                }
                caption={
                  data.scope === 'projects' && data.project_ids.length > 0
                    ? data.project_ids.join(', ')
                    : 'every project on the key'
                }
              />
              <Metric
                label="Window"
                // Month and day, not ISO: at 390px a 24px "2026-10-02 to
                // 2026-10-31" broke after its hyphens, three lines with
                // each date cut in half. The no-break space keeps "Oct 31"
                // whole. The day ledger below keeps ISO.
                value={[utcDay(data.start_time), lastDay(data.end_time)]
                  .map((d) => (d ? fmtDayLocal(d).replace(' ', '\u00a0') : '?'))
                  .join(' to ')}
                caption="UTC days; today is excluded"
              />
              <Metric
                label="Fetched"
                value={fmtDateTime(data.fetched_at)}
                caption="completed days may be revised by the provider"
              />
            </Band>
          </div>
          {data.daily.length === 0 ? (
            <EmptyText>No billed days in this window.</EmptyText>
          ) : (
            <div className="mt-3">
              <Ledger minW={360}>
                <LedgerHead>
                  <Th>Day (UTC)</Th>
                  <Th right>Billed</Th>
                  <Th right>Line items</Th>
                </LedgerHead>
                <tbody>
                  {data.daily.map((d) => (
                    <tr key={d.start_time}>
                      <Td className="py-1.5 tabular-nums">
                        {utcDay(d.start_time)}
                      </Td>
                      <Td num className="py-1.5">
                        {usd(d.total_usd) !== null
                          ? fmtCost(usd(d.total_usd) ?? 0)
                          : 'unknown'}
                      </Td>
                      <Td num className="py-1.5">
                        {fmtInt(d.items.length)}
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </Ledger>
            </div>
          )}
        </>
      )}
    </Panel>
  )
}
