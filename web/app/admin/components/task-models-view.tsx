'use client'

import { useCallback, useEffect, useState } from 'react'
import {
  Btn,
  Drawer,
  DrawerSection,
  EmptyText,
  Field,
  FieldGrid,
  Ledger,
  LedgerHead,
  LoadState,
  Panel,
  RefreshButton,
  RowChevron,
  SectionLabel,
  Signal,
  TableSkeleton,
  Tag,
  Td,
  Th,
  Timeline,
  TimelineEntry,
  Tr,
} from '../ui/kit'
import { fmtCost, fmtDateTime } from '../lib/format'
import type {
  TaskModelCandidate,
  TaskModelChange,
  TaskModelRow,
} from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Which model runs each AI task.
 *
 * An action surface, so the consequences of a change are on screen BEFORE the
 * primary that commits it, never after: what it costs per sweep against what
 * runs today, whether the choice steps outside what the call site sanctioned,
 * and what happens to work already done.
 *
 * Ineligible models stay visible and greyed with the requirement that
 * excluded them, per DESIGN.md: a signal disappears when its evidence is
 * absent, but a CHOICE the user could plausibly want does not, because a
 * silently missing option reads as a bug and sends the reader hunting.
 *
 * Money stays a string until it is displayed. The server sends Decimals
 * formatted so an exact zero is "0.00000000"; parsing one here to compare or
 * sort would round money in the browser. Candidates arrive in display order
 * and are rendered in the order received.
 */
