'use client'

import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import {
  LoadState,
  Btn,
  ConfirmBtn,
  DrawerSection,
  EmptyText,
  Field,
  FieldGrid,
  Hint,
  PanelHead,
  quietLink,
  Signal,
  Skeleton,
  Tag,
  Timeline,
  TimelineEntry,
} from '@/app/admin/ui/kit'
import { fmtDate, fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import {
  detachPipelineMatch,
  dismissPipelineApplication,
  getPipelineApplication,
  reattachPipelineMatch,
  restorePipelineApplication,
} from '@/lib/jobs/tracker/client'
import { MatchEvidenceView } from './match-evidence'
import { MessageAssignModal } from './message-assign-modal'
import type {
  PipelineActionItem,
  PipelineDetail,
  PipelineMatch,
} from '@/lib/jobs/tracker/types'

function conf(v: unknown): string | null {
  return typeof v === 'number' ? v.toFixed(2) : null
}

/**
 * One application and the mail that produced its stage.
 *
 * Every correction here appends. A detach is a new match row carrying a null
 * application and the method 'detached', not an edit, so the matcher's own
 * attempt stays readable underneath and a tier that is systematically wrong
 * keeps showing itself. The stage then recomputes from what remains, which
 * is the derived-stage design paying for itself: nobody restates the stage.
 */
export function PipelineDetailView({
  id,
  onChanged,
  onOpenPosting,
}: {
  id: number
  onChanged: () => void
  /** Open the application's posting in the board's drawer; without it the
   *  board status shows as text. */
  onOpenPosting?: (jobId: number) => void
}) {
  const [data, setData] = useState<PipelineDetail | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')
  const [busy, setBusy] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)
  // Which message the correction picker is open for, if any.
  const [assigning, setAssigning] = useState<number | null>(null)

  useEffect(() => {
    // Switching applications races two loads; a slow early response must
    // not land over the one for the id now on screen.
    let stale = false
    setState('loading')
    getPipelineApplication(id)
      .then((d) => {
        if (stale) return
        setData(d)
        setState('ok')
      })
      .catch(() => {
        if (!stale) setState('error')
      })
    return () => {
      stale = true
    }
  }, [id, reloadKey])

  const run = useCallback(
    async (fn: () => Promise<unknown>, failure: string) => {
      setBusy(true)
      try {
        await fn()
        setReloadKey((k) => k + 1)
        onChanged()
      } catch (e) {
        toast.error(e instanceof Error ? e.message : failure)
      } finally {
        setBusy(false)
      }
    },
    [onChanged],
  )

  if (state === 'loading') return <Skeleton className="h-96 w-full rounded" />
  if (state === 'error' || !data?.application) {
    return <LoadState state="error" noun="this application" />
  }

  const a = data.application
  const dismissed = Boolean(data.dismissed_at ?? a.dismissed_at)
  // Only mail can invent an application, so only mail-derived ones can be
  // said never to have been applications. A tracker row exists because the
  // user entered it, and no mail correction may remove it.
  const canDismiss = a.source_provenance === 'email'

  return (
    <div className="space-y-4">
      <section>
        <div className="text-sm text-[var(--x-ink)]">
          {a.company_name || 'Unknown company'}
        </div>
        <div className="mt-1 text-xs text-[var(--x-ash)]">
          {a.title || 'no title recorded'}
          {a.applied_at && <> · applied {fmtDate(a.applied_at)}</>}
        </div>
      </section>

      {dismissed && (
        <Signal>
          Marked as never having been an application
          {data.dismissed_at && <> on {fmtDateTime(data.dismissed_at)}</>}
          {data.dismissed_reason ? `: ${data.dismissed_reason}` : '.'} It stays
          counted as dismissed rather than disappearing from the totals.
        </Signal>
      )}

      <DrawerSection>
        <FieldGrid cols={2}>
          <Field
            label="Stage"
            value={
              a.stage ? (
                <span className="flex flex-wrap items-baseline gap-1.5">
                  <Tag tone="neutral">{humanize(a.stage)}</Tag>
                  <Hint text="Recomputed from this application's events on every read, never stored. A reclassified message changes it without anything being edited.">
                    <span className="text-xs text-[var(--x-ash)]">derived</span>
                  </Hint>
                </span>
              ) : (
                'nothing heard yet'
              )
            }
          />
          <Field
            label="Origin"
            value={
              a.source_provenance === 'email'
                ? 'derived from mail alone'
                : a.source_provenance === 'apply'
                  ? 'submitted with the extension'
                  : 'entered in the tracker'
            }
          />
          {/* A null job is a thinner record, not a broken one, so nothing
              renders where a posting would go. */}
          {a.job_id !== null && (
            <Field
              label="On your board"
              value={
                onOpenPosting ? (
                  <button
                    type="button"
                    onClick={() => a.job_id !== null && onOpenPosting(a.job_id)}
                    className={`text-left text-[var(--x-ink)] ${quietLink}`}
                  >
                    {a.board_status ?? 'Open the posting'}
                  </button>
                ) : (
                  (a.board_status ?? 'on your board')
                )
              }
            />
          )}
        </FieldGrid>
      </DrawerSection>

      <DrawerSection>
        <PanelHead title="Events" className="mb-2" />
        {data.events.length === 0 ? (
          <EmptyText>
            No mail has been matched to this application, so its stage rests on
            nothing but the fact that it was applied to.
          </EmptyText>
        ) : (
          <Timeline className="mt-2">
            {data.events.map((e, i) => (
              /* Deliberately no entry marked in force. The stage is derived
                 from ALL of these, so no single event is the current
                 record, and marking the last row would invent a precedence
                 the model does not have. Only matches carry in_force. */
              <TimelineEntry key={(e.id as number) ?? i}>
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="text-[var(--x-ink)]">
                    {humanize((e.kind as string) ?? null)}
                  </span>
                  {e.deadline_at ? (
                    <span className="text-xs text-[var(--x-ash)]">
                      due {fmtDateTime(e.deadline_at as string)}
                      {e.deadline_inferred ? (
                        <Hint
                          className="ml-1"
                          text="The model derived this date from the message rather than reading one the sender stated."
                        >
                          <span>(inferred)</span>
                        </Hint>
                      ) : null}
                    </span>
                  ) : null}
                </div>
                <div className="text-[11px] text-[var(--x-ash)]">
                  {fmtDateTime(
                    ((e.occurred_at ?? e.sent_at) as string) ?? null,
                  )}
                  {e.subject ? ` · ${String(e.subject)}` : ''}
                </div>
              </TimelineEntry>
            ))}
          </Timeline>
        )}
      </DrawerSection>

      <DrawerSection>
        <PanelHead title="Matches" className="mb-2" />
        {data.matches.length === 0 ? (
          <EmptyText>
            The matcher recorded no attempt against this application.
          </EmptyText>
        ) : (
          <Timeline className="mt-2">
            {data.matches.map((m: PipelineMatch, i) => {
              const detached =
                m.method === 'detached' || m.application_id === null
              return (
                <TimelineEntry key={(m.id as number) ?? i} current={m.in_force}>
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="text-[var(--x-ink)]">
                      {m.subject || `message ${fmtInt(m.message_id as number)}`}
                    </span>
                    {m.method && !detached && (
                      <Tag tone="neutral">{humanize(m.method as string)}</Tag>
                    )}
                    {conf(m.confidence) && (
                      <span className="text-[11px] text-[var(--x-ash)] tabular-nums">
                        {conf(m.confidence)}
                      </span>
                    )}
                    {m.in_force && <Tag tone="neutral">in force</Tag>}
                  </div>
                  <div className="text-[11px] text-[var(--x-ash)]">
                    {fmtDateTime((m.created_at as string) ?? null)}
                    {detached && ' · detached from this application'}
                    {m.note ? ` · ${String(m.note)}` : ''}
                  </div>
                  {/* Why this message was attached at all. Subject and
                      sender show that mail exists; without this a person
                      cannot check a match without opening their mail
                      client, which is the same as not checking it. */}
                  {!detached && (
                    <MatchEvidenceView
                      evidence={m.evidence ?? null}
                      applicationCompany={a.company_name}
                      sentAt={(m.sent_at as string) ?? null}
                      showBody={m.in_force === true}
                    />
                  )}

                  {/* Single click, because it appends and reverses; a
                      confirm step would be friction over nothing. */}
                  {m.in_force && !detached && m.id !== undefined && (
                    <div className="mt-1 flex flex-wrap gap-2">
                      {/* Saying where it DOES belong is the stronger half of
                          the correction; detaching only says "not here" and
                          leaves the message unmatched again. */}
                      {typeof m.message_id === 'number' && (
                        <Btn
                          variant="ghost"
                          disabled={busy}
                          onClick={() => setAssigning(m.message_id as number)}
                        >
                          Belongs somewhere else
                        </Btn>
                      )}
                      <Btn
                        variant="ghost"
                        disabled={busy}
                        onClick={() =>
                          run(
                            () => detachPipelineMatch(id, m.id as number),
                            'could not detach this match',
                          )
                        }
                      >
                        Just detach it
                      </Btn>
                    </div>
                  )}
                  {detached && m.id !== undefined && (
                    <Btn
                      variant="ghost"
                      className="mt-1"
                      disabled={busy}
                      onClick={() =>
                        run(
                          () => reattachPipelineMatch(id, m.id as number),
                          'could not reattach this match',
                        )
                      }
                    >
                      Undo
                    </Btn>
                  )}
                </TimelineEntry>
              )
            })}
          </Timeline>
        )}
      </DrawerSection>

      {data.action_items.length > 0 && (
        <DrawerSection>
          {/* Not "asked of you", and nothing here is a task. Measured
              against production, these are ~99% historical, the newest
              deadline in the whole event log is already past, and the
              highest-stakes kind is about three-quarters misclassified
              (student club decisions read as offers, all at high
              confidence). A to-do framing over that data asserts
              obligations that mostly do not exist. */}
          <PanelHead title="What the mail asked for" className="mb-2" />
          <Signal hedged>
            The classifier&apos;s reading of what each message wanted. Anything
            without a reply recorded may well have been settled somewhere this
            pipeline cannot see, and an item can be awaiting an event that in
            practice never follows.
          </Signal>
          <ul className="mt-2 space-y-2">
            {data.action_items.map((it: PipelineActionItem, i) => {
              const settles = Array.isArray(it.settles_on) ? it.settles_on : []
              const due = it.due_at ? Date.parse(it.due_at as string) : NaN
              const passed = !Number.isNaN(due) && due < Date.now()
              return (
                <li key={(it.id as number) ?? i} className="text-sm">
                  <span className="text-[var(--x-ink)]">
                    {humanize((it.kind as string) ?? null)}
                  </span>
                  {it.due_at ? (
                    <span className="ml-1.5 text-xs text-[var(--x-ash)]">
                      {/* A date years past is not a deadline, and "by
                          <date>" reads as one. */}
                      {passed ? 'asked by' : 'by'}{' '}
                      {fmtDateTime(it.due_at as string)}
                      {passed ? ', since passed' : ''}
                    </span>
                  ) : null}
                  {/* Hint, not title, for what closes an open item: the
                      file already uses Hint for the same job above. */}
                  {!it.resolved_at && settles.length > 0 ? (
                    <Hint
                      className="ml-1.5 text-xs text-[var(--x-ash)]"
                      text={`closed by: ${settles.join(', ')}`}
                    >
                      no reply recorded
                    </Hint>
                  ) : (
                    <span className="ml-1.5 text-xs text-[var(--x-ash)]">
                      {it.resolved_at
                        ? `resolved ${fmtDateTime(it.resolved_at as string)}${
                            it.resolution ? ` (${String(it.resolution)})` : ''
                          }`
                        : /* Unresolved BY CONSTRUCTION: no event kind
                             exists that would ever close this, so its
                             being open says nothing about whether anyone
                             owes anything. */
                          'nothing arriving by mail would close this'}
                    </span>
                  )}
                </li>
              )
            })}
          </ul>
        </DrawerSection>
      )}

      <DrawerSection>
        {canDismiss && !dismissed && (
          <>
            <Signal>
              If this was never an application, saying so removes it from the
              stage counts and keeps it findable under Dismissed. Detaching a
              single wrong message will not fix it: the application would
              remain, with a stage, built on nothing.
            </Signal>
            <div className="mt-2">
              <ConfirmBtn
                confirm="Confirm: never an application"
                disabled={busy}
                onConfirm={() =>
                  run(
                    () => dismissPipelineApplication(id),
                    'could not dismiss this application',
                  )
                }
              >
                This was never an application
              </ConfirmBtn>
            </div>
          </>
        )}
        {canDismiss && dismissed && (
          <Btn
            disabled={busy}
            onClick={() =>
              run(
                () => restorePipelineApplication(id),
                'could not restore this application',
              )
            }
          >
            Restore to the pipeline
          </Btn>
        )}
        {!canDismiss && (
          <Signal hedged>
            This application was entered in the tracker rather than derived from
            mail, so it cannot be dismissed here. Correcting a wrong message
            above leaves the application itself untouched.
          </Signal>
        )}
      </DrawerSection>
      {assigning !== null && (
        <MessageAssignModal
          messageId={assigning}
          open
          onClose={() => setAssigning(null)}
          onAssigned={() => {
            setAssigning(null)
            setReloadKey((k) => k + 1)
            onChanged()
          }}
        />
      )}
    </div>
  )
}
