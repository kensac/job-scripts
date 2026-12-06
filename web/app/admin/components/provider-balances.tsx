'use client'

import { useEffect, useState } from 'react'
import {
  Band,
  BandSkeleton,
  Ledger,
  LedgerHead,
  Metric,
  Notice,
  Panel,
  PanelHead,
  SubLine,
  Td,
  Th,
} from '../ui/kit'
import type { ProviderBalance, ProviderBalances } from '../lib/api'
import { fmtCost, fmtDateTime, fmtDayLocal, humanize } from '../lib/format'
import { BASE_PATH } from '@/lib/base-path'

const PROVIDER_NAMES: Record<string, string> = {
  openai: 'OpenAI',
  anthropic: 'Anthropic',
}

const DERIVATIONS: Record<string, (h: Headroom) => string> = {
  configured_prepaid_minus_reported_spend: (h) =>
    `Derived: ${fmtCost(h.granted_usd)} entered by an admin on the config page, granted ${day(h.granted_on)}, minus ${fmtCost(h.spent_usd)} provider-reported since.`,
  provider_limit_minus_reported_month_spend: (h) =>
    `Derived: the provider's ${fmtCost(h.limit_usd)} monthly hard limit minus ${fmtCost(h.spent_usd)} provider-reported this UTC month.`,
}

const UNKNOWN: Record<string, string> = {
  GRANT_OUTSIDE_WINDOW:
    'unknown: the grant day is older than the year the provider reads back',
  COSTS_PROJECT_SCOPED:
    'unknown: costs are scoped to projects and the limit is the organization’s',
}

type Headroom = ProviderBalance['headrooms'][number]

function day(iso: string | null | undefined): string {
  return iso ? fmtDayLocal(iso) : '?'
}

function money(v: number | null | undefined): string {
  return typeof v === 'number' && Number.isFinite(v) ? fmtCost(v) : 'unknown'
}

function HeadroomMetric({ h }: { h: Headroom }) {
  const title = h.basis === 'prepaid' ? 'Prepaid credit left' : 'Limit headroom'
  if (h.unavailable) {
    return (
      <Metric
        label={`${title} (derived)`}
        value="unknown"
        caption={UNKNOWN[h.unavailable] ?? humanize(h.unavailable)}
      />
    )
  }
  const runway =
    h.runway_days == null
      ? 'no spend in the last 7 days'
      : `${h.runway_days.toFixed(1)} days at the last 7 days' rate`
  const ends = h.ends_on
    ? h.basis === 'prepaid'
      ? `; expires ${day(h.ends_on)} (as entered)`
      : `; resets ${day(h.ends_on)}`
    : ''
  return (
    <Metric
      label={`${title} (derived)`}
      value={money(h.amount_usd)}
      danger={h.alert?.severity === 'critical'}
      caption={
        <>
          <SubLine>
            {runway}
            {ends}
          </SubLine>
          <SubLine>
            {(h.derivation && DERIVATIONS[h.derivation]?.(h)) ??
              `Derived: ${humanize(h.derivation)}.`}
          </SubLine>
        </>
      }
    />
  )
}