export function TaskModelsView() {
  const [tasks, setTasks] = useState<TaskModelRow[]>([])
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [selected, setSelected] = useState<string | null>(null)

  const load = useCallback(async () => {
    setState('loading')
    try {
      const r = await fetch(`${BASE_PATH}/admin/api/task-models`, {
        cache: 'no-store',
      })
      if (r.status === 404) {
        setState('missing')
        return
      }
      if (!r.ok) throw new Error(String(r.status))
      const d = (await r.json()) as { tasks: TaskModelRow[] }
      setTasks(d.tasks)
      setState('ok')
    } catch {
      setState('error')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const current = tasks.find((t) => t.purpose === selected) ?? null

  return (
    <div>
      <div className="mb-3 flex items-center">
        <div className="ml-auto">
          <RefreshButton
            onClick={() => void load()}
            loading={state === 'loading'}
          />
        </div>
      </div>

      {state === 'missing' && <LoadState state="missing" noun="task models" />}
      {state === 'error' && <LoadState state="error" noun="task models" />}
      {state === 'loading' && <TableSkeleton rows={5} cols={4} />}

      {state === 'ok' && (
        <Panel flush>
          <Ledger minW={720}>
            <LedgerHead>
              <Th>Task</Th>
              <Th>Running</Th>
              <Th>Source of the choice</Th>
              <Th right>Per sweep</Th>
              <td className="w-8" />
            </LedgerHead>
            <tbody>
              {tasks.map((t) => {
                const running = t.candidates.find(
                  (c) => c.model === t.resolved?.model,
                )
                return (
                  <Tr key={t.purpose} onOpen={() => setSelected(t.purpose)}>
                    <Td nowrap>{t.label}</Td>
                    <Td>
                      {t.resolved ? (
                        t.resolved.model
                      ) : (
                        <Tag tone="danger">cannot run</Tag>
                      )}
                    </Td>
                    <Td>
                      {t.resolved?.overridden ? (
                        <span className="flex items-center gap-2">
                          <Tag tone="accent">override</Tag>
                          {t.override_is_outside_sanctioned && (
                            <Tag tone="warn">outside sanctioned</Tag>
                          )}
                        </span>
                      ) : (
                        <span className="text-[var(--x-ash)]">
                          the call site
                        </span>
                      )}
                    </Td>
                    <Td num>
                      {running?.est_cycle_cost_usd ? (
                        fmtCost(Number(running.est_cycle_cost_usd))
                      ) : (
                        <span className="text-[var(--x-ash)]">
                          not estimated
                        </span>
                      )}
                    </Td>
                    <RowChevron />
                  </Tr>
                )
              })}
            </tbody>
          </Ledger>
          {tasks.length === 0 && (
            <div className="p-4">
              <EmptyText>No AI tasks are declared.</EmptyText>
            </div>
          )}
        </Panel>
      )}

      <Drawer
        open={current !== null}
        onClose={() => setSelected(null)}
        title={current?.label ?? ''}
      >
        {current && (
          <TaskDetail
            key={current.purpose}
            task={current}
            onChanged={() => void load()}
          />
        )}
      </Drawer>
    </div>
  )
}

/** Signed cycle delta as the server wrote it, with its own sign kept. */
function deltaText(delta: string | null): string | null {
  if (delta === null) return null
  // Zero is served as an exact "0.00000000"; a leading '-' is the only sign
  // the server writes, so a saving reads as one and a rise gains a '+'.
  if (/^0\.0*$/.test(delta) || delta === '0') return 'no change in cost'
  return delta.startsWith('-')
    ? `saves ${fmtCost(Number(delta.slice(1)))} per sweep`
    : `adds ${fmtCost(Number(delta))} per sweep`
}

function TaskDetail({
  task,
  onChanged,
}: {
  task: TaskModelRow
  onChanged: () => void
}) {
  const [picked, setPicked] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  // The server's word that the pick costs well over the current model: its
  // figures, and the model they are about, until the person confirms.
  const [costly, setCostly] = useState<{
    model: string
    message: string
  } | null>(null)
  const [history, setHistory] = useState<TaskModelChange[] | null>(null)
  const [historyFailed, setHistoryFailed] = useState(false)

  useEffect(() => {
    fetch(
      `${BASE_PATH}/admin/api/task-models/${encodeURIComponent(task.purpose)}/history`,
      { cache: 'no-store' },
    )
      // A read that failed must not render as "never changed": this is
      // the audit record for who repointed a task, and an empty list is
      // a claim about it. Both the non-ok branch and the throw used to
      // produce [].
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error('http'))))
      .then((d: { rows: TaskModelChange[] }) => {
        setHistory(Array.isArray(d?.rows) ? d.rows : [])
        setHistoryFailed(false)
      })
      .catch(() => setHistoryFailed(true))
  }, [task.purpose])

  const commit = async (model: string | null, acknowledgeCost = false) => {
    setBusy(true)
    setFailed(null)
    setCostly(null)
    try {
      const r = await fetch(
        `${BASE_PATH}/admin/api/task-models/${encodeURIComponent(task.purpose)}`,
        {
          method: 'PUT',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ model, acknowledge_cost: acknowledgeCost }),
        },
      )
      if (!r.ok) {
        const d = (await r.json().catch(() => null)) as {
          error?: { code?: string; message?: string }
        } | null
        if (d?.error?.code === 'COST_ACKNOWLEDGEMENT_REQUIRED' && model) {
          setCostly({ model, message: d.error.message ?? '' })
          return
        }
        throw new Error(d?.error?.message ?? `request failed (${r.status})`)
      }
      setPicked(null)
      onChanged()
    } catch (e) {
      setFailed(e instanceof Error ? e.message : 'could not set the model')
    } finally {
      setBusy(false)
    }
  }

  const chosen = task.candidates.find((c) => c.model === picked) ?? null

  return (
    <div className="space-y-4">
      <section className="space-y-2">
        {task.resolved ? (
          <Signal>
            Running {task.resolved.model} on {task.resolved.provider}, because{' '}
            {task.resolved.reason}.
          </Signal>
        ) : (
          <Signal>
            This task cannot run:{' '}
            {task.error ?? 'its model can no longer do the work'}.
          </Signal>
        )}
        {task.notes && <Signal hedged>{task.notes}</Signal>}
        <FieldGrid cols={2}>
          <Field
            label="Sanctioned by the call site"
            value={task.sanctioned.join(', ') || null}
          />
          <Field
            label="Work already done, if this changes"
            value={
              task.on_model_change === 'mixes'
                ? 'keeps the previous answer'
                : 'is re-run'
            }
          />
        </FieldGrid>
      </section>

      <section className="space-y-2">
        <SectionLabel>Models</SectionLabel>
        {/* Rendered in the order received: the server sorts eligible first by
            cycle cost, then ineligible alphabetically. Re-sorting here would
            mean parsing money, which rounds it. */}
        <div className="space-y-2">
          {task.candidates.map((c) => (
            <Candidate
              key={c.model}
              candidate={c}
              running={c.model === task.resolved?.model}
              picked={c.model === picked}
              onPick={() => setPicked(c.model === picked ? null : c.model)}
            />
          ))}
        </div>
      </section>

      {chosen && (
        <DrawerSection label="What switching does" className="space-y-2">
          <Signal>
            {chosen.model}{' '}
            {deltaText(chosen.est_cycle_cost_delta_usd) ??
              'has no priced estimate'}
            . Work already done{' '}
            {task.on_model_change === 'mixes'
              ? 'keeps the answer the previous model gave, so the catalog will hold both'
              : 'is re-run on the new model'}
            .
          </Signal>
          {!chosen.sanctioned && (
            <Signal>
              This is outside what the call site sanctioned (
              {task.sanctioned.join(', ') || 'nothing'}), which is allowed and
              is recorded as an override.
            </Signal>
          )}
          <Signal hedged>
            The decision takes effect on the next sweep. A batch already
            submitted finishes on the model that submitted it, because the
            request is with the provider and cannot be recalled.
          </Signal>
          {/* A failed write is a fact, not an inference; it wears the
              danger tone, not the hedged-possibility primitive. */}
          {failed && <p className="text-sm text-[var(--x-danger)]">{failed}</p>}
          {costly?.model === chosen.model && <Signal>{costly.message}</Signal>}
          <div className="flex gap-2">
            {costly?.model === chosen.model ? (
              <Btn
                variant="primary"
                disabled={busy}
                onClick={() => void commit(chosen.model, true)}
              >
                {busy ? 'Setting…' : `Use ${chosen.model} at that cost`}
              </Btn>
            ) : (
              <Btn
                variant="primary"
                disabled={busy || !chosen.eligible}
                onClick={() => void commit(chosen.model)}
              >
                {busy ? 'Setting…' : `Use ${chosen.model}`}
              </Btn>
            )}
            <Btn onClick={() => setPicked(null)} disabled={busy}>
              Cancel
            </Btn>
          </div>
        </DrawerSection>
      )}

      {task.override !== null && !chosen && (
        <DrawerSection label="Override" className="space-y-2">
          <Signal>
            This task is on an override
            {task.resolved ? '' : ', and its model can no longer do the work'}.
            Clearing it returns the task to whatever its call site picks.
          </Signal>
          {/* A failed write is a fact, not an inference; it wears the
              danger tone, not the hedged-possibility primitive. */}
          {failed && <p className="text-sm text-[var(--x-danger)]">{failed}</p>}
          <Btn disabled={busy} onClick={() => void commit(null)}>
            {busy ? 'Clearing…' : 'Clear the override'}
          </Btn>
        </DrawerSection>
      )}

      <section className="space-y-2">
        <SectionLabel>Changes</SectionLabel>
        {historyFailed && <LoadState state="error" noun="the change history" />}
        {!historyFailed && history === null && (
          <TableSkeleton rows={3} cols={3} />
        )}
        {!historyFailed && history !== null && history.length === 0 && (
          <EmptyText>This task has never been changed.</EmptyText>
        )}
        {!historyFailed && history !== null && history.length > 0 && (
          // The kit's Timeline, not a Ledger: this is a single-subject,
          // append-only audit log, not a sortable table. `current` marks
          // the entry in force, found by timestamp rather than position
          // since the order the API returns is not a contract here.
          <Timeline>
            {history.map((h) => (
              <TimelineEntry
                key={h.id}
                current={
                  h.created_at ===
                  history.reduce(
                    (m, e) => (e.created_at > m ? e.created_at : m),
                    history[0].created_at,
                  )
                }
              >
                <div className="text-sm text-[var(--x-ink)]">
                  {/* A null model is the override being CLEARED, which is a
                      different event from a model being chosen. */}
                  {h.model ?? 'the call site (override cleared)'}
                  {h.overrode_sanctioned && (
                    <span className="text-[var(--x-ash)]">
                      {' '}
                      outside sanctioned at the time
                    </span>
                  )}
                  {h.reason && (
                    <span className="text-[var(--x-ash)]"> {h.reason}</span>
                  )}
                </div>
                <div className="mt-1 text-xs text-[var(--x-ash)]">
                  {fmtDateTime(h.created_at)}
                  {h.changed_by_email ? ` · ${h.changed_by_email}` : ''}
                </div>
              </TimelineEntry>
            ))}
          </Timeline>
        )}
      </section>
    </div>
  )
}

