'use client'

import { useCallback, useEffect, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { ExternalLink, RotateCw } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  ConnectionFooter,
  ConnectionRows,
  EmptyText,
  ExtLink,
  Ledger,
  LedgerHead,
  Notice,
  PageHeader,
  Panel,
  RefreshButton,
  Signal,
  SubLine,
  Spin,
  SwitchRow,
  Td,
  Th,
  Tr,
  quietLink,
  useConnection,
} from '@/app/admin/ui/kit'
import { fmtDate, fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import {
  getJobOptions,
  listRecommendations,
  rebuildRecommendations,
  listSimilarPostings,
  patchJob,
} from '@/lib/jobs/tracker/client'
import { TrackerApiError } from '@/lib/jobs/tracker/types'
import type {
  ConnectionPageInfo,
  JobPatch,
  Recommendation,
  RecommendationCopy,
  RecommendationsPage,
  SimilarPosting,
  TasteModel,
} from '@/lib/jobs/tracker/types'
import { JobDetailDrawer } from '@/app/(tracker)/components/job-detail-drawer'
import { asListError } from '@/app/(tracker)/components/list-error'
import { useTakenOff } from '@/app/(tracker)/components/taken-off'
import {
  appliedStatus,
  notForMeStatus,
  payLabel,
  shareLabel,
  topShareLabel,
} from './rank'

/** Locations, posted date and pay on one muted line, absent parts dropped. */
function factsLine(p: {
  locations: string[]
  posted: string | null
  pay: Recommendation['pay']
}): string {
  return [
    p.locations.join('; '),
    p.posted ? `Posted ${fmtDate(p.posted)}` : '',
    payLabel(p.pay),
  ]
    .filter(Boolean)
    .join(' · ')
}

/** Why nothing is ranked while the instance embeds no postings: the list
 * says so in `unavailable`, its other reads refuse with 409 EMBEDDINGS_OFF. */
const EMBEDDINGS_OFF =
  'Embeddings are off on this instance, so there is nothing to rank. An administrator can turn them on.'

function isEmbeddingsOff(e: unknown): boolean {
  return e instanceof TrackerApiError && e.code === 'EMBEDDINGS_OFF'
}

/** "More like this": its own read, with its own four states. */
function SimilarList({ jobId }: { jobId: number }) {
  const [nodes, setNodes] = useState<SimilarPosting[]>([])
  const [pageInfo, setPageInfo] = useState<ConnectionPageInfo | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'off' | 'error'>(
    'loading',
  )
  const [error, setError] = useState<string | null>(null)
  const [after, setAfter] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let stale = false
    setState('loading')
    setError(null)
    listSimilarPostings(jobId, { after })
      .then((r) => {
        if (stale) return
        setNodes((prev) => (after ? [...prev, ...r.nodes] : r.nodes))
        setPageInfo(r.page_info)
        setState('ok')
      })
      .catch((e: unknown) => {
        if (stale) return
        if (isEmbeddingsOff(e)) {
          setState('off')
          return
        }
        setError(e instanceof Error ? e.message : null)
        setState('error')
      })
    return () => {
      stale = true
    }
  }, [jobId, after, attempt])

  return (
    <div className="py-2">
      {nodes.length > 0 && (
        <ul className="space-y-2">
          {nodes.map((s) => (
            <li key={s.job_id}>
              <ExtLink href={s.url} className={`text-sm ${quietLink}`}>
                {s.title}
              </ExtLink>
              <span className="ml-2 text-xs text-[var(--x-slate)]">
                {s.company} · {shareLabel(s.similarity)} similar
              </span>
              <SubLine>{factsLine(s)}</SubLine>
            </li>
          ))}
        </ul>
      )}
      {state === 'loading' && (
        <SubLine className="mt-2">Finding similar postings…</SubLine>
      )}
      {state === 'ok' && nodes.length === 0 && (
        <SubLine className="mt-2">
          No other recent posting you have not touched is close to this one.
        </SubLine>
      )}
      {state === 'off' && <SubLine className="mt-2">{EMBEDDINGS_OFF}</SubLine>}
      {state === 'error' && (
        <div className="mt-2 flex flex-wrap items-center gap-2" role="alert">
          <SubLine tone="danger">
            Could not load similar postings{error ? `: ${error}` : '.'}
          </SubLine>
          <Btn size="sm" onClick={() => setAttempt((a) => a + 1)}>
            Retry
          </Btn>
        </div>
      )}
      {state === 'ok' && pageInfo?.has_next_page && (
        <Btn
          size="sm"
          className="mt-2"
          onClick={() => setAfter(pageInfo.end_cursor)}
        >
          Show more
        </Btn>
      )}
    </div>
  )
}