function ProviderCard({ p }: { p: ProviderBalance }) {
  const name = PROVIDER_NAMES[p.provider] ?? p.provider
  const spend = p.spend
  return (
    <section className="min-w-0 rounded border border-[var(--x-hair)] p-3">
      <h3 className="text-sm font-medium text-[var(--x-ink)]">{name}</h3>
      <SubLine>
        fetched {fmtDateTime(p.fetched_at)}
        {p.scope === 'projects' ? '; costs scoped to configured projects' : ''}
      </SubLine>
      {p.headrooms.map(
        (h) =>
          h.alert && (
            <Notice
              key={h.basis}
              tone={h.alert.severity === 'critical' ? 'danger' : 'warn'}
              className="mt-2"
            >
              {h.alert.message}
            </Notice>
          ),
      )}
      {p.status !== 'available' || !spend ? (
        <p className="mt-2 text-xs text-[var(--x-slate)]">
          Spend unavailable
          {p.reason === 'NOT_CONFIGURED'
            ? `: no ${name} admin key is configured for the API, so nothing was asked.`
            : p.reason
              ? ` (${humanize(p.reason).toLowerCase()}).`
              : '.'}{' '}
          This is not a zero: nothing is known about what was spent or what is
          left.
        </p>
      ) : (
        <>
          <div className="mt-3">
            <Band>
              <Metric
                label="Yesterday"
                value={fmtCost(spend.yesterday_usd)}
                caption="UTC; today is excluded"
              />
              <Metric
                label="Last 7 days"
                value={fmtCost(spend.last_7_days_usd)}
                caption={`${fmtCost(spend.daily_rate_usd)} a day`}
              />
              <Metric
                label="Last 30 days"
                value={fmtCost(spend.last_30_days_usd)}
                caption="completed UTC days"
              />
              <Metric
                label="Month to date"
                value={fmtCost(spend.month_to_date_usd)}
                caption="completed UTC days this month"
              />
            </Band>
          </div>
          <div className="mt-3">
            <Band>
              {p.headrooms.map((h) => (
                <HeadroomMetric key={h.basis} h={h} />
              ))}
              {p.limit && (
                <Metric
                  label="Hard limit (reported)"
                  value={
                    p.limit.status !== 'available'
                      ? 'unknown'
                      : p.limit.threshold_usd
                        ? `${fmtCost(p.limit.threshold_usd)} / ${p.limit.interval ?? '?'}`
                        : 'none set'
                  }
                  caption={
                    p.limit.status === 'available'
                      ? `provider says: ${p.limit.enforcement ?? '?'}`
                      : `could not be read (${humanize(p.limit.reason).toLowerCase()})`
                  }
                />
              )}
            </Band>
            {p.headrooms.length === 0 && (
              <SubLine className="mt-2">
                No balance shown: {name} reports none. Enter the prepaid grant
                in provider_prepaid_credits on the config page to derive one.
              </SubLine>
            )}
          </div>
          {spend.by_item.length > 0 && (
            <div className="mt-3">
              <Ledger minW={320}>
                <LedgerHead>
                  <Th>
                    {spend.item_basis === 'model' ? 'Model' : 'Line item'}
                  </Th>
                  <Th right>Last 30 days</Th>
                </LedgerHead>
                <tbody>
                  {spend.by_item.map((i) => (
                    <tr key={i.item}>
                      <Td className="py-1.5">{i.item}</Td>
                      <Td num className="py-1.5">
                        {fmtCost(i.amount_usd)}
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </Ledger>
            </div>
          )}
        </>
      )}
    </section>
  )
}

/** The loaded view, apart from its fetch so it is tested on a fixture. */
export function ProviderBalancesView({ data }: { data: ProviderBalances }) {
  return (
    <div className="mt-3 grid gap-3 lg:grid-cols-2">
      {data.providers.map((p) => (
        <ProviderCard key={p.provider} p={p} />
      ))}
    </div>
  )
}

/**
 * Each AI provider's own reported spend and the money left (job-scripts
 * #1387). Money left is never read from a provider, because neither
 * reports a balance: every figure is labelled derived and says from
 * what. A provider that could not be read says so and shows no number.
 */
export function ProviderBalancesPanel({ reloadKey }: { reloadKey: number }) {
  const [data, setData] = useState<ProviderBalances | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )

  useEffect(() => {
    let cancelled = false
    setState('loading')
    fetch(`${BASE_PATH}/admin/api/spend/balance`, { cache: 'no-store' })
      .then(async (r) => {
        if (cancelled) return null
        if (r.status === 404) {
          setState('missing')
          return null
        }
        if (!r.ok) throw new Error(String(r.status))
        return r.json() as Promise<ProviderBalances>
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
  }, [reloadKey])

  if (state === 'missing') return null

  return (
    <Panel className="mb-4">
      <PanelHead
        title="Provider balances"
        actions={
          <span className="text-[11px] text-[var(--x-ash)]">
            {data
              ? `alerts at ${fmtCost(data.alert_usd)} or ${data.alert_days} days of runway`
              : 'reported by each provider'}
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
          Balances unavailable: the request for them failed.
        </p>
      )}
      {state === 'ok' && data && <ProviderBalancesView data={data} />}
    </Panel>
  )
}