function Candidate({
  candidate,
  running,
  picked,
  onPick,
}: {
  candidate: TaskModelCandidate
  running: boolean
  picked: boolean
  onPick: () => void
}) {
  const c = candidate
  return (
    <div
      className={`rounded border p-3 ${
        picked
          ? 'border-[var(--x-accent)] bg-[var(--x-wash)]'
          : 'border-[var(--x-hair)]'
      }`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className={c.eligible ? '' : 'text-[var(--x-ash)]'}>
          {c.model}
        </span>
        {running && <Tag tone="good">running</Tag>}
        {c.sanctioned && <Tag tone="quiet">sanctioned</Tag>}
        {c.est_cycle_cost_usd && (
          <span className="text-[var(--x-slate)] tabular-nums">
            {fmtCost(Number(c.est_cycle_cost_usd))} per sweep
          </span>
        )}
        {!running && c.eligible && (
          <span className="ml-auto">
            <Btn onClick={onPick}>{picked ? 'Selected' : 'Choose'}</Btn>
          </span>
        )}
      </div>
      {/* Ineligible stays visible with its reason: a missing option reads as
          a bug, where a missing SIGNAL correctly reads as no evidence. */}
      {!c.eligible && c.rejection && (
        <p className="mt-1 text-sm text-[var(--x-ash)]">
          Cannot run this task: {c.rejection}
        </p>
      )}
      {c.evidence.map((e, i) => (
        <div key={i} className="mt-1">
          <Signal
            hedged={e.verdict === 'excluded'}
            evidence={`measured on ${e.sample_size} postings, ${e.measured_on}`}
          >
            {e.finding}
          </Signal>
        </div>
      ))}
    </div>
  )
}
