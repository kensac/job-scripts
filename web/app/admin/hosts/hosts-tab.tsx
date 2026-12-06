'use client'

import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import {
  Band,
  BandSkeleton,
  Btn,
  EmptyText,
  Input,
  Ledger,
  LedgerHead,
  LoadState,
  Metric,
  SubLine,
  TableSkeleton,
  Tag,
  Td,
  Th,
} from '../ui/kit'
import { useAdminLive } from '../ui/live'
import { errorMessage, fmtDateTime, fmtInt } from '../lib/format'
import type { HostBudget, HostBudgets, HostDeferred } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * The pace the fleet keeps against each board host, per egress address,
 * as it has learned it from refusals (job-scripts #384). The one question
 * this tab answers at a glance: which host is refusing which address, and
 * is the fleet already backing off. Per host: the floor from config
 * (ingest_host_pace_seconds, editable; the whole map is written with the
 * one host changed, and a host with no entry is unpaced), the pulls
 * deferred and the soonest slot, then one row per address with the
 * learned gap, the counts and whether its slot is open now. Rendered in
 * the API's order (refused desc), which is the order of concern.
 */

type Verdict =
  | 'blocked'
  | 'refusing'
  | 'backing off'
  | 'paused'
  | 'fine'
  | 'unpaced'
  | 'no traffic'

interface HostGroup {
  host: string
  rows: HostBudget[]
  floor: number | null
  deferred: HostDeferred | null
  verdict: Verdict
}

function fmtSeconds(s: number): string {
  if (s >= 3600) return `${(s / 3600).toFixed(1)} h`
  if (s >= 60) return `${(s / 60).toFixed(s % 60 === 0 ? 0 : 1)} min`
  return `${fmtInt(Math.round(s))} s`
}

function fmtClock(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const sameDay = d.toDateString() === new Date().toDateString()
  return sameDay
    ? d.toLocaleTimeString(undefined, {
        hour: 'numeric',
        minute: '2-digit',
        second: '2-digit',
      })
    : fmtDateTime(iso)
}

function verdictOf(rows: HostBudget[], floor: number | null): Verdict {
  if (rows.length === 0) return 'no traffic'
  // Blocked is the strongest signal on the page: refused three or more
  // times with nothing ever accepted, probing once every fifteen minutes.
  if (rows.some((r) => r.blocked === true)) return 'blocked'
  const refusing = rows.some((r) => r.refused > 0 && r.closed)
  if (refusing) return 'refusing'
  const above = rows.some((r) => floor !== null && r.pace_seconds > floor)
  if (above || rows.some((r) => r.refused > 0 && r.pace_seconds > 0))
    return 'backing off'
  if (rows.some((r) => r.closed)) return 'paused'
  if (floor === null && rows.every((r) => r.pace_seconds === 0))
    return 'unpaced'
  return 'fine'
}

function verdictTone(v: Verdict): 'danger' | 'warn' | 'quiet' {
  switch (v) {
    case 'blocked':
    case 'refusing':
      return 'danger'
    case 'backing off':
      return 'warn'
    // 'paused' (slots closed, waiting for their next allowed time) is
    // normal pacing, not a health warning, so it falls through to the
    // neutral default rather than borrowing warn's amber.
    default:
      return 'quiet'
  }
}

export function HostsTab() {
  const [data, setData] = useState<HostBudgets | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [floors, setFloors] = useState<Record<string, number> | null>(null)
  const [floorsServed, setFloorsServed] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)
  // The floor being edited: host and draft text.
  const [editing, setEditing] = useState<{
    host: string
    draft: string
  } | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let cancelled = false
    fetch(`${BASE_PATH}/admin/api/host-budgets`, { cache: 'no-store' })
      .then((r) => {
        if (cancelled) return null
        if (r.status === 404) {
          setState('missing')
          return null
        }
        if (!r.ok) throw new Error(String(r.status))
        return r.json()
      })
      .then((d: HostBudgets | null) => {
        if (!d || cancelled) return
        setData({
          budgets: Array.isArray(d.budgets) ? d.budgets : [],
          ...(Array.isArray(d.deferred) ? { deferred: d.deferred } : {}),
        })
        setState('ok')
      })
      .catch(() => {
        if (!cancelled) setState('error')
      })
    return () => {
      cancelled = true
    }
  }, [reloadKey])

  useEffect(() => {
    let cancelled = false
    fetch(`${BASE_PATH}/admin/api/config`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d: { config?: Record<string, unknown> } | null) => {
        if (cancelled) return
        const raw = d?.config?.ingest_host_pace_seconds
        if (raw && typeof raw === 'object') {
          const map: Record<string, number> = {}
          for (const [h, v] of Object.entries(raw as Record<string, unknown>))
            if (typeof v === 'number') map[h.toLowerCase()] = v
          setFloors(map)
          setFloorsServed(true)
        } else {
          setFloors({})
          // The key is absent: an editor must not render against an API
          // that would drop the write.
          setFloorsServed(false)
        }
      })
      .catch(() => {
        if (!cancelled) setFloors({})
      })
    return () => {
      cancelled = true
    }
  }, [reloadKey])

  // Pulls stream in; a refusal changes a row. Re-read, debounced, rather
  // than poll.
  const { live } = useAdminLive(() => setReloadKey((k) => k + 1), {
    debounceMs: 5000,
  })

  const groups = useMemo<HostGroup[]>(() => {
    if (!data) return []
    const byHost = new Map<string, HostBudget[]>()
    for (const r of data.budgets) {
      const list = byHost.get(r.host) ?? []
      list.push(r)
      byHost.set(r.host, list)
    }
    const deferredBy = new Map(
      (data.deferred ?? []).map((d) => [d.host, d] as const),
    )
    // A host that has pulls waiting but no budget row yet still belongs
    // on the page: the wait is the fact.
    for (const d of data.deferred ?? []) {
      if (!byHost.has(d.host)) byHost.set(d.host, [])
    }
    // Hosts with a floor but no traffic yet appear last, so the editor is
    // reachable for them too.
    for (const h of Object.keys(floors ?? {})) {
      if (!byHost.has(h)) byHost.set(h, [])
    }
    return [...byHost.entries()].map(([host, rows]) => {
      const floor = floors?.[host] ?? null
      return {
        host,
        rows,
        floor,
        deferred: deferredBy.get(host) ?? null,
        verdict: verdictOf(rows, floor),
      }
    })
  }, [data, floors])

  const totals = useMemo(() => {
    const rows = data?.budgets ?? []
    const blocked = rows.filter((r) => r.blocked === true).length
    const refusing = groups.filter(
      (g) => g.verdict === 'refusing' || g.verdict === 'blocked',
    ).length
    const backing = rows.filter(
      (r) => r.pace_seconds > 0 && r.pace_seconds > (floors?.[r.host] ?? 0),
    ).length
    const closed = rows.filter((r) => r.closed).length
    const deferred = (data?.deferred ?? []).reduce((n, d) => n + d.count, 0)
    const soonest = (data?.deferred ?? [])
      .map((d) => d.soonest_not_before)
      .filter((x): x is string => typeof x === 'string')
      .sort()[0]
    const refused = rows.reduce((n, r) => n + r.refused, 0)
    const ok = rows.reduce((n, r) => n + r.ok, 0)
    return {
      blocked,
      refusing,
      backing,
      closed,
      deferred,
      soonest,
      refused,
      ok,
    }
  }, [data, groups, floors])

  /** PUT the whole host to floor map with the one host changed; the API
   *  is the validator (whole numbers of 1 or more, lower-cased hosts). A
   *  host with no entry is unpaced, so an empty draft removes the entry. */
  const saveFloor = useCallback(
    (host: string, draft: string) => {
      if (!floors) return
      const value: Record<string, unknown> = { ...floors }
      const key = host.trim().toLowerCase()
      const text = draft.trim()
      if (text === '') delete value[key]
      else {
        const n = Number(text)
        value[key] = Number.isFinite(n) ? n : text
      }
      setSaving(true)
      fetch(`${BASE_PATH}/admin/api/config`, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ key: 'ingest_host_pace_seconds', value }),
      })
        .then(async (r) => {
          if (!r.ok) {
            const d = (await r.json().catch(() => null)) as unknown
            throw new Error(errorMessage(d) ?? `the API answered ${r.status}`)
          }
          const next: Record<string, number> = {}
          for (const [h, v] of Object.entries(value))
            if (typeof v === 'number') next[h] = v
          setFloors(next)
          setEditing(null)
          toast.success(
            text === ''
              ? `${key} is unpaced now.`
              : `${key} floor is ${fmtSeconds(Number(text))}.`,
          )
        })
        .catch((e: Error) => toast.error(`not saved: ${e.message}`))
        .finally(() => setSaving(false))
    },
    [floors],
  )

  if (state === 'loading')
    return (
      <div className="space-y-4">
        <BandSkeleton cols={6} caption />
        <TableSkeleton rows={6} />
      </div>
    )
  if (state === 'missing') return <LoadState state="missing" noun="host pace" />
  if (state === 'error') return <LoadState state="error" noun="host pace" />

  const empty = groups.length === 0

  return (
    <div className="space-y-4">
      <Band cols={6}>
        <Metric
          label="Refusing now"
          value={fmtInt(totals.refusing)}
          danger={totals.refusing > 0}
          caption={
            totals.blocked > 0
              ? `${fmtInt(totals.blocked)} address${totals.blocked === 1 ? '' : 'es'} blocked outright`
              : totals.refusing > 0
                ? 'hosts with a closed slot after a refusal'
                : 'no host is refusing an address'
          }
        />
        <Metric
          label="Backing off"
          value={fmtInt(totals.backing)}
          caption="addresses paced above the floor"
        />
        <Metric
          label="Slots closed"
          value={fmtInt(totals.closed)}
          caption="addresses waiting for their next allowed time"
        />
        <Metric
          label="Pulls deferred"
          value={data?.deferred ? fmtInt(totals.deferred) : 'not served'}
          caption={
            totals.soonest
              ? `next slot ${fmtClock(totals.soonest)}`
              : data?.deferred
                ? 'nothing is waiting'
                : 'the API does not report deferrals yet'
          }
        />
        <Metric
          label="Refused"
          value={fmtInt(totals.refused)}
          caption="pulls a host turned away, all time"
        />
        <Metric
          label="Accepted"
          value={fmtInt(totals.ok)}
          caption={live ? 'live; re-reads as pulls land' : 'all time'}
        />
      </Band>

      {empty ? (
        <EmptyText>
          Nothing learned yet. A row appears the first time an address pulls
          from a host; a floor set in config shows here too.
        </EmptyText>
      ) : (
        <Ledger minW={1040}>
          <LedgerHead>
            <Th>Host / address</Th>
            <Th>Verdict</Th>
            <Th right>Learned gap</Th>
            <Th right>Floor</Th>
            <Th>Slot</Th>
            <Th right>Accepted</Th>
            <Th right>Refused</Th>
            <Th right>Last activity</Th>
          </LedgerHead>
          <tbody>
            {groups.map((g) => {
              const isEditing = editing?.host === g.host
              return (
                <Fragment key={g.host}>
                  <tr className="bg-[var(--x-wash)]">
                    <Td nowrap className="text-sm text-[var(--x-ink)]">
                      {g.host}
                    </Td>
                    <Td>
                      <Tag tone={verdictTone(g.verdict)}>{g.verdict}</Tag>
                    </Td>
                    <Td num nowrap className="text-xs text-[var(--x-slate)]">
                      {g.rows.length > 0 &&
                      Math.max(...g.rows.map((r) => r.pace_seconds)) > 0
                        ? fmtSeconds(
                            Math.max(...g.rows.map((r) => r.pace_seconds)),
                          )
                        : ''}
                    </Td>
                    <Td num>
                      {floorsServed ? (
                        isEditing ? (
                          <span className="flex items-center justify-end gap-1.5">
                            <Input
                              aria-label={`Floor for ${g.host} in seconds`}
                              autoFocus
                              inputMode="numeric"
                              className="h-7 w-20 text-right text-xs"
                              placeholder="none"
                              value={editing.draft}
                              onChange={(e) =>
                                setEditing({
                                  host: g.host,
                                  draft: e.target.value,
                                })
                              }
                              onKeyDown={(e) => {
                                if (e.key === 'Enter')
                                  saveFloor(g.host, editing.draft)
                                if (e.key === 'Escape') setEditing(null)
                              }}
                            />
                            <Btn
                              size="sm"
                              variant="primary"
                              disabled={saving}
                              onClick={() => saveFloor(g.host, editing.draft)}
                            >
                              Save
                            </Btn>
                            <Btn
                              size="sm"
                              variant="ghost"
                              disabled={saving}
                              onClick={() => setEditing(null)}
                            >
                              Cancel
                            </Btn>
                          </span>
                        ) : (
                          <button
                            type="button"
                            className="text-xs text-[var(--x-slate)] tabular-nums underline decoration-[var(--x-smoke)] decoration-dotted underline-offset-[3px] hover:decoration-solid"
                            title="The smallest gap the fleet keeps between pulls from one address, in seconds. Empty is unpaced."
                            onClick={() =>
                              setEditing({
                                host: g.host,
                                draft: g.floor === null ? '' : String(g.floor),
                              })
                            }
                          >
                            {g.floor === null ? 'unpaced' : fmtSeconds(g.floor)}
                          </button>
                        )
                      ) : (
                        <span className="text-xs text-[var(--x-ash)]">
                          {g.floor === null ? '' : fmtSeconds(g.floor)}
                        </span>
                      )}
                    </Td>
                    <Td nowrap className="text-xs text-[var(--x-slate)]">
                      {g.rows.length > 0
                        ? g.rows.every((r) => !r.closed)
                          ? 'open'
                          : `${fmtInt(g.rows.filter((r) => r.closed).length)} of ${fmtInt(g.rows.length)} closed`
                        : ''}
                      {g.deferred && g.deferred.count > 0 && (
                        <SubLine tone="warn">
                          {fmtInt(g.deferred.count)} pull
                          {g.deferred.count === 1 ? '' : 's'} waiting
                          {g.deferred.soonest_not_before
                            ? `, next ${fmtClock(g.deferred.soonest_not_before)}`
                            : ''}
                        </SubLine>
                      )}
                    </Td>
                    <Td num className="text-xs">
                      {g.rows.length > 0
                        ? fmtInt(g.rows.reduce((n, r) => n + r.ok, 0))
                        : ''}
                    </Td>
                    <Td num className="text-xs">
                      {g.rows.length > 0
                        ? fmtInt(g.rows.reduce((n, r) => n + r.refused, 0))
                        : ''}
                    </Td>
                    <Td />
                  </tr>
                  {g.rows.map((r) => {
                    const above =
                      g.floor !== null && r.pace_seconds > g.floor
                        ? r.pace_seconds / g.floor
                        : null
                    return (
                      <tr key={`${r.host}:${r.egress_group}`}>
                        <Td mono className="pl-8 text-xs text-[var(--x-slate)]">
                          {r.egress_group}
                        </Td>
                        <Td>
                          {r.blocked === true ? (
                            <Tag
                              tone="danger"
                              title="Refused three or more times with nothing accepted; the fleet probes this host from this address once every fifteen minutes."
                            >
                              blocked
                            </Tag>
                          ) : r.refused > 0 && r.closed ? (
                            <Tag tone="danger">refused</Tag>
                          ) : above !== null ? (
                            <Tag tone="warn">backing off</Tag>
                          ) : r.closed ? (
                            <Tag tone="live">waiting</Tag>
                          ) : (
                            <Tag tone="quiet">fine</Tag>
                          )}
                        </Td>
                        <Td num nowrap className="text-xs tabular-nums">
                          {r.pace_seconds > 0
                            ? fmtSeconds(r.pace_seconds)
                            : 'none'}
                          {above !== null && (
                            <span className="ml-1 text-[var(--x-warn)]">
                              {above >= 10
                                ? `${Math.round(above)}x`
                                : `${above.toFixed(1)}x`}{' '}
                              floor
                            </span>
                          )}
                        </Td>
                        <Td />
                        <Td nowrap className="text-xs text-[var(--x-slate)]">
                          {r.closed && r.next_allowed_at
                            ? `closed until ${fmtClock(r.next_allowed_at)}`
                            : 'open now'}
                        </Td>
                        <Td num className="text-xs">
                          {fmtInt(r.ok)}
                        </Td>
                        <Td
                          num
                          className={`text-xs ${r.refused > 0 ? 'text-[var(--x-danger)]' : ''}`}
                        >
                          {fmtInt(r.refused)}
                        </Td>
                        <Td
                          num
                          nowrap
                          className="text-xs text-[var(--x-slate)]"
                        >
                          {r.updated_at ? fmtDateTime(r.updated_at) : ''}
                        </Td>
                      </tr>
                    )
                  })}
                </Fragment>
              )
            })}
          </tbody>
        </Ledger>
      )}
    </div>
  )
}
