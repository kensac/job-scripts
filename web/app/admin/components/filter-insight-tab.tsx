'use client'

import { useCallback, useEffect, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import {
  BandSkeleton,
  LoadState,
  Menu,
  RefreshButton,
  Signal,
  Skeleton,
} from '../ui/kit'
import { FilterInsightView } from './filter-insight-view'
import { UserFilter } from '../ui/users'
import { fmtInt } from '../lib/format'
import type { AdminSpend, FilterInsights } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * What the filters actually did, beside the filters themselves.
 *
 * Kanishk: "why are filter presets and insights not one page?" A filter and
 * what it rejected are one subject, and reading them meant visiting two
 * places. This is the second half, owning its own window and drawer state so
 * the presets ledger next door keeps its own.
 */
export function FilterInsightTab() {
  const [days, setDays] = useState(30)
  const [data, setData] = useState<FilterInsights | null>(null)
  const [spend, setSpend] = useState<AdminSpend | null>(null)
  const [spendFailed, setSpendFailed] = useState(false)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [reloadKey, setReloadKey] = useState(0)
  // User scoping (job-scripts #362): one account's filters and what they
  // rejected. Rendered by presence of "user" in the envelope's filterable.
  const [user, setUser] = useState<string[]>([])
  const [filterable, setFilterable] = useState<string[] | null>(null)

  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const selected = searchParams.get('hash')
  // Drawer state lives in the URL so a misfiring filter can be linked to
  // someone directly, and so browser back closes it.
  const onSelect = useCallback(
    (hash: string | null) => {
      const p = new URLSearchParams(searchParams.toString())
      p.set('tab', 'insight')
      if (hash === null) p.delete('hash')
      else p.set('hash', hash)
      router.push(`${pathname}?${p.toString()}`, { scroll: false })
    },
    [router, pathname, searchParams],
  )

  useEffect(() => {
    // Window flips race; a slow earlier response must not land over the
    // window the control now shows.
    let cancelled = false
    setState('loading')
    fetch(
      `${BASE_PATH}/admin/api/filter-insight?days=${days}${user.length > 0 ? `&user=${encodeURIComponent(user.join(','))}` : ''}`,
      { cache: 'no-store' },
    )
      .then(async (r) => {
        if (cancelled) return null
        if (r.status === 404) {
          setState('missing')
          return null
        }
        if (!r.ok) throw new Error(String(r.status))
        return r.json() as Promise<FilterInsights>
      })
      .then((d) => {
        if (!d || cancelled) return
        if (Array.isArray(d.filterable)) setFilterable(d.filterable)
        setData(d)
        setState('ok')
      })
      .catch(() => {
        if (!cancelled) setState('error')
      })
    return () => {
      cancelled = true
    }
  }, [days, user, reloadKey])

  // The batching share is a cost fact about the filters this page is about,
  // and it is already served: by_purpose carries calls and batched_calls.
  // Computing it here rather than quoting a measured figure means it cannot
  // go stale the way a number written into copy would.
  useEffect(() => {
    let cancelled = false
    fetch(`${BASE_PATH}/admin/api/spend?days=${days}`, { cache: 'no-store' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: AdminSpend) => {
        if (cancelled) return
        setSpend(d)
        setSpendFailed(false)
      })
      // A silent null rendered a failed read as "no filter calls in
      // this window"; the batching note now says the read failed.
      .catch(() => {
        if (cancelled) return
        setSpend(null)
        setSpendFailed(true)
      })
    return () => {
      cancelled = true
    }
  }, [days, reloadKey])

  const filterSpend = spend?.by_purpose?.find((p) => p.purpose === 'filter')

  return (
    <div>
      <div className="mb-3 flex items-center gap-2">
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
        <UserFilter filterable={filterable} values={user} onChange={setUser} />
        <div className="ml-auto">
          <RefreshButton
            onClick={() => setReloadKey((k) => k + 1)}
            loading={state === 'loading'}
          />
        </div>
      </div>

      {spendFailed && (
        <p className="mb-4 text-xs text-[var(--x-danger)]">
          Could not read the spend report, so the batching note is missing
          rather than zero.
        </p>
      )}
      {filterSpend && filterSpend.calls > 0 && (
        <div className="mb-4">
          {/* Two counts, deliberately not a ratio. Batching requires three
              conditions at once, so the call total contains work that was
              never ELIGIBLE to batch, and dividing would report all of it as
              a missed saving. The spend page avoids the same trap by
              measuring against batchable_sync_calls; by_purpose carries no
              eligible denominator, so the honest form is the counts with the
              conditions stated. */}
          <Signal>
            {fmtInt(filterSpend.calls)} filter calls in this window,{' '}
            {fmtInt(filterSpend.batched_calls)} of them at the batch rate.
          </Signal>
          <Signal hedged>
            The difference is not a missed saving. A filter run batches only
            when the run is scheduled rather than interactive, the key is the
            owner&rsquo;s rather than the user&rsquo;s, and the provider is one
            this app batches with (OpenAI, Anthropic or Gemini), and nothing
            here says how many calls met the first two. xAI and DeepSeek calls
            are never batched here, DeepSeek having no batch endpoint and xAI no
            connected collector, so those calls were never candidates rather
            than candidates that paid full price.
          </Signal>
        </div>
      )}

      {state === 'loading' && (
        <div className="space-y-4">
          <BandSkeleton caption />
          <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
            <Skeleton className="h-72 w-full rounded-lg" />
            <Skeleton className="h-96 w-full rounded-lg" />
          </div>
        </div>
      )}
      {state === 'missing' && (
        <LoadState state="missing" noun="rejection reasons" />
      )}
      {state === 'error' && (
        <LoadState state="error" noun="rejection reasons" />
      )}
      {state === 'ok' && data && (
        <FilterInsightView
          data={data}
          selected={selected}
          onSelect={onSelect}
        />
      )}
    </div>
  )
}
