'use client'

import { useEffect, useState } from 'react'
import {
  BandSkeleton,
  LoadState,
  Menu,
  PageHeader,
  RefreshButton,
  Skeleton,
} from '../ui/kit'
import { SpendView } from '../components/spend-view'
import { ProviderBalancesPanel } from '../components/provider-balances'
import { ProviderCostsPanel } from '../components/provider-costs'
import { ReviewGateReport } from '../components/review-gate-report'
import type { AdminSpend } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * The AI spend page the maintainer asked for: the weeds, led by the thesis.
 * All money is server-priced. The one derived figure is the monthly
 * scaling of the batch saving (named at its call site in spend-view);
 * nothing else computes a dollar.
 */
export default function SpendPage() {
  const [days, setDays] = useState(30)
  const [data, setData] = useState<AdminSpend | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    // Window flips race; a slow earlier response must not land over the
    // window the control now shows.
    let cancelled = false
    setState('loading')
    fetch(`${BASE_PATH}/admin/api/spend?days=${days}`, { cache: 'no-store' })
      .then(async (r) => {
        if (cancelled) return null
        if (r.status === 404) {
          setState('missing')
          return null
        }
        if (!r.ok) throw new Error(String(r.status))
        return r.json() as Promise<AdminSpend>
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

  return (
    <div>
      <PageHeader
        title="AI spend"
        description="Where the AI money actually goes, and the two levers that move it: batching and reasoning effort."
        actions={
          <>
            <Menu
              required
              value={String(days)}
              onChange={(v) => setDays(Number(v ?? '30'))}
              placeholder="30 days"
              label="Window"
              options={[
                { value: '7', label: '7 days' },
                { value: '30', label: '30 days' },
                { value: '90', label: '90 days' },
              ]}
            />
            <RefreshButton
              onClick={() => setReloadKey((k) => k + 1)}
              loading={state === 'loading'}
            />
          </>
        }
      />
      {/* The provider's own bill, fetched apart from the ledger: it has
          its own loading, unavailable and loaded states, so a slow or
          refused provider never holds the ledger below, and its figures
          are never added to the estimates. */}
      {/* Each provider's spend and money left, independent of the window:
          month to date and runway are fixed spans. */}
      <ProviderBalancesPanel reloadKey={reloadKey} />
      <ProviderCostsPanel days={days} reloadKey={reloadKey} />
      <ReviewGateReport days={days} revision={reloadKey} />
      {state === 'loading' && (
        // SpendView's two bands (up to three headline metrics, then five
        // ratios, all captioned), then the tables.
        <div className="space-y-4">
          <BandSkeleton metrics={3} caption />
          <BandSkeleton metrics={5} cols={6} caption />
          <Skeleton className="h-48 w-full rounded-lg" />
        </div>
      )}
      {state === 'missing' && <LoadState state="missing" noun="spend data" />}
      {state === 'error' && <LoadState state="error" noun="spend data" />}
      {state === 'ok' && data && <SpendView data={data} />}
    </div>
  )
}
