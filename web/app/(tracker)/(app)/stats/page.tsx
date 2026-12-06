'use client'

import { useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { loadPhase } from '@/lib/load-phase'
import {
  Band,
  BandSkeleton,
  EmptyText,
  Hint,
  Ledger,
  LedgerHead,
  LoadState,
  Metric,
  PageHeader,
  Panel,
  PanelHead,
  quietLink,
  Signal,
  Skeleton,
  sortRows,
  Td,
  Th,
  Tr,
  type SortState,
} from '@/app/admin/ui/kit'
import { fmtDate, fmtInt, humanize } from '@/app/admin/lib/format'
import {
  getJobOptions,
  getStats,
  getUserFunnel,
  listJobsWindow,
} from '@/lib/jobs/tracker/client'
import { isTerminalStatus } from '@/lib/jobs/tracker/status-meta'
import { formatDate } from '@/lib/date'
import {
  JOB_STATUSES,
  type FunnelResponse,
  type JobRow,
  type StatsResponse,
} from '@/lib/jobs/tracker/types'

const WEEK_MS = 7 * 86_400_000
const MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
]

/**
 * Board statuses where the ball is still in play, NOT pipeline stages.
 * These are `user_jobs.status`, what the person typed on the board. The
 * /job-tracker/pipeline page shows a different vocabulary entirely, derived
 * at read time from matched mail, and the two genuinely disagree: an
 * application rejected by email can still read "Application Submitted" here
 * because nobody has touched the board. Neither is wrong, so nothing on this
 * page may call these "stages".
 */
// The in-play set is derived from the LIVE options list (canon plus
// anything already in use) by the shared predicate, never hand-copied:
// the copy that lived here had three invented names and undercounted.
// The canon is only the pre-options fallback.
const FALLBACK_ACTIVE = JOB_STATUSES.filter((st) => !isTerminalStatus(st))

// The same floor the admin surface's RateText uses: a proportion under it
// is shown as counts, or here as nothing, never as a percentage.
const RATE_SAMPLE_FLOOR = 30

/** Monday of the current week (UTC), matching Postgres date_trunc('week'). */
function currentWeekStart(): string {
  const now = new Date()
  const day = now.getUTCDay() // 0 = Sunday
  const diff = day === 0 ? 6 : day - 1
  const monday = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - diff),
  )
  return monday.toISOString().slice(0, 10)
}

/**
 * Days since a date-only string, or null when the value does not parse.
 * (Sheet-imported rows can carry odd values; "NaN days" helps nobody.)
 */
function daysSince(date: string): number | null {
  // Local midnight, matching the board's Waiting column: the UTC parse
  // made the same row show two different day counts west of UTC.
  const t = new Date(`${date.slice(0, 10)}T00:00:00`).getTime()
  if (Number.isNaN(t)) return null
  return Math.max(0, Math.floor((Date.now() - t) / 86_400_000))
}

/** Board deep link with a status filter applied. */
function boardHref(statuses: string[]): string {
  return `/?statuses=${encodeURIComponent(statuses.join(','))}`
}

/**
 * Weekly applications on a continuous time axis: gap weeks render as gaps,
 * month ticks thin on long spans, years appear when the span crosses one.
 */
