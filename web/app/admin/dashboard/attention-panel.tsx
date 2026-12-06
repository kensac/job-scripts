'use client'

import Link from 'next/link'
import { toast } from 'sonner'
import { useCallback, useEffect, useId, useMemo, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import {
  Btn,
  ConnectionFooter,
  LoadState,
  Panel,
  PanelHead,
  quietLink,
  Skeleton,
  Tag,
  useListWindow,
} from '../ui/kit'
import {
  errorMessage,
  fmtAgo,
  fmtDateTime,
  fmtInt,
  humanize,
} from '../lib/format'
import { cn } from '@/lib/utils'
import type { AdminOverview, HealthAlert, HealthReport } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Where an alert's subject can be opened, by what the subject IS. Null
 * for a kind with no page that can select it; a wrong link is worse
 * than none, which is the whole reason subject_kind exists.
 */
function subjectHref(kind: string | null | undefined, subject: string) {
  const s = encodeURIComponent(subject)
  if (kind === 'source') return `/admin/sources?src=${s}`
  if (kind === 'task') return `/admin/queue?kind=${s}`
  if (kind === 'worker') return `/admin/queue?worker=${s}`
  return null
}

/**
 * The extraction_failing alert's own resolve path: drip-feed the failing
 * host. Reads the current fetch_host_limits map, merges this host, and
 * PUTs the whole object back; the fetcher then defers that host's page
 * fetches beyond N per hour and retries next cycle. Rendered only for
 * alerts whose subject is a host; a refused write toasts the API's own
 * sentence.
 */
function DripFeedAction({ host }: { host: string }) {
  const [rate, setRate] = useState('12')
  const [busy, setBusy] = useState(false)
  const [applied, setApplied] = useState(false)
  if (applied) {
    return (
      <span className="text-xs text-[var(--x-good)]">
        drip-feeding at {rate}/hr; the alert clears as fetches recover
      </span>
    )
  }
  return (
    <span className="flex items-center gap-1.5">
      <input
        aria-label={`Fetches per hour for ${host}`}
        className="w-14 rounded border border-[var(--x-rule)] bg-transparent px-1.5 py-0.5 text-right text-xs tabular-nums outline-none"
        inputMode="numeric"
        value={rate}
        onChange={(e) => setRate(e.target.value)}
      />
      <Btn
        variant="outline"
        className="h-6 px-1.5 text-xs"
        disabled={busy}
        onClick={() => {
          setBusy(true)
          fetch(`${BASE_PATH}/admin/api/config`, { cache: 'no-store' })
            .then((r) =>
              r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
            )
            .then((d: { config: Record<string, unknown> }) => {
              const cur = d.config['fetch_host_limits']
              const map =
                cur && typeof cur === 'object' && !Array.isArray(cur)
                  ? { ...(cur as Record<string, unknown>) }
                  : {}
              const parsed = Number(rate.trim())
              map[host.toLowerCase()] = Number.isFinite(parsed)
                ? parsed
                : rate.trim()
              return fetch(`${BASE_PATH}/admin/api/config`, {
                method: 'PUT',
                headers: { 'content-type': 'application/json' },
                body: JSON.stringify({ key: 'fetch_host_limits', value: map }),
              })
            })
            .then(async (r) => {
              if (!r.ok) {
                const d = (await r.json().catch(() => null)) as unknown
                throw new Error(
                  errorMessage(d) ?? `the API answered ${r.status}; try again`,
                )
              }
              setApplied(true)
            })
            .catch((e: Error) => toast.error(`not applied: ${e.message}`))
            .finally(() => setBusy(false))
        }}
      >
        {busy ? 'Applying…' : 'Drip-feed this host'}
      </Btn>
    </span>
  )
}

/**
 * Rows of one folded kind shown before it grows as it scrolls: a kind can
 * hold a hundred alerts (one per source), and an opened group should still
 * read as a list under its heading rather than take the page.
 */
const WARNINGS_STEP = 15

/** How far back the API lists resolved alerts, and how many at most
 *  (`recently_resolved` in src/api/routers/admin/health.py). */
const RESOLVED_WINDOW = '7 days'
const RESOLVED_LIMIT = 20

/** Whether the resolved list is open, kept for the browser session. */
const RESOLVED_OPEN_KEY = 'admin.attention.resolved-open'

/** One alert: the detector's message verbatim, then what and since when.
 *  A resolved one is muted and says when it cleared; its message is cut
 *  to two lines, with the whole of it in the tooltip. */
function AlertRow({
  alert,
  resolved = false,
}: {
  alert: HealthAlert
  resolved?: boolean
}) {
  const href = alert.subject
    ? subjectHref(alert.subject_kind, alert.subject)
    : null
  return (
    <li className="flex items-start gap-2.5 border-b border-[var(--x-hair)] px-4 py-2.5 last:border-0">
      {resolved ? (
        <Tag tone="good">resolved</Tag>
      ) : (
        <Tag tone={alert.severity === 'critical' ? 'danger' : 'warn'}>
          {alert.severity}
        </Tag>
      )}
      <span
        className={cn(
          'min-w-0 flex-1 text-sm',
          resolved ? 'text-[var(--x-slate)]' : 'text-[var(--x-ink)]',
        )}
      >
        {resolved ? (
          <span className="line-clamp-2 break-words" title={alert.message}>
            {alert.message}
          </span>
        ) : (
          alert.message
        )}
        <span className="block text-xs break-words text-[var(--x-ash)]">
          {humanize(alert.kind)}
          {/* Linked only where a page can select what the subject IS
              (`subject_kind` says which): a source opens on Sources, a
              task kind and a worker open the queue filtered to them. A
              host, a provider:user pair and a spend purpose stay text
              rather than going somewhere that selects nothing. */}
          {alert.subject && (
            <>
              {' · '}
              {href ? (
                <Link href={href} className={quietLink}>
                  {alert.subject}
                </Link>
              ) : (
                alert.subject
              )}
            </>
          )}
          {resolved
            ? alert.resolved_at && (
                <>
                  {' · resolved '}
                  <time
                    dateTime={alert.resolved_at}
                    title={fmtDateTime(alert.resolved_at)}
                  >
                    {fmtAgo(alert.resolved_at)}
                  </time>
                </>
              )
            : alert.first_seen && ` · first seen ${fmtAgo(alert.first_seen)}`}
        </span>
        {!resolved && alert.kind === 'extraction_failing' && alert.subject && (
          <span className="mt-2 block">
            <DripFeedAction host={alert.subject} />
          </span>
        )}
      </span>
    </li>
  )
}

/**
 * Alerts of one kind, folded to a single row: open warnings, or the
 * alerts of one kind that resolved. Detectors run per source, so
 * one upstream change opens dozens of alerts of the same kind (81
 * source_switched_off on production, 2026-11-29); listed flat they buried the
 * two critical ones. The row says what and how many; opening it lists them.
 */
function AlertGroup({
  kind,
  alerts,
  resolved = false,
}: {
  kind: string
  alerts: HealthAlert[]
  /** Resolved alerts of one kind, folded the same way. */
  resolved?: boolean
}) {
  const [open, setOpen] = useState(false)
  const listId = useId()
  const shown = useListWindow(alerts, WARNINGS_STEP)
  const stamp = (a: HealthAlert) => (resolved ? a.resolved_at : a.last_seen)
  const newest = alerts.reduce<string | null>((m, a) => {
    const t = stamp(a)
    return t && (!m || t > m) ? t : m
  }, null)
  return (
    <li className="border-b border-[var(--x-hair)] last:border-0">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2.5 px-4 py-2.5 text-left hover:bg-[var(--x-wash)]"
      >
        {resolved ? (
          <Tag tone="good">resolved</Tag>
        ) : (
          <Tag tone="warn">warning</Tag>
        )}
        <span
          className={cn(
            'min-w-0 flex-1 text-sm',
            resolved ? 'text-[var(--x-slate)]' : 'text-[var(--x-ink)]',
          )}
        >
          {humanize(kind)}
          <span className="ml-2 text-[var(--x-slate)] tabular-nums">
            {fmtInt(alerts.length)}
          </span>
          {alerts.length === 1 && (
            <span className="block truncate text-xs text-[var(--x-ash)]">
              {alerts[0].message}
            </span>
          )}
        </span>
        {newest && (
          <span className="hidden text-xs text-[var(--x-ash)] sm:inline">
            {resolved ? 'last resolved' : 'last seen'} {fmtAgo(newest)}
          </span>
        )}
        <ChevronRight
          className={cn(
            'h-4 w-4 shrink-0 text-[var(--x-ash)] transition-transform',
            open && 'rotate-90',
          )}
          strokeWidth={1.5}
        />
      </button>
      {open && (
        <div
          id={listId}
          className="border-t border-[var(--x-hair)] bg-[var(--x-wash)]"
        >
          <ul>
            {shown.rows.map((a) => (
              <AlertRow
                key={a.id ?? `${a.kind}-${a.subject}`}
                alert={a}
                resolved={resolved}
              />
            ))}
          </ul>
          <ConnectionFooter
            list={shown}
            noun={`${humanize(kind).toLowerCase()} alerts`}
            empty={resolved ? 'None resolved.' : 'None open.'}
          />
        </div>
      )}
    </li>
  )
}

/** An inbox with open items: a link row to the page that answers them. */
function InboxRow({
  count,
  noun,
  href,
}: {
  count: number
  noun: [string, string]
  href: string
}) {
  return (
    <li className="border-b border-[var(--x-hair)] last:border-0">
      <Link
        href={href}
        className="flex items-center gap-2.5 px-4 py-2.5 text-sm text-[var(--x-ink)] hover:bg-[var(--x-wash)]"
      >
        <Tag tone="accent">inbox</Tag>
        <span className="flex-1">
          <span className="tabular-nums">{fmtInt(count)}</span>{' '}
          {count === 1 ? noun[0] : noun[1]}
        </span>
        <ChevronRight
          className="h-4 w-4 shrink-0 text-[var(--x-ash)]"
          strokeWidth={1.5}
        />
      </Link>
    </li>
  )
}

/**
 * The first thing on the home page: everything that is waiting on a person.
 * Critical alerts one per row, warnings folded by kind, then the inboxes
 * with open items. When there is nothing it says so in one line, and only
 * when both reads succeeded: "all clear" is a claim a failed read cannot
 * support.
 */
export function AttentionPanel({
  attention,
  attentionFailed,
  reloadKey,
}: {
  attention: AdminOverview['attention'] | null
  attentionFailed: boolean
  reloadKey: number
}) {
  const [health, setHealth] = useState<HealthReport | null>(null)
  const [healthFailed, setHealthFailed] = useState(false)
  const [checking, setChecking] = useState(false)
  const [checkNote, setCheckNote] = useState<string | null>(null)
  const [resolvedOpen, setResolvedOpen] = useState(false)
  const resolvedId = useId()
  // Read after mount: the server render has no session to read.
  useEffect(() => {
    try {
      setResolvedOpen(sessionStorage.getItem(RESOLVED_OPEN_KEY) === '1')
    } catch {}
  }, [])
  const toggleResolved = useCallback(() => {
    setResolvedOpen((was) => {
      try {
        sessionStorage.setItem(RESOLVED_OPEN_KEY, was ? '0' : '1')
      } catch {}
      return !was
    })
  }, [])

  const load = useCallback(() => {
    fetch(`${BASE_PATH}/admin/api/health`, { cache: 'no-store' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: HealthReport) => {
        setHealth(d)
        setHealthFailed(false)
      })
      // Keeping the last good list with nothing said would present stale
      // alerts as current.
      .catch(() => setHealthFailed(true))
  }, [])
  useEffect(load, [load, reloadKey])

  const runNow = useCallback(() => {
    setChecking(true)
    setCheckNote(null)
    fetch(`${BASE_PATH}/admin/api/health/check`, { method: 'POST' })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d: { open: number; new: number }) => {
        setCheckNote(
          d.open === 0
            ? 'Checks ran: nothing found.'
            : `Checks ran: ${fmtInt(d.open)} open${d.new > 0 ? `, ${fmtInt(d.new)} new` : ''}.`,
        )
        load()
      })
      .catch(() => setCheckNote('Could not run the checks.'))
      .finally(() => setChecking(false))
  }, [load])

  const critical = useMemo(
    () => (health?.open ?? []).filter((a) => a.severity === 'critical'),
    [health],
  )
  const warningGroups = useMemo(() => {
    const groups = new Map<string, HealthAlert[]>()
    for (const a of health?.open ?? []) {
      if (a.severity === 'critical') continue
      groups.set(a.kind, [...(groups.get(a.kind) ?? []), a])
    }
    return [...groups.entries()].sort(
      (a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]),
    )
  }, [health])

  // Resolved alerts read like the open ones: a kind that cleared more than
  // once folds to one row, newest first; one that cleared once is its row.
  const resolvedRows = useMemo(() => {
    const groups = new Map<string, HealthAlert[]>()
    for (const a of health?.recently_resolved ?? []) {
      groups.set(a.kind, [...(groups.get(a.kind) ?? []), a])
    }
    return [...groups.entries()]
      .map(([kind, alerts]) => ({
        kind,
        alerts,
        newest: alerts[0].resolved_at ?? '',
      }))
      .sort((a, b) => b.newest.localeCompare(a.newest))
  }, [health])

  type Inbox = { count: number; noun: [string, string]; href: string }
  const inbox: Inbox[] = attention
    ? (
        [
          {
            count: attention.reports_open,
            noun: ['open report', 'open reports'],
            href: '/admin/reports',
          },
          {
            count: attention.list_feedback_open,
            noun: ['note on a public list', 'notes on public lists'],
            href: '/admin/list-feedback',
          },
          {
            count: attention.source_requests_open,
            noun: ['source request', 'source requests'],
            href: '/admin/sources?tab=requests',
          },
        ] satisfies Inbox[]
      ).filter((i) => i.count > 0)
    : []

  const loading =
    (health === null && !healthFailed) ||
    (attention === null && !attentionFailed)
  const openCount =
    (health?.open.length ?? 0) + inbox.reduce((n, i) => n + i.count, 0)
  const clear = !loading && !healthFailed && !attentionFailed && openCount === 0

  return (
    <Panel flush>
      <PanelHead
        flush
        title="Needs attention"
        description="Open data-health alerts and anything people sent in."
        actions={
          <span className="flex items-center gap-2">
            {checkNote && (
              <span role="status" className="text-xs text-[var(--x-slate)]">
                {checkNote}
              </span>
            )}
            <Btn variant="outline" disabled={checking} onClick={runNow}>
              {checking ? 'Running…' : 'Run checks now'}
            </Btn>
          </span>
        }
      />
      <div className="border-t border-[var(--x-hair)]">
        {loading ? (
          <div className="space-y-3 px-4 py-3">
            <Skeleton className="h-5 w-3/4" />
            <Skeleton className="h-5 w-1/2" />
          </div>
        ) : clear ? (
          <p className="px-4 py-3 text-sm text-[var(--x-good)]">
            Nothing needs you. No open alerts, reports or requests.
          </p>
        ) : (
          <>
            {healthFailed && (
              <div className="border-b border-[var(--x-hair)] px-4 py-3">
                <LoadState state="error" noun="data-health alerts" />
              </div>
            )}
            {attentionFailed && (
              <div className="border-b border-[var(--x-hair)] px-4 py-3">
                <LoadState state="error" noun="the inbox counts" />
              </div>
            )}
            <ul>
              {critical.map((a) => (
                <AlertRow key={a.id ?? `${a.kind}-${a.subject}`} alert={a} />
              ))}
              {warningGroups.map(([kind, alerts]) => (
                <AlertGroup key={kind} kind={kind} alerts={alerts} />
              ))}
              {inbox.map((i) => (
                <InboxRow key={i.href} {...i} />
              ))}
            </ul>
          </>
        )}
      </div>

      {health !== null && health.recently_resolved.length > 0 && (
        <div className="border-t border-[var(--x-hair)]">
          <button
            type="button"
            aria-expanded={resolvedOpen}
            aria-controls={resolvedId}
            className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-sm text-[var(--x-slate)] hover:bg-[var(--x-wash)] hover:text-[var(--x-ink)]"
            onClick={toggleResolved}
          >
            <ChevronRight
              aria-hidden="true"
              className={cn(
                'h-4 w-4 shrink-0 text-[var(--x-ash)] transition-transform',
                resolvedOpen && 'rotate-90',
              )}
              strokeWidth={1.5}
            />
            <span className="min-w-0 flex-1">
              Resolved in the last {RESOLVED_WINDOW}
              <span className="ml-2 text-[var(--x-ash)] tabular-nums">
                {health.recently_resolved.length >= RESOLVED_LIMIT
                  ? `latest ${fmtInt(RESOLVED_LIMIT)}`
                  : fmtInt(health.recently_resolved.length)}
              </span>
            </span>
          </button>
          {resolvedOpen && (
            <ul
              id={resolvedId}
              className="border-t border-[var(--x-hair)] bg-[var(--x-wash)]"
            >
              {resolvedRows.map(({ kind, alerts }) =>
                alerts.length === 1 ? (
                  <AlertRow
                    key={alerts[0].id ?? `${kind}-${alerts[0].subject}`}
                    alert={alerts[0]}
                    resolved
                  />
                ) : (
                  <AlertGroup key={kind} kind={kind} alerts={alerts} resolved />
                ),
              )}
            </ul>
          )}
        </div>
      )}
    </Panel>
  )
}
