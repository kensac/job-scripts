'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { Play, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import Link from 'next/link'
import {
  Btn,
  ConfirmBtn,
  EmptyText,
  LiveBadge,
  LoadState,
  PageHeader,
  Panel,
  PanelHead,
  quietLink,
  Skeleton,
  SubLine,
  SwitchRow,
} from '@/app/admin/ui/kit'
import { useTracker } from '../../components/shell'
import { CriteriaEditor } from './criteria'
import { FilterEditor } from './editor'
import { PresetsPanel } from './presets'
import { RunStatus } from './run-status'
import { useCentrifugoSubscription } from '@/hooks/useCentrifugo'
import {
  getUserChannelToken,
  type TaskEvent,
} from '@/lib/jobs/tracker/realtime'
import {
  deleteFilter,
  getSettings,
  getTask,
  listFilterPresets,
  getJobOptions,
  listFiltersView,
  listSources,
  runAllFilters,
  runFilter,
  updateFilter,
} from '@/lib/jobs/tracker/client'
import {
  isInflight,
  type FilterPreset,
  type InflightTask,
  type JobFilter,
  type RunAdmission,
  type RunBlocked,
  type TaskInfo,
  type TrackerSettings,
} from '@/lib/jobs/tracker/types'

/**
 * The sentence for a refused start. The API answers 402 for a missing
 * key, a missing model or a spent budget with its own actionable
 * sentence, and 409 IN_PROGRESS naming the run in the way; the server's
 * words win, and these fallbacks cover an older deploy that sends a code
 * alone. The refusal is authoritative over whatever the list said.
 */
function refusalSentence(e: unknown): string | null {
  const err = e as { code?: string; message?: string } | null
  const served =
    err?.message && !/^request failed/.test(err.message) ? err.message : null
  switch (err?.code) {
    case 'NO_API_KEY':
      return (
        served ??
        'No AI key is active for your account. Add your own OpenAI key under AI & keys.'
      )
    case 'NO_MODEL':
      return (
        served ??
        'No model is available for your account; choose one under AI & keys.'
      )
    case 'BUDGET_EXCEEDED':
      return (
        served ??
        'The shared AI budget for the past seven days is used up. Add your own OpenAI key under AI & keys to run without the cap.'
      )
    default:
      return null
  }
}

/** One numbered step in the evaluation pipeline. */
function Step({
  n,
  title,
  hint,
  children,
}: {
  n: number
  title: string
  hint: string
  children?: React.ReactNode
}) {
  return (
    <li className="flex gap-3">
      <span className="mt-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-[var(--x-hair)] bg-[var(--x-wash)] text-xs text-[var(--x-slate)] tabular-nums">
        {n}
      </span>
      <div className="min-w-0 flex-1 pb-4">
        <span className="text-sm text-[var(--x-ink)]">{title}</span>
        <SubLine>{hint}</SubLine>
        {children && <div className="mt-2">{children}</div>}
      </div>
    </li>
  )
}

// The kit's quiet dotted treatment (accent-solid predates the law).
const QUIET_LINK = `text-xs text-[var(--x-ink)] ${quietLink}`

/**
 * The user's AI filters. Editing happens inline in the filter's own card.
 * Saving re-evaluates the board in the background; progress comes from the
 * realtime user channel (no polling), with a single fetch to seed state.
 */
