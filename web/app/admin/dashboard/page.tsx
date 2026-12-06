'use client'

import { useCallback, useEffect, useState } from 'react'
import { useAdminLive } from '../ui/live'
import {
  Band,
  BandSkeleton,
  LiveBadge,
  Metric,
  PageHeader,
  RefreshButton,
} from '../ui/kit'
import { fmtAgo, fmtCost, fmtInt } from '../lib/format'
import type { AdminOverview, AdminSourceCounts } from '../lib/api'
import { AttentionPanel } from './attention-panel'
import { SpendPanel } from './spend-panel'
import { WorkPanel } from './work-panel'
import { BASE_PATH } from '@/lib/base-path'

/** A count with its noun, singular or plural. */
function count(n: number, one: string, many: string): string {
  return `${fmtInt(n)} ${n === 1 ? one : many}`
}

/**
 * The console's home, for the one person who operates it: what needs them,
 * whether the fleet is keeping up, and where spend stands. Every figure is a
 * count from GET /admin/overview (plus pull state from the sources counts)
 * and links to the page that holds its detail; nothing here is all-time,
 * because an all-time total answers no question someone opening this page
 * has.
 */
export default function DashboardPage() {
  const [overview, setOverview] = useState<AdminOverview | null>(null)
  const [overviewFailed, setOverviewFailed] = useState(false)
  const [pulls, setPulls] = useState<AdminSourceCounts | null>(null)
  const [pullsFailed, setPullsFailed] = useState(false)
  const [loading, setLoading] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)
  const refresh = useCallback(() => setReloadKey((k) => k + 1), [])
  const { live } = useAdminLive(refresh, { debounceMs: 5000 })

  useEffect(() => {
    // A slow earlier response must not land over a newer one.
    let stale = false
    setLoading(true)
    fetch(`${BASE_PATH}/admin/api/overview`, { cache: 'no-store' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: AdminOverview) => {
        if (stale) return
        setOverview(d)
        setOverviewFailed(false)
      })
      .catch(() => {
        if (!stale) setOverviewFailed(true)
      })
      .finally(() => {
        if (!stale) setLoading(false)
      })
    return () => {
      stale = true
    }
  }, [reloadKey])

  // Pull state changes per pull, hours apart, so it is read on load and on
  // Refresh rather than on every live tick.
  const [pullsKey, setPullsKey] = useState(0)
  useEffect(() => {
    let stale = false
    fetch(`${BASE_PATH}/admin/api/admin-sources?only=counts`, {
      cache: 'no-store',
    })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: AdminSourceCounts) => {
        if (stale) return
        setPulls(d)
        setPullsFailed(false)
      })
      .catch(() => {
        if (!stale) setPullsFailed(true)
      })
    return () => {
      stale = true
    }
  }, [pullsKey])

  const fleet = overview?.fleet
  const kinds = overview?.kinds ?? []
  const waiting = kinds.reduce((n, k) => n + k.pending, 0)
  const oldestWait = kinds.reduce<number | null>(
    (m, k) =>
      k.oldest_pending_minutes !== null &&
      (m === null || k.oldest_pending_minutes > m)
        ? k.oldest_pending_minutes
        : m,
    null,
  )
  const failedRecent = kinds.reduce((n, k) => n + k.failed_recent, 0)
  const finishedRecent = kinds.reduce(
    (n, k) => n + k.done_recent + k.failed_recent,
    0,
  )
  const batches = overview?.batches
  const batchTrouble = batches
    ? batches.failed_recent + batches.expired_recent
    : 0
  const budget = overview?.spend.spend_cap
  const failingPulls = pulls?.failing.length ?? 0

  return (
    <div>
      <PageHeader
        title="Dashboard"
        description="What needs you, whether the fleet is keeping up, and where spend stands."
        actions={
          <>
            <LiveBadge live={live} />
            <RefreshButton
              onClick={() => {
                refresh()
                setPullsKey((k) => k + 1)
              }}
              loading={loading}
            />
          </>
        }
      />

      <AttentionPanel
        attention={overview?.attention ?? null}
        attentionFailed={overviewFailed && overview === null}
        reloadKey={reloadKey}
      />

      <div className="mt-4">
        {overview === null ? (
          overviewFailed ? null : (
            <BandSkeleton metrics={6} cols={6} caption />
          )
        ) : (
          <Band cols={6}>
            <Metric
              label="Workers"
              href="/admin/queue?tab=overview"
              value={`${fmtInt(fleet!.alive)} up`}
              danger={fleet!.alive === 0}
              caption={
                fleet!.alive === 0
                  ? 'No worker has a fresh heartbeat; nothing is running.'
                  : `${fmtInt(fleet!.busy)} busy${
                      fleet!.releases.length > 1
                        ? `, ${fmtInt(fleet!.releases.length)} releases: a roll is part way`
                        : ''
                    }`
              }
            />
            <Metric
              label="Waiting"
              href="/admin/queue?status=pending"
              value={fmtInt(waiting)}
              caption={
                oldestWait === null
                  ? 'Nothing is waiting for a worker.'
                  : `oldest has waited ${oldestWait < 60 ? `${oldestWait}m` : `${Math.floor(oldestWait / 60)}h ${oldestWait % 60}m`}`
              }
            />
            <Metric
              label={`Failed, ${overview.recent_hours}h`}
              href="/admin/queue?status=failed"
              value={fmtInt(failedRecent)}
              caption={`of ${fmtInt(finishedRecent)} tasks finished`}
            />
            <Metric
              label="Batches"
              href="/admin/queue?tab=batches"
              value={`${fmtInt(batches!.in_flight)} open`}
              danger={batchTrouble > 0}
              caption={
                batchTrouble > 0
                  ? `${fmtInt(batches!.failed_recent)} failed, ${fmtInt(batches!.expired_recent)} expired in ${overview.recent_hours}h`
                  : batches!.in_flight > 0
                    ? `${count(batches!.in_flight_requests, 'request', 'requests')}, oldest sent ${fmtAgo(batches!.oldest_in_flight_at)}`
                    : `${fmtInt(batches!.completed_recent)} completed in ${overview.recent_hours}h`
              }
            />
            <Metric
              label="Pulls"
              href="/admin/sources?tab=pulls"
              value={
                pulls
                  ? `${fmtInt(pulls.pulled_ok_24h)} / ${fmtInt(pulls.active)}`
                  : ''
              }
              danger={failingPulls > 0}
              caption={
                pullsFailed
                  ? 'Could not read pull state; this is a failed read, not zero.'
                  : pulls
                    ? failingPulls > 0
                      ? `active sources pulled in 24h; ${count(failingPulls, 'is', 'are')} failing`
                      : 'active sources pulled in 24h'
                    : undefined
              }
            />
            <Metric
              label="Spend, week"
              href="/admin/spend"
              value={budget ? fmtCost(budget.spent_usd) : ''}
              danger={
                !!budget?.enabled &&
                budget.spent_usd + (budget.reserved_usd ?? 0) >= budget.cap_usd
              }
              caption={
                budget?.enabled
                  ? budget.reserved_usd
                    ? `${fmtCost(budget.reserved_usd)} more held by running batches, of a ${fmtCost(budget.cap_usd)} weekly cap`
                    : `of a ${fmtCost(budget.cap_usd)} weekly cap`
                  : 'no weekly spend cap set'
              }
            />
          </Band>
        )}
      </div>

      <div className="mt-4 grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <WorkPanel overview={overview} failed={overviewFailed} />
        <SpendPanel spend={overview?.spend ?? null} failed={overviewFailed} />
      </div>
    </div>
  )
}