/** Inline text that opens a job in the drawer: a button, since it acts. */
function OpenJob({
  jobId,
  onOpen,
  className,
  children,
}: {
  jobId: number
  onOpen: (jobId: number) => void
  className?: string
  children: React.ReactNode
}) {
  return (
    <button
      type="button"
      onClick={() => onOpen(jobId)}
      className={`text-left ${quietLink} ${className ?? ''}`}
    >
      {children}
    </button>
  )
}

/** "Also listed N more times": the job's other listings, folded in. */
function CopiesList({ copies }: { copies: RecommendationCopy[] }) {
  const [open, setOpen] = useState(false)
  const n = copies.length
  return (
    <div className="mt-1">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={`text-xs text-[var(--x-slate)] ${quietLink}`}
      >
        Also listed {n === 1 ? 'once more' : `${n} more times`}
      </button>
      {open && (
        <ul className="mt-1 space-y-1 border-l border-[var(--x-hair)] pl-3">
          {copies.map((c) => (
            <li key={c.job_id} className="text-xs text-[var(--x-slate)]">
              <ExtLink
                href={c.url}
                className={`text-[var(--x-ink)] ${quietLink}`}
              >
                {c.title}
              </ExtLink>{' '}
              at {c.company}
              {c.locations.length > 0 && ` · ${c.locations.join('; ')}`}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/**
 * Where a row is in the apply step. `opened`: the person followed Apply to
 * the posting, where the extension fills the form and tracks it on their
 * board, so the row asks whether they applied rather than assuming it.
 */
type ApplyStep = 'idle' | 'opened'

function RecommendationRow({
  rec,
  applied,
  notForMe,
  busy,
  error,
  step,
  expanded,
  onApplyOpened,
  onApplyDismissed,
  onStatus,
  onToggle,
  onOpen,
}: {
  rec: Recommendation
  /** The served status "Mark applied" writes; null disables it. */
  applied: string | null
  /** The served "Not For Me" status; null (not served) drops the button. */
  notForMe: string | null
  busy: boolean
  error: string | undefined
  step: ApplyStep
  expanded: boolean
  onApplyOpened: () => void
  onApplyDismissed: () => void
  onStatus: (status: string) => void
  onToggle: () => void
  /** Open a job (this one, or the application it resembles) in the drawer. */
  onOpen: (jobId: number) => void
}) {
  const filterNote =
    rec.filter === 'kept'
      ? 'kept by your filter'
      : rec.filter === 'unchecked'
        ? 'not checked by your filter yet'
        : ''
  return (
    <>
      <Tr>
        <Td num nowrap className="py-3 align-top max-sm:text-left">
          {topShareLabel(rec.match)}
        </Td>
        <Td className="py-3 align-top">
          <OpenJob
            jobId={rec.job_id}
            onOpen={onOpen}
            className="text-[var(--x-ink)]"
          >
            {rec.title}
          </OpenJob>
          <span className="block text-sm text-[var(--x-slate)]">
            {rec.company}
          </span>
          <SubLine>
            {[factsLine(rec), filterNote].filter(Boolean).join(' · ')}
          </SubLine>
          {rec.like && (
            <Signal>
              {rec.applied_copy
                ? 'You applied to a copy: '
                : 'Like your application to '}
              <OpenJob jobId={rec.like.job_id} onOpen={onOpen}>
                {rec.like.title} at {rec.like.company}
              </OpenJob>
            </Signal>
          )}
          {rec.copies.length > 0 && <CopiesList copies={rec.copies} />}
          {error && (
            <SubLine tone="danger" className="mt-1">
              {error}
            </SubLine>
          )}
        </Td>
        <Td className="py-3 align-top">
          {step === 'opened' ? (
            <div
              className="flex flex-wrap items-center gap-2 sm:justify-end"
              role="group"
              aria-label={`Did you apply to ${rec.title} at ${rec.company}?`}
            >
              <span className="text-xs text-[var(--x-slate)]">
                {busy ? 'Saving to your board…' : 'Applied?'}
              </span>
              <Btn
                size="sm"
                disabled={busy || applied === null}
                onClick={() => applied && onStatus(applied)}
              >
                Mark applied
              </Btn>
              <Btn
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={onApplyDismissed}
              >
                Not yet
              </Btn>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-1 sm:justify-end">
              {/* The one action that moves the search forward: the posting,
                  where the extension fills the form and puts it on the
                  board. A link, so it opens in a tab like any posting. */}
              <a
                href={rec.url}
                target="_blank"
                rel="noopener noreferrer"
                onClick={onApplyOpened}
                className="inline-flex h-7 items-center gap-1.5 rounded border border-[var(--x-rule)] bg-[var(--x-card)] px-2 text-xs whitespace-nowrap text-[var(--x-ink)] transition-colors hover:border-[var(--x-ash)] hover:bg-[var(--x-wash)] [@media(hover:none)]:h-9 [@media(hover:none)]:px-2.5"
              >
                Apply
                <ExternalLink
                  className="h-3 w-3 text-[var(--x-ash)]"
                  strokeWidth={1.5}
                  aria-hidden
                />
                <span className="sr-only">
                  {' '}
                  to {rec.title} at {rec.company} (opens the posting)
                </span>
              </a>
              {notForMe && (
                <Btn
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => onStatus(notForMe)}
                >
                  Not for me
                </Btn>
              )}
              <Btn
                size="sm"
                variant="ghost"
                aria-expanded={expanded}
                onClick={onToggle}
              >
                {expanded ? 'Hide similar' : 'Similar'}
              </Btn>
            </div>
          )}
        </Td>
      </Tr>
      {expanded && (
        <Tr>
          <Td colSpan={3} className="bg-[var(--x-wash)] sm:pl-28">
            <SimilarList jobId={rec.job_id} />
          </Td>
        </Tr>
      )}
    </>
  )
}

/**
 * Where the ranking stands, above the list it explains: the model behind
 * it, a fit under way, a fit that failed, and the way to fit again. Above,
 * not below: the list grows as it is scrolled, so nothing after it can be
 * reached.
 */
function RankingStatus({
  model,
  training,
  fitFailed,
  rebuilding,
  onRebuild,
}: {
  model: TasteModel | null
  training: boolean
  fitFailed: string | null
  rebuilding: boolean
  onRebuild: () => void
}) {
  return (
    <div className="mb-3 flex flex-wrap items-start justify-between gap-x-4 gap-y-2 rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)] px-4 py-3">
      <div className="min-w-0 flex-1 basis-80 space-y-1">
        {model ? (
          <Signal
            evidence={`held-out ROC AUC ${model.held_out_roc_auc.toFixed(2)}`}
          >
            Ranked by a model fitted {fmtDateTime(model.trained_at)} from{' '}
            {fmtInt(model.applied)} applications.{' '}
            {shareLabel(model.held_out_in_top_share)} of held-out applications
            rank in the top {shareLabel(model.top_share)}.
          </Signal>
        ) : (
          <Signal>No taste model yet.</Signal>
        )}
        {/* Announced as it changes: the fit runs without the reader. */}
        <div role="status">
          {training && (
            <SubLine className="flex items-center gap-1.5">
              <Spin className="h-3 w-3" /> Ranking your postings… a fit takes a
              minute or two, and this page updates when it lands.
            </SubLine>
          )}
          {fitFailed && !training && (
            <SubLine tone="warn">
              The last fit failed: {fitFailed}.
              {model ? ' This ranking is from the fit before it.' : ''}
            </SubLine>
          )}
        </div>
      </div>
      {/* Free: the fit is a local regression on stored embeddings, so it
          asks for no confirmation. One at a time, so it waits out a fit
          already under way. */}
      <Btn
        size="sm"
        disabled={training || rebuilding}
        onClick={onRebuild}
        title="Fit your taste model again from your applications now, rather than at tomorrow's scheduled fit"
      >
        <RotateCw
          className={`h-3.5 w-3.5 ${training || rebuilding ? 'animate-spin' : ''}`}
          strokeWidth={1.5}
          aria-hidden
        />
        Rebuild ranking
      </Btn>
    </div>
  )
}

/** How often a page waiting on a fit asks whether it has landed. */
const POLL_MS = 5000

export default function ForYouPage() {
  // "Only what my filter kept" lives in the URL, like the other tracker
  // pages' view state, so it survives a reload and can be shared.
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  const keptOnly = params.get('kept') === '1'

  const [forbidden, setForbidden] = useState(false)
  // The ranking was recomputed since the cursor in hand was minted, so the
  // order it pointed into is gone: read from the top again, and say so.
  const [restartPending, setRestartPending] = useState(false)
  const [restarted, setRestarted] = useState(false)

  const list = useConnection<Recommendation, RecommendationsPage>({
    query: JSON.stringify(['for-you', keptOnly]),
    nodeKey: (r) => r.job_id,
    fetchPage: async (after, first) => {
      try {
        return await listRecommendations({ after, first }, keptOnly)
      } catch (e) {
        if (e instanceof TrackerApiError && e.status === 403) setForbidden(true)
        if (
          after !== null &&
          e instanceof TrackerApiError &&
          e.code === 'INVALID_CURSOR'
        )
          setRestartPending(true)
        throw asListError(e)
      }
    },
  })
  const { refresh } = list
  useEffect(() => {
    if (!restartPending) return
    setRestartPending(false)
    setRestarted(true)
    refresh()
  }, [restartPending, refresh])

  const setKeptOnly = useCallback(
    (next: boolean) => {
      const q = new URLSearchParams(params.toString())
      if (next) q.set('kept', '1')
      else q.delete('kept')
      const qs = q.toString()
      setRestarted(false)
      router.push(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [params, pathname, router],
  )

  const [statuses, setStatuses] = useState<string[] | null>(null)
  const [statusesFailed, setStatusesFailed] = useState(false)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [rowErrors, setRowErrors] = useState<Record<number, string>>({})
  const [opened, setOpened] = useState<Set<number>>(new Set())
  const [expanded, setExpanded] = useState<Set<number>>(new Set())
  const [drawerJob, setDrawerJob] = useState<string | null>(null)
  // Rows this visit took off the list: the served total counts them until
  // the next read, so the header subtracts them rather than going stale.
  const [removed, remove] = useTakenOff(list.page)

  const loadStatuses = useCallback(() => {
    setStatusesFailed(false)
    getJobOptions()
      .then((o) => setStatuses(o.statuses))
      .catch(() => setStatusesFailed(true))
  }, [])
  useEffect(loadStatuses, [loadStatuses])

  const applied = appliedStatus(statuses)
  const notForMe = notForMeStatus(statuses)

  const { update, nodes } = list
  const drop = useCallback(
    (jobId: number) => {
      // Read from the rendered rows, not from a flag set inside the
      // updater: React may run an updater after this function returns.
      if (!nodes.some((n) => n.job_id === jobId)) return
      update((rows) => rows.filter((n) => n.job_id !== jobId))
      remove()
    },
    [nodes, update, remove],
  )

  const toggleIn = (
    set: React.Dispatch<React.SetStateAction<Set<number>>>,
    id: number,
    on: boolean,
  ) =>
    set((prev) => {
      const next = new Set(prev)
      if (on) next.add(id)
      else next.delete(id)
      return next
    })

  const writeStatus = useCallback(
    async (rec: Recommendation, status: string) => {
      setBusyId(rec.job_id)
      setRowErrors((prev) => {
        const rest = { ...prev }
        delete rest[rec.job_id]
        return rest
      })
      try {
        // Served, not chosen: the board's own status writes cast the same way.
        const res = await patchJob(String(rec.job_id), {
          status: status,
        })
        const dated =
          status === applied ? res.autofilled?.date_applied : undefined
        toast.success(
          `${rec.title} at ${rec.company} is on your board as ${
            res.autofilled?.status ?? status
          }${dated ? `, applied ${fmtDate(dated)}` : ''}.`,
        )
        // Touched now, so it no longer belongs on this page.
        drop(rec.job_id)
      } catch (e) {
        setRowErrors((prev) => ({
          ...prev,
          [rec.job_id]: `Not saved: ${
            e instanceof Error ? e.message : 'the board did not take it'
          }`,
        }))
      } finally {
        setBusyId(null)
      }
    },
    [applied, drop],
  )

  // A status set from the drawer touches the posting just as the row's
  // own buttons do, so it leaves the list the same way.
  const onRowPatched = useCallback(
    (id: string, patch: JobPatch) => {
      if (!patch.status && !patch.hidden) return
      drop(Number(id))
    },
    [drop],
  )

  // A rebuild asked for and not yet answered; after it answers, the
  // served `training` carries the state.
  const [rebuilding, setRebuilding] = useState(false)
  const rebuild = useCallback(() => {
    setRebuilding(true)
    rebuildRecommendations()
      .catch((e: unknown) => {
        // One already under way is the state the page wants anyway, and
        // embeddings switched off since the list was read is said by the
        // list read again below, not as a failed rebuild.
        if (
          !(e instanceof TrackerApiError && e.code === 'FIT_RUNNING') &&
          !isEmbeddingsOff(e)
        )
          toast.error(
            `Could not rebuild your ranking${e instanceof Error && e.message ? `: ${e.message}` : '.'}`,
          )
      })
      .finally(() => {
        setRebuilding(false)
        setRestarted(false)
        refresh()
      })
  }, [refresh])

  const envelope = list.page
  const model = envelope?.model ?? null
  const training = envelope?.training ?? false
  const fitFailed = envelope?.fit_failed ?? null
  const ready = list.status === 'ready'
  // Nothing is fitted or ranked, so none of the states below applies.
  const embeddingsOff = ready && !!envelope?.unavailable
  // Nothing to show yet because work is under way: a model being fitted,
  // or, with a model, the ranking being computed after a fit.
  const computing =
    ready && !embeddingsOff && !fitFailed && training && list.nodes.length === 0
  const noModel =
    ready && !embeddingsOff && model === null && !training && !fitFailed
  const failedWithoutModel = ready && model === null && !!fitFailed
  const listed =
    !forbidden && !embeddingsOff && (!ready || (model !== null && !computing))
  const total = list.total === null ? null : Math.max(0, list.total - removed)

  // While a fit or the ranking after it is under way, ask the server how it
  // stands, without touching the rows being read; read the list again only
  // once it has landed.
  useEffect(() => {
    if (!training) return
    const timer = window.setInterval(() => {
      listRecommendations({ after: null, first: 1 }, keptOnly)
        .then((r) => {
          if (!r.training) {
            setRestarted(false)
            refresh()
          }
        })
        // A probe that fails is asked again on the next tick.
        .catch(() => {})
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [training, keptOnly, refresh])

  return (
    <div>
      <PageHeader
        title="For you"
        count={ready && model && total !== null ? fmtInt(total) : null}
        description="Recent postings you have not touched, best match first. Apply opens the posting, where the extension fills the form and puts it on your board."
        actions={
          !forbidden && (
            <>
              <SwitchRow
                checked={keptOnly}
                onChange={setKeptOnly}
                label="Only what my filter kept"
              />
              <RefreshButton
                onClick={() => {
                  setRestarted(false)
                  list.refresh()
                }}
                loading={list.refreshing}
              />
            </>
          )
        }
      />

      {forbidden && (
        <Notice>
          Only administrators can use this page. It ranks postings across the
          whole catalog, beyond your own board.
        </Notice>
      )}

      {!forbidden && embeddingsOff && <Notice>{EMBEDDINGS_OFF}</Notice>}

      {!forbidden && ready && !embeddingsOff && (
        <RankingStatus
          model={model}
          training={training}
          fitFailed={fitFailed}
          rebuilding={rebuilding}
          onRebuild={rebuild}
        />
      )}

      {(computing || noModel || failedWithoutModel) && (
        <EmptyText>
          {computing
            ? 'Ranking your postings… They appear here when the fit and the ranking after it land.'
            : failedWithoutModel
              ? 'No ranking yet: the fit failed. Rebuild ranking tries again.'
              : 'No ranking yet. Rebuild ranking fits one from your applications.'}
        </EmptyText>
      )}

      {listed && (
        <>
          {restarted && (
            <Notice className="mb-3">
              Your ranking was recomputed while you were reading, so the list
              started again from the top.
            </Notice>
          )}
          {statusesFailed && (
            <Notice
              tone="warn"
              className="mb-3"
              actions={<Btn onClick={loadStatuses}>Retry</Btn>}
            >
              Could not load your board&apos;s statuses, so Mark applied and Not
              for me are unavailable.
            </Notice>
          )}
          <Panel flush>
            <Ledger minW={720} stack busy={list.switching}>
              <LedgerHead>
                <Th className="w-28" right>
                  Match
                </Th>
                <Th>Posting</Th>
                <Th className="w-64" right>
                  <span className="sr-only">Actions</span>
                </Th>
              </LedgerHead>
              <tbody>
                {list.nodes.map((rec) => (
                  <RecommendationRow
                    key={rec.job_id}
                    rec={rec}
                    applied={applied}
                    notForMe={notForMe}
                    busy={busyId === rec.job_id}
                    error={rowErrors[rec.job_id]}
                    step={opened.has(rec.job_id) ? 'opened' : 'idle'}
                    expanded={expanded.has(rec.job_id)}
                    onApplyOpened={() => toggleIn(setOpened, rec.job_id, true)}
                    onApplyDismissed={() =>
                      toggleIn(setOpened, rec.job_id, false)
                    }
                    onStatus={(status) => writeStatus(rec, status)}
                    onToggle={() =>
                      toggleIn(
                        setExpanded,
                        rec.job_id,
                        !expanded.has(rec.job_id),
                      )
                    }
                    onOpen={(id) => setDrawerJob(String(id))}
                  />
                ))}
                <ConnectionRows list={list} cells={['num', 'wide', 'text']} />
              </tbody>
            </Ledger>
            <ConnectionFooter
              list={list}
              noun="postings"
              empty={
                keptOnly
                  ? 'None of your recent postings has been kept by every filter you have on. Turn off "Only what my filter kept" to see the rest.'
                  : 'No recent postings left to rank. Postings already on your board do not appear here.'
              }
            />
          </Panel>
        </>
      )}
      <JobDetailDrawer
        jobId={drawerJob}
        onClose={() => setDrawerJob(null)}
        onRowPatched={onRowPatched}
      />
    </div>
  )
}