function WeeklyChart({
  data,
}: {
  data: Array<{ week: string; applied: number }>
}) {
  const [hover, setHover] = useState<number | null>(null)
  const filled = useMemo(() => {
    const byTime = new Map<number, number>()
    for (const d of data) {
      const t = Date.parse(`${d.week.slice(0, 10)}T00:00:00Z`)
      if (!Number.isNaN(t)) byTime.set(t, (byTime.get(t) ?? 0) + d.applied)
    }
    if (byTime.size === 0) return []
    const times = [...byTime.keys()].sort((a, b) => a - b)
    // SNAP off-grid weeks to the grid instead of falling back to a
    // categorical axis: the fallback made a two-week gap look like one,
    // against the time-scaled-axis law and this panel's own caption
    // ("gaps are weeks with no applications").
    const origin = times[0]
    const snapped = new Map<number, number>()
    for (const [t, count] of byTime) {
      const s = origin + Math.round((t - origin) / WEEK_MS) * WEEK_MS
      snapped.set(s, (snapped.get(s) ?? 0) + count)
    }
    const last = Math.max(...snapped.keys())
    const out: Array<{ t: number; count: number }> = []
    for (let t = origin; t <= last; t += WEEK_MS) {
      out.push({ t, count: snapped.get(t) ?? 0 })
    }
    return out
  }, [data])

  const ticks = useMemo(() => {
    const monthTicks: Array<{ i: number; label: string }> = []
    const crossesYear =
      filled.length > 1 &&
      new Date(filled[0].t).getUTCFullYear() !==
        new Date(filled[filled.length - 1].t).getUTCFullYear()
    for (let i = 0; i < filled.length; i++) {
      const d = new Date(filled[i].t)
      const prev = i > 0 ? new Date(filled[i - 1].t) : null
      if (!prev || d.getUTCMonth() !== prev.getUTCMonth()) {
        let label = MONTHS[d.getUTCMonth()]
        if (crossesYear && (i === 0 || d.getUTCMonth() === 0)) {
          label += ` '${String(d.getUTCFullYear()).slice(2)}`
        }
        monthTicks.push({ i, label })
      }
    }
    const stride = Math.ceil(monthTicks.length / 12)
    return monthTicks.filter((_, idx) => idx % stride === 0)
  }, [filled])

  if (filled.length === 0) {
    return (
      <p className="mt-4 text-sm text-[var(--x-ash)]">No applications yet.</p>
    )
  }

  const W = 720
  const H = 150
  const LABEL_PAD = 26
  const rawMax = Math.max(1, ...filled.map((f) => f.count))
  // Friendly axis maximum so the gridline labels are round numbers.
  const maxCount = rawMax <= 5 ? rawMax : Math.ceil(rawMax / 5) * 5
  const slot = (W - LABEL_PAD) / filled.length
  const xAt = (i: number) => LABEL_PAD + i * slot
  const barW = Math.max(1, slot * 0.72)
  const h = hover !== null ? filled[hover] : null

  return (
    <div className="mt-3">
      <div className="min-h-4 text-right text-[11px] text-[var(--x-slate)] tabular-nums">
        {h
          ? `Week of ${formatDate(h.t)}: ${h.count} application${h.count === 1 ? '' : 's'}`
          : `peak ${rawMax}/week`}
      </div>
      <svg
        viewBox={`0 0 ${W} 172`}
        className="w-full"
        role="img"
        aria-label="Applications submitted per week"
        onMouseLeave={() => setHover(null)}
      >
        {[maxCount, maxCount / 2].map((v) => {
          const y = H - (v / maxCount) * (H - 8)
          return (
            <g key={v}>
              <line
                x1={LABEL_PAD}
                y1={y}
                x2={W}
                y2={y}
                className="stroke-[var(--x-hair)]"
                strokeWidth={0.5}
              />
              <text
                x={LABEL_PAD - 4}
                y={y + 3}
                textAnchor="end"
                className="fill-[var(--x-ash)] text-[9px] tabular-nums"
              >
                {Number.isInteger(v) ? v : v.toFixed(1)}
              </text>
            </g>
          )
        })}
        {filled.map((f, i) => {
          const bh = (f.count / maxCount) * (H - 8)
          return (
            <rect
              key={f.t}
              x={xAt(i) + (slot - barW) / 2}
              y={H - bh}
              width={barW}
              height={Math.max(f.count > 0 ? 2 : 0, bh)}
              rx={1}
              className={
                hover === i ? 'fill-[var(--x-ink)]' : 'fill-[var(--x-smoke)]'
              }
            />
          )
        })}
        {/* Full-height hover targets: a one-application week is a real
            hit area, not a 2px sliver. */}
        {filled.map((f, i) => (
          <rect
            key={`hit-${f.t}`}
            x={xAt(i)}
            y={0}
            width={slot}
            height={H}
            fill="transparent"
            onMouseEnter={() => setHover(i)}
            onClick={() => setHover(i)}
          />
        ))}
        <line
          x1={LABEL_PAD}
          y1={H + 0.5}
          x2={W}
          y2={H + 0.5}
          className="stroke-[var(--x-hair)]"
        />
        {ticks.map(({ i, label }) => (
          <text
            key={i}
            x={Math.max(xAt(i) + slot / 2, LABEL_PAD + 18)}
            y={166}
            textAnchor="middle"
            className="fill-[var(--x-ash)] text-[11px]"
          >
            {label}
          </text>
        ))}
      </svg>
    </div>
  )
}