export default function FiltersPage() {
  const { userId, isAdmin } = useTracker()
  const [filters, setFilters] = useState<JobFilter[]>([])
  // Initialised to [], so a failed fetch is indistinguishable from a real
  // empty list unless the failure is recorded. It was not, and the empty
  // state below tells someone their postings come through unfiltered.
  const [filtersFailed, setFiltersFailed] = useState(false)
  const [presets, setPresets] = useState<FilterPreset[]>([])
  // The settings read the criteria editor starts from; null until it
  // lands, and the editor is withheld until it does.
  const [settings, setSettings] = useState<TrackerSettings | null>(null)
  const [criteriaFailed, setCriteriaFailed] = useState(false)
  const [sponsorshipBypass, setSponsorshipBypass] = useState<boolean | null>(
    null,
  )
  const [sourceCount, setSourceCount] = useState<number | null>(null)
  // Editor state: editingId is a filter id, or 'new' for a fresh filter.
  const [editingId, setEditingId] = useState<string | null>(null)
  const [expandedPrompts, setExpandedPrompts] = useState<Set<string>>(new Set())
  // Bumped by every Edit or New filter, so the editor starts over.
  const [editorKey, setEditorKey] = useState(0)
  const [task, setTask] = useState<TaskInfo | null>(null)
  const [blocked, setBlocked] = useState<RunBlocked>(null)
  // The server's admission for run-all (job-scripts #476), re-read with
  // the list; null on an API that does not say.
  const [runAllAdmission, setRunAllAdmission] = useState<RunAdmission | null>(
    null,
  )
  const [blockedMessage, setBlockedMessage] = useState<string | null>(null)
  // The filter the blocked banner is about, so a deferred save can offer
  // to run that one now.
  const [blockedFilterId, setBlockedFilterId] = useState<
    string | number | null
  >(null)

  // Seed the banner once; live events carry it from there. No polling.
  const watchTask = useCallback((taskId: string | null) => {
    if (!taskId) return
    getTask(taskId)
      .then((t) => {
        // A fast run can be finished before this seed lands, and then no
        // further event ever arrives; a terminal snapshot must not open
        // a banner nothing will close.
        if (
          t.status === 'done' ||
          t.status === 'failed' ||
          t.status === 'cancelled'
        ) {
          if (t.status === 'done') {
            toast.success('Your board is up to date with the new filters.')
          }
          return
        }
        setTask(t)
      })
      .catch(() => {})
  }, [])

  const {
    data: taskEvent,
    state: subState,
    gaps: liveGaps,
  } = useCentrifugoSubscription<TaskEvent>(
    userId !== null ? `jobtracker:user.${userId}` : null,
    { getToken: getUserChannelToken },
  )
  // The done-banner timer lives in a ref, NOT in effect cleanup: the
  // user channel carries every task of the user's, so any unrelated
  // event inside the 2.5s would cancel a cleanup timer and leave the
  // banner (and the disabled Re-run button) up forever.
  const doneTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => {
    return () => {
      if (doneTimerRef.current) clearTimeout(doneTimerRef.current)
    }
  }, [])
  // The banner and the buttons follow the SERVER's task (job-scripts
  // #402): the list serves run_all_task and each filter's task, and
  // events are matched by subject (kind run_all_filters; kind run_filter
  // plus filter_id), never by a remembered task id, so a run started in
  // another tab or before a reload lands here on its own. An event from
  // an older API without a kind falls back to the id it carries.
  const asInfo = (t: {
    id: string
    status: string
    progress: { done: number; total: number; label?: string } | null
  }): TaskInfo => ({
    id: String(t.id),
    status: t.status as TaskInfo['status'],
    progress: t.progress
      ? {
          done: t.progress.done,
          total: t.progress.total,
          label: t.progress.label ?? '',
        }
      : null,
  })
  useEffect(() => {
    const t = taskEvent?.task
    if (!t) return
    const isRunAll =
      t.kind === 'run_all_filters' ||
      (t.kind === undefined && task !== null && task.id === String(t.id))
    if (t.kind === 'run_filter' && t.filter_id !== undefined) {
      // One filter's run: the row shows it and the list reloads at the end,
      // and at the START too, so the admission the server computes
      // (which other runs this one blocks) lands here, another tab's
      // start included.
      const terminal =
        t.status === 'done' || t.status === 'failed' || t.status === 'cancelled'
      const known = filters.find((f) => String(f.id) === String(t.filter_id))
      if (!terminal && !isInflight(known?.task)) reloadFilters()
      setFilters((prev) =>
        prev.map((f) =>
          String(f.id) === String(t.filter_id)
            ? { ...f, task: terminal ? null : (t as InflightTask) }
            : f,
        ),
      )
      if (terminal) {
        const name = known?.name
        if (t.status === 'done')
          toast.success(
            `${name ? `"${name}"` : 'The filter'} finished running.`,
          )
        else
          toast.error(
            `${name ? `"${name}"` : 'The filter'} run ${t.status}${t.error ? `: ${t.error}` : ''}.`,
          )
        reloadFilters()
      }
      return
    }
    if (!isRunAll) return
    if (t.status === 'done') {
      if (task?.status === 'done') return // already handled; don't re-toast
      toast.success('Your board is up to date with the new filters.')
      if (doneTimerRef.current) clearTimeout(doneTimerRef.current)
      doneTimerRef.current = setTimeout(() => {
        doneTimerRef.current = null
        setTask(null)
      }, 2500)
      setTask({ ...asInfo(t), status: 'done' })
      reloadFilters()
      return
    }
    // Any terminal status releases the button, so a failed or cancelled
    // run never leaves "Re-run all" greyed with no reason on screen.
    if (t.status === 'failed' || t.status === 'cancelled') {
      toast.error(
        t.status === 'failed'
          ? 'The re-run failed part way; your board keeps its previous verdicts.'
          : 'The re-run was cancelled; your board keeps its previous verdicts.',
      )
      setTask(null)
      reloadFilters()
      return
    }
    if (
      task !== null &&
      task.status === t.status &&
      task.progress?.done === t.progress?.done &&
      task.progress?.total === t.progress?.total
    ) {
      return // nothing new; avoid a set/re-run loop on the task dep
    }
    // A run-all starting (here or in another tab): the per-filter
    // admissions change with it.
    if (task === null) reloadFilters()
    setTask(asInfo(t))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [taskEvent, task])

  // The channel came back without the gap replayed: the task banner and
  // the buttons follow the server's task, so read it again rather than
  // trust the last event seen before the drop.
  const gapReloadRef = useRef<() => void>(() => {})
  useEffect(() => {
    if (liveGaps === 0) return
    gapReloadRef.current()
  }, [liveGaps])

  const reloadFilters = useCallback(() => {
    listFiltersView()
      .then(({ filters: f, run_all_task, run_all_admission }) => {
        setFilters(f)
        setFiltersFailed(false)
        setRunAllAdmission(run_all_admission ?? null)
        // The server's word on a run in flight, on first load included.
        if (run_all_task !== undefined) {
          setTask((prev) =>
            isInflight(run_all_task)
              ? asInfo({
                  id: String(run_all_task!.id),
                  status: run_all_task!.status,
                  progress: run_all_task!.progress,
                })
              : prev?.status === 'done'
                ? prev
                : null,
          )
        }
      })
      .catch(() => setFiltersFailed(true))
  }, [])
  gapReloadRef.current = reloadFilters
  useEffect(() => {
    reloadFilters()
    listFilterPresets()
      .then(setPresets)
      .catch(() => {})
    getSettings()
      .then((st: TrackerSettings) => {
        setSettings(st)
        setSponsorshipBypass(st.bypass_sponsorship_filter)
        setCriteriaFailed(false)
      })
      .catch(() => setCriteriaFailed(true))
    // The options endpoint serves the subscribed names alone; fetching
    // the whole 751-row catalog to display one integer was the audit's
    // definition of waste. The catalog fetch stays only as the fallback
    // for a pre-options API.
    getJobOptions()
      .then((o) => setSourceCount(o.sources.length))
      .catch(() =>
        listSources()
          .then((all) => setSourceCount(all.filter((x) => x.enabled).length))
          .catch(() => {}),
      )
  }, [reloadFilters])

  // One filter, now. Shared by the row's Run button and the deferred
  // banner; a success clears the banner since the run it offered started.
  const startRun = useCallback(
    (id: string | number) => {
      runFilter(id)
        .then(() => {
          toast.success('Running. Matching happens in the background.')
          setBlocked((b) => (b === 'DEFERRED' ? null : b))
          reloadFilters()
        })
        .catch((e: unknown) => {
          const code = (e as { code?: string }).code
          if (code === 'IN_PROGRESS') {
            // The server names the run in the way (an individual one or
            // run-all, in either order); the list re-read carries the
            // admission that now disables the button.
            toast(
              (e as { message?: string }).message ??
                'Already running; it finishes on its own.',
            )
            reloadFilters()
            return
          }
          const refusal = refusalSentence(e)
          toast.error(refusal ?? 'could not start the run')
          // A 402 says what the list may not have known yet (a key
          // removed, a budget spent): the admission is re-read with it.
          if (refusal) reloadFilters()
        })
    },
    [reloadFilters],
  )

  // A filter saved or adopted: it joins the list, and the banner says what
  // happens to the re-run its write started.
  const afterWrite = useCallback(
    (
      f: JobFilter,
      taskId: string | null,
      block: RunBlocked,
      message?: string | null,
    ) => {
      setFilters((prev) => {
        const i = prev.findIndex((x) => x.id === f.id)
        if (i >= 0) return prev.map((x) => (x.id === f.id ? f : x))
        return [...prev, f]
      })
      setBlocked(block)
      setBlockedMessage(message ?? null)
      setBlockedFilterId(f.id)
      if (taskId) watchTask(taskId)
    },
    [watchTask],
  )

  // Opening the editor again, even on the filter already open, starts
  // from what is saved: the key remounts it.
  const startEdit = useCallback((filter: JobFilter | null) => {
    setEditingId(filter ? String(filter.id) : 'new')
    setEditorKey((k) => k + 1)
  }, [])

  const closeEditor = useCallback(() => setEditingId(null), [])

  const editor = (
    <FilterEditor
      key={editorKey}
      filter={
        editingId && editingId !== 'new'
          ? (filters.find((f) => String(f.id) === editingId) ?? null)
          : null
      }
      onSaved={(f, taskId, block, message) => {
        closeEditor()
        afterWrite(f, taskId, block, message)
      }}
      onClose={closeEditor}
    />
  )

  return (
    <div>
      <PageHeader
        title="Filters"
        count={filters.length > 0 ? String(filters.length) : undefined}
        description="Everything that happens between a posting appearing somewhere and it landing on your board, in order."
        actions={
          <>
            {/* The run-progress banner feeds off this channel; the badge
                says whether it is actually flowing. */}
            <LiveBadge live={subState === 'subscribed'} />
            <Btn
              variant="outline"
              disabled={task !== null || runAllAdmission?.allowed === false}
              title={
                runAllAdmission?.allowed === false
                  ? (runAllAdmission.message ??
                    'Another run is going; this one waits for it.')
                  : 'Re-check every untouched row against all enabled filters'
              }
              onClick={() => {
                runAllFilters()
                  .then((r) => {
                    watchTask(r.task_id)
                    reloadFilters()
                  })
                  .catch((e: unknown) => {
                    const code = (e as { code?: string }).code
                    if (code === 'IN_PROGRESS') {
                      toast(
                        (e as { message?: string }).message ??
                          'A run is already going; it finishes on its own.',
                      )
                      reloadFilters()
                      return
                    }
                    const refusal = refusalSentence(e)
                    toast.error(refusal ?? 'could not start the run')
                    if (refusal) reloadFilters()
                  })
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.5} /> Re-run all
            </Btn>
            <Btn variant="primary" onClick={() => startEdit(null)}>
              <Plus className="h-3.5 w-3.5" strokeWidth={1.5} /> New filter
            </Btn>
          </>
        }
      />

      <RunStatus
        blocked={blocked}
        blockedMessage={blockedMessage}
        blockedFilterId={blockedFilterId}
        task={task}
        startRun={startRun}
      />

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(280px,340px)_1fr]">
        <Panel className="lg:sticky lg:top-4">
          <PanelHead title="How a posting reaches your board" />
          <ol className="mt-3">
            <Step
              n={1}
              title="Sources you subscribe to"
              hint={
                sourceCount === null
                  ? 'The job boards feeding your tracker.'
                  : `${sourceCount} source${sourceCount === 1 ? '' : 's'} currently feed your tracker.`
              }
            >
              <Link href="/sources" className={QUIET_LINK}>
                Manage sources
              </Link>
            </Step>
            <Step
              n={2}
              title="Your criteria"
              hint="Hard rules, applied immediately and for free (no AI involved). They also stop the AI from spending on jobs you would never want."
            >
              {criteriaFailed && (
                <LoadState state="error" noun="your criteria" />
              )}
              {!criteriaFailed && !settings && (
                <div className="space-y-2">
                  <Skeleton className="h-9 w-full" />
                  <Skeleton className="h-9 w-full" />
                  <Skeleton className="h-9 w-32" />
                </div>
              )}
              {settings && (
                <CriteriaEditor settings={settings} isAdmin={isAdmin} />
              )}
            </Step>
            <Step
              n={3}
              title="Still open"
              hint="Postings that close or expire drop out automatically; nothing to configure."
            />
            <Step
              n={4}
              title="Visa & sponsorship rule"
              hint={
                sponsorshipBypass === null
                  ? 'Whether citizenship/clearance/no-sponsorship roles show.'
                  : sponsorshipBypass
                    ? 'Currently showing everything, including roles with citizenship or clearance requirements.'
                    : 'Currently hiding roles that require citizenship or a clearance, or that do not sponsor visas, and any not yet checked.'
              }
            >
              <Link href="/preferences" className={QUIET_LINK}>
                Change in Preferences
              </Link>
            </Step>
            <Step
              n={5}
              title="Your AI filters"
              hint="The only step that costs AI: each filter reads every surviving posting and keeps only the ones matching your description."
            />
          </ol>
        </Panel>

        <div className="space-y-4">
          <Panel>
            <PanelHead
              title="Your filters"
              description="A filter is a short description of what you are looking for, in your own words."
            />
            {editingId === 'new' && editor}
            <ul className="mt-3 space-y-2">
              {filters.map((f) => (
                <li
                  key={f.id}
                  className="rounded border border-[var(--x-hair)] p-3"
                >
                  <div className="flex items-center gap-2">
                    <SwitchRow
                      checked={f.enabled}
                      label={f.name}
                      onChange={(enabled) => {
                        setFilters((prev) =>
                          prev.map((x) =>
                            x.id === f.id ? { ...x, enabled } : x,
                          ),
                        )
                        updateFilter(f.id, { enabled })
                          .then((r) => {
                            setBlocked(r.run_blocked)
                            setBlockedFilterId(f.id)
                            setBlockedMessage(r.run_blocked_message ?? null)
                            if (r.task_id) watchTask(r.task_id)
                          })
                          // The switch already moved. A swallowed
                          // failure leaves a filter shown as off while
                          // it still runs and still spends, so put it
                          // back and say so.
                          .catch((e: unknown) => {
                            setFilters((prev) =>
                              prev.map((x) =>
                                x.id === f.id ? { ...x, enabled: !enabled } : x,
                              ),
                            )
                            const err = e as {
                              code?: string
                              message?: string
                            }
                            toast.error(
                              err.code === 'ONE_FILTER'
                                ? (err.message ??
                                    'One filter runs at a time; turn the other off first.')
                                : enabled
                                  ? 'could not turn that filter on'
                                  : 'could not turn that filter off',
                            )
                          })
                      }}
                    />
                    <div className="ml-auto flex gap-1">
                      {isInflight(f.task) && (
                        <span className="self-center text-[11px] text-[var(--x-slate)]">
                          running
                          {f.task?.progress?.label
                            ? ` (${f.task.progress.label})`
                            : ''}
                        </span>
                      )}
                      <Btn
                        variant="ghost"
                        title={
                          isInflight(f.task)
                            ? 'This filter is running; the result lands on its own.'
                            : f.run_admission?.allowed === false
                              ? (f.run_admission.message ??
                                'Another run is going; this one waits for it.')
                              : task !== null
                                ? 'A re-run of all filters is going; this filter is in it.'
                                : 'Run this filter over your current jobs now'
                        }
                        disabled={
                          isInflight(f.task) ||
                          task !== null ||
                          f.run_admission?.allowed === false
                        }
                        onClick={() => startRun(f.id)}
                      >
                        <Play className="h-3.5 w-3.5" strokeWidth={1.5} />
                        Run
                      </Btn>
                      <Btn variant="ghost" onClick={() => startEdit(f)}>
                        Edit
                      </Btn>
                      {/* Deleting is permanent and this was a bare
                          one-click icon: destructive actions take the
                          kit's two-step confirm, and an icon-only
                          control carries its name for screen readers. */}
                      <ConfirmBtn
                        variant="ghost"
                        confirm={`Delete "${f.name}"?`}
                        aria-label={`Delete filter ${f.name}`}
                        onConfirm={() => {
                          // Restore on failure: a filter that vanishes
                          // from the list but not from the server keeps
                          // running and keeps spending, invisibly.
                          deleteFilter(f.id).catch(() => {
                            setFilters((prev) =>
                              prev.some((x) => x.id === f.id)
                                ? prev
                                : [...prev, f],
                            )
                            toast.error('could not delete that filter')
                          })
                          setFilters((prev) =>
                            prev.filter((x) => x.id !== f.id),
                          )
                          if (String(f.id) === editingId) closeEditor()
                        }}
                      >
                        <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
                      </ConfirmBtn>
                    </div>
                  </div>
                  {String(f.id) === editingId ? (
                    editor
                  ) : (
                    // Tap toggles the clamp: a title attr has no touch path,
                    // and the full prompt is load-bearing.
                    <>
                      <p
                        className={`mt-1 text-sm text-[var(--x-slate)] ${expandedPrompts.has(String(f.id)) ? '' : 'line-clamp-2'}`}
                      >
                        {f.prompt}
                      </p>
                      {/* The clamp toggle wears the sanctioned quiet-link
                          affordance instead of a bare cursor-pointer
                          paragraph nothing marked as clickable. */}
                      <button
                        type="button"
                        className={`mt-1 text-xs ${quietLink}`}
                        onClick={() =>
                          setExpandedPrompts((prev) => {
                            const next = new Set(prev)
                            if (next.has(String(f.id)))
                              next.delete(String(f.id))
                            else next.add(String(f.id))
                            return next
                          })
                        }
                      >
                        {expandedPrompts.has(String(f.id))
                          ? 'show less'
                          : 'show the whole prompt'}
                      </button>
                    </>
                  )}
                </li>
              ))}
              {/* "Everything comes through unfiltered" is a claim about the
                  user's pipeline. On a failed fetch we do not know whether
                  they have filters, and telling them they have none is worse
                  than telling them nothing: it invites them to build filters
                  that already exist. */}
              {filtersFailed && (
                <li>
                  <LoadState state="error" noun="your filters" />
                </li>
              )}
              {!filtersFailed &&
                filters.length === 0 &&
                editingId !== 'new' && (
                  <li>
                    <EmptyText>
                      No filters yet. Everything from your sources comes through
                      unfiltered.
                    </EmptyText>
                  </li>
                )}
            </ul>
          </Panel>

          <PresetsPanel
            presets={presets}
            filters={filters}
            onAdopted={afterWrite}
          />
        </div>
      </div>
    </div>
  )
}