/**
 * Answers, not decoration: how much am I applying, is anyone replying,
 * where is the pipeline sitting, and which applications have gone quiet.
 * Every number links to the Board rows behind it.
 */
export default function StatsPage() {
  const [stats, setStats] = useState<StatsResponse | null>(null)
  const [sourceLimit, setSourceLimit] = useState(15)
  // Tables sort; largest-first is only the default.
  const [sourceSort, setSourceSort] = useState<SortState | null>({
    key: 'total',
    dir: 'desc',
  })
  const [stale, setStale] = useState<JobRow[] | null>(null)
  const [funnel, setFunnel] = useState<FunnelResponse | null>(null)
  const [funnelFailed, setFunnelFailed] = useState(false)
  // Both fetches swallowed their failures, so a stats page that could not
  // reach the API rendered as a job search with nothing in it.
  const [loadFailed, setLoadFailed] = useState(false)
  const [activeStatuses, setActiveStatuses] =
    useState<readonly string[]>(FALLBACK_ACTIVE)
  /** The gone-quiet side panel's own failure; never the page's. */
  const [staleFailed, setStaleFailed] = useState(false)

  useEffect(() => {
    getStats()
      .then(setStats)
      .catch(() => setLoadFailed(true))
    // Separate failure state: the funnel failing must not take the page
    // down with it, and must not render as an empty funnel either.
    getUserFunnel()
      .then(setFunnel)
      .catch(() => setFunnelFailed(true))
    // Oldest still-active applications: prime follow-up candidates. The
    // statuses come from the options endpoint first (which also teaches
    // the status registry), with the canon as the fallback.
    getJobOptions()
      .then((o) => o.statuses.filter((st) => !isTerminalStatus(st)))
      .catch(() => FALLBACK_ACTIVE)
      .then((active) => {
        setActiveStatuses(active)
        return listJobsWindow({
          statuses: active,
          sort: 'date_applied',
          dir: 'asc',
          offset: 0,
          limit: 8,
        })
      })
      .then((w) => setStale(w.rows.filter((r) => r.date_applied)))
      // NOT setStale([]) - an empty list renders as "nothing has gone
      // quiet", good news asserted on a failed request - and NOT the
      // page-level flag either: that one gates the whole page's early
      // return, and this side panel's failure must not black out a
      // loaded stats page. Its failure is its own.
      .catch(() => setStaleFailed(true))
  }, [])

  const derived = useMemo(() => {
    if (!stats) return null
    const weekStart = currentWeekStart()
    const findWeek = (week: string) =>
      stats.applied_by_week.find((w) => w.week.slice(0, 10) === week)
        ?.applied ?? 0
    const lastWeekStart = new Date(
      Date.parse(`${weekStart}T00:00:00Z`) - WEEK_MS,
    )
      .toISOString()
      .slice(0, 10)
    // Anchor to the real current week: the last data row can be an older
    // week when nothing was applied recently.
    const thisWeek = findWeek(weekStart)
    const lastWeek = findWeek(lastWeekStart)
    const withStatus = stats.by_status.filter((b) => b.status !== '')
    const count = (name: string) =>
      withStatus.find((b) => b.status === name)?.count ?? 0
    // Derived from the LIVE status list by the board's own predicate, not
    // a hardcoded seven: a status the constant never heard of counted in
    // no tile, and the tile disagreed with the board it linked to.
    const active = withStatus
      .filter((b) => !isTerminalStatus(b.status))
      .map((b) => ({ status: b.status, count: b.count }))
      .filter((r) => r.count > 0)
    // An outstanding 'Offer' and a taken 'Accepted' are both offers; the
    // tile counting only Accepted meant the offer a person most needs to
    // see, the one still on the table, read as zero.
    const offersOutstanding = count('Offer')
    const accepted = count('Accepted')
    const offers = offersOutstanding + accepted
    const rejectedStatuses = withStatus
      .filter((b) => b.status.startsWith('Rejected'))
      .map((b) => b.status)
    const rejections = withStatus
      .filter((b) => b.status.startsWith('Rejected'))
      .reduce((sum, b) => sum + b.count, 0)
    const withdrawn = count('No Longer Interested')
    return {
      thisWeek,
      lastWeek,
      active,
      offers,
      offersOutstanding,
      accepted,
      rejections,
      rejectedStatuses,
      withdrawn,
    }
  }, [stats])

  // Precedence decided in one tested place rather than re-derived per page:
  // asking "is the data null?" before "did it fail?" is what made the error
  // branch below unreachable.
  const phase = loadPhase({ failed: loadFailed, data: stats && derived })
  // The null checks stay for narrowing; `phase` decides what to SHOW.
  if (phase !== 'loaded' || !stats || !derived) {
    return (
      <div>
        <PageHeader
          title="Stats"
          description="How your search is actually going: pace, replies, and what needs a nudge."
        />
        {/* A skeleton claims "still loading". Once the fetch has failed that
            is untrue, and this early return is ABOVE every error branch
            below it, so without this the page shimmers forever on the one
            failure that matters most: the primary fetch. */}
        {phase === 'error' ? (
          <LoadState state="error" noun="your stats" />
        ) : (
          <>
            <BandSkeleton cols={6} caption />
            <div className="mt-4 grid gap-4 lg:grid-cols-2">
              <Skeleton className="h-56 rounded-lg" />
              <Skeleton className="h-56 rounded-lg" />
            </div>
          </>
        )}
      </div>
    )
  }

  // Distinct statuses among the gone-quiet rows: a Status column with one
  // value carries no information, and the footer link should land on
  // exactly these rows.
  const staleStatuses = [
    ...new Set((stale ?? []).map((r) => r.status).filter(Boolean)),
  ] as string[]
  const delta = derived.thisWeek - derived.lastWeek
  const activeTotal = derived.active.reduce((sum, r) => sum + r.count, 0)

  return (
    <div>
      <PageHeader
        title="Stats"
        description="How your search is actually going: pace, replies, and what needs a nudge. Numbers link to the Board rows behind them."
      />

      <Band>
        <Metric
          label="On your board"
          value={fmtInt(stats.totals.visible)}
          href="/"
          caption="Postings you can see, less what you hid."
        />
        <Metric
          label="Acted on"
          value={fmtInt(stats.totals.acted_on)}
          caption="Postings you tracked, hid, or gave a status or a note, including ones no longer on your board."
        />
        <Metric
          label="Applied this week"
          value={fmtInt(derived.thisWeek)}
          caption={
            derived.lastWeek > 0 || derived.thisWeek > 0
              ? delta === 0
                ? `Same as last week (${derived.lastWeek}).`
                : delta > 0
                  ? `Up ${delta} from last week.`
                  : `Down ${-delta} from last week.`
              : 'No applications logged yet.'
          }
        />
        <Metric
          label="In play"
          value={fmtInt(activeTotal)}
          // The tile links to exactly the statuses it counted, so the
          // board it opens shows the same number; zero links nowhere (a
          // drill arrow into an empty set is an affordance that lies, and
          // boardHref([]) opens the whole board unfiltered).
          href={
            activeTotal > 0
              ? boardHref(derived.active.map((r) => r.status))
              : undefined
          }
          caption="Open status on your board."
        />
        <Metric
          label="Offers"
          value={fmtInt(derived.offers)}
          href={
            derived.offers > 0 ? boardHref(['Offer', 'Accepted']) : undefined
          }
          live={derived.offersOutstanding > 0}
          caption={
            derived.offers === 0
              ? 'None logged yet.'
              : derived.offersOutstanding > 0 && derived.accepted > 0
                ? `${derived.offersOutstanding} on the table, ${derived.accepted} accepted.`
                : derived.offersOutstanding > 0
                  ? 'Still on the table.'
                  : 'Accepted.'
          }
        />
        <Metric
          label="Rejections"
          value={fmtInt(derived.rejections)}
          href={
            derived.rejectedStatuses.length > 0
              ? boardHref(derived.rejectedStatuses)
              : undefined
          }
          caption="Marked rejected on your board."
        />
        <Metric
          label="Withdrawn"
          value={fmtInt(derived.withdrawn)}
          href={boardHref(['No Longer Interested'])}
          caption="Marked No Longer Interested by you."
        />
      </Band>

      <div className="mt-4 grid items-start gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          {staleFailed && (
            <Panel>
              <LoadState state="error" noun="the gone-quiet list" />
            </Panel>
          )}
          {stale !== null && stale.length > 0 && (
            <Panel flush>
              <PanelHead
                flush
                title="Gone quiet"
                description="Your oldest applications whose board status is still open. A reply that came by mail may not be on the board yet; check before a follow-up."
              />
              <Ledger minW={420}>
                <LedgerHead>
                  <Th>Company</Th>
                  {staleStatuses.length > 1 && <Th>Status</Th>}
                  <Th right>Applied</Th>
                  <Th right>Waiting</Th>
                </LedgerHead>
                <tbody>
                  {stale.map((r) => {
                    const days = daysSince(r.date_applied!)
                    return (
                      <Tr key={r.job_id}>
                        <Td className="max-w-[220px]">
                          <div className="truncate text-[var(--x-ink)]">
                            {r.company}
                          </div>
                          <div className="truncate text-xs text-[var(--x-slate)]">
                            {r.title}
                          </div>
                        </Td>
                        {staleStatuses.length > 1 && (
                          <Td className="text-xs">{r.status}</Td>
                        )}
                        <Td num nowrap muted>
                          {/* fmtDate does the local-midnight pin itself;
                              hand-writing it here was its third copy. */}
                          {fmtDate(r.date_applied)}
                        </Td>
                        <Td num nowrap className="text-xs">
                          {days === null ? '' : `${days} days`}
                        </Td>
                      </Tr>
                    )
                  })}
                </tbody>
              </Ledger>
              <p className="px-4 py-2 text-xs text-[var(--x-ash)]">
                Update their status on the{' '}
                <Link
                  href={boardHref(
                    staleStatuses.length > 0
                      ? staleStatuses
                      : [...activeStatuses],
                  )}
                  className={`text-[var(--x-ink)] ${quietLink}`}
                >
                  Board
                </Link>{' '}
                once you hear back.
              </p>
            </Panel>
          )}

          <Panel flush>
            <PanelHead
              flush
              title="Board status"
              description={
                <>
                  Where your in-play applications sit according to the status
                  you set on the board.{' '}
                  <Hint text="The pipeline page derives its own stage from matched mail instead, so the two can disagree. Click a status to see those rows.">
                    details
                  </Hint>
                </>
              }
            />
            {derived.active.length === 0 ? (
              <EmptyText>
                Nothing in play. Set statuses on the Board as you apply.
              </EmptyText>
            ) : (
              <Ledger>
                <tbody>
                  {derived.active.map((r) => (
                    <Tr key={r.status} dense>
                      <Td>
                        <Link
                          href={boardHref([r.status])}
                          // quietLink at REST: hover-only affordance is a
                          // link that does not exist on a phone.
                          className={quietLink}
                        >
                          {r.status}
                        </Link>
                      </Td>
                      <Td num>{r.count}</Td>
                      <Td num className="w-16 text-xs text-[var(--x-ash)]">
                        {activeTotal > 0
                          ? `${Math.round((r.count / activeTotal) * 100)}%`
                          : ''}
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Ledger>
            )}
          </Panel>

          {(funnel !== null || funnelFailed) && (
            <Panel flush>
              <PanelHead
                flush
                title="Funnel"
                description="How far applications actually get, measured from matched mail rather than board statuses."
              />
              {funnelFailed || funnel === null ? (
                <LoadState state="error" noun="your funnel" />
              ) : (
                <>
                  <Ledger>
                    <tbody>
                      {funnel.overall.stages.map((st) => (
                        <Tr key={st.stage} dense>
                          <Td>{humanize(st.stage)}</Td>
                          {/* Counts, never a percentage: the endpoint ships
                              reached/of instead of a rate on purpose, and
                              dividing them here would re-create the worse
                              number this panel replaces. */}
                          <Td num className="text-[var(--x-slate)]">
                            {st.reached} of {st.of}
                          </Td>
                        </Tr>
                      ))}
                    </tbody>
                  </Ledger>
                  <div className="space-y-2 px-4 py-3">
                    {funnel.overall.below_sample_floor && (
                      <Signal hedged>
                        {funnel.overall.applications} applications is under the
                        floor of {funnel.min_sample}, so these are counts to
                        read, not rates to conclude from.
                      </Signal>
                    )}
                    {funnel.excluded_stages.map((ex) => (
                      <p
                        key={ex.stage}
                        className="text-[11px] leading-relaxed text-[var(--x-ash)]"
                      >
                        {humanize(ex.stage)} is not counted: {ex.reason}.
                      </p>
                    ))}
                  </div>
                </>
              )}
            </Panel>
          )}
        </div>

        <Panel flush>
          <PanelHead
            flush
            title="By source"
            description="Which boards you actually apply from; a low rate means a source adds noise."
          />
          <Ledger>
            <LedgerHead>
              <Th sortKey="source" sort={sourceSort} onSort={setSourceSort}>
                Source
              </Th>
              <Th
                right
                sortKey="total"
                sort={sourceSort}
                onSort={setSourceSort}
                defaultDir="desc"
              >
                Tracked
              </Th>
              <Th
                right
                sortKey="applied"
                sort={sourceSort}
                onSort={setSourceSort}
                defaultDir="desc"
              >
                Applied
              </Th>
              <Th right>Rate</Th>
            </LedgerHead>
            <tbody>
              {/* Largest first, top slice by default: subscription
                  breadth reaches hundreds of sources now, and the long
                  tail of one-job rows buried the boards that matter. */}
              {sortRows(
                [...stats.by_source],
                sourceSort ?? { key: 'total', dir: 'desc' },
                (r, key) => r[key as 'source' | 'total' | 'applied'],
              )
                .slice(0, sourceLimit)
                .map((s) => (
                  <Tr key={s.source} dense>
                    <Td mono>{s.source}</Td>
                    <Td num>{fmtInt(s.total)}</Td>
                    <Td num>{fmtInt(s.applied)}</Td>
                    <Td num>
                      {/* Below the sample floor no rate was measured, and
                        absence renders nothing: the counts sit in the two
                        columns beside this one, so "3 of 7" here would
                        print them twice and a percentage would invite a
                        conclusion seven rows cannot carry. */}
                      {s.total >= RATE_SAMPLE_FLOOR
                        ? `${Math.round((s.applied / s.total) * 100)}%`
                        : ''}
                    </Td>
                  </Tr>
                ))}
            </tbody>
          </Ledger>
          {stats.by_source.length > 15 && (
            <div className="border-t border-[var(--x-hair)] px-4 py-2">
              {/* Incremental, not all-at-once: "show all" mounted the
                  whole 751-row tail in one render. */}
              <button
                type="button"
                className={`text-xs ${quietLink}`}
                onClick={() =>
                  setSourceLimit((n) =>
                    n >= stats.by_source.length ? 15 : n + 100,
                  )
                }
              >
                {sourceLimit >= stats.by_source.length
                  ? 'Show the top 15'
                  : `Show more (${fmtInt(Math.min(sourceLimit + 100, stats.by_source.length))} of ${fmtInt(stats.by_source.length)})`}
              </button>
            </div>
          )}
        </Panel>
      </div>

      <Panel className="mt-4">
        <PanelHead
          title="Applications per week"
          description="Your pace over time; gaps are weeks with no applications."
        />
        <WeeklyChart data={stats.applied_by_week} />
      </Panel>
    </div>
  )
}
