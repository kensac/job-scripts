'use client'

import { useState } from 'react'
import {
  CodeBlock,
  ConfirmBtn,
  DrawerSection,
  Field,
  FieldGrid,
  ExtLink,
  Hint,
  TabRow,
  Tag,
  Timeline,
  TimelineEntry,
  quietLink,
  statusTone,
} from '@/app/admin/ui/kit'
import type { QueryRow } from '@/app/admin/lib/types'
import { fmtDateTime, fmtDuration, fmtInt } from '@/app/admin/lib/format'
import { BASE_PATH } from '@/lib/base-path'

export function ResponseDetail({
  row,
  timeline,
  hideUrl,
  onChanged,
}: {
  row: QueryRow
  timeline?: QueryRow[]
  /** The job drawer already shows the URL in its header; do not repeat it. */
  hideUrl?: boolean
  /** Called after a recorded re-check, so the row and header this pane
   *  sits inside can drop their superseded status. */
  onChanged?: () => void
}) {
  const tabs = [
    { id: 'overview', label: 'Overview' },
    { id: 'prompt', label: 'Prompt' },
    { id: 'input', label: 'Input' },
    { id: 'output', label: 'Output' },
    ...(timeline
      ? [{ id: 'timeline', label: `Timeline (${timeline.length})` }]
      : []),
  ]
  const [tab, setTab] = useState('overview')
  // Manual re-check: writes a REAL verdict (context 'manual') that becomes
  // the latest for this check, so board visibility can change. The API
  // re-fetches the live posting first (a chromium scrape can take 10-20s);
  // a posting that is gone comes back with an explicit closure_signal
  // (currently 'ats_gone'): a fetch-level finding, no model call.
  const [rechecking, setRechecking] = useState(false)
  const [fresh, setFresh] = useState<{
    status: string
    reason: string
    signal?: string | null
  } | null>(null)
  // closed/clearance re-run by check type; custom rows by verdict-cache key
  // (hash:<prompt_hash> - exact, since the hash IS prompt + ambiguity policy).
  const checkArg =
    row.check_type === 'closed' || row.check_type === 'clearance'
      ? row.check_type
      : row.check_type === 'custom' && row.prompt_hash
        ? `hash:${row.prompt_hash}`
        : null
  const checkLabel =
    row.check_type === 'custom' ? (row.filter_name ?? 'filter') : row.check_type
  const recheckable = checkArg !== null && row.job_id != null
  const recheck = () => {
    if (!recheckable) return
    setRechecking(true)
    setFresh(null)
    fetch(`${BASE_PATH}/admin/api/checks/run`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ job_id: row.job_id, check: checkArg }),
    })
      .then(async (r) => {
        const d = (await r.json()) as {
          status?: string
          reason?: string
          closure_signal?: string
          error?: { code?: string; message?: string }
        }
        if (!r.ok) {
          // NO_CONTENT here means the live fetch failed just now; it is
          // transient and retryable, and the API's message says so.
          throw new Error(
            d.error?.message ??
              (d.error?.code === 'NO_CONTENT'
                ? 'could not fetch this posting just now; try again'
                : 'the re-check failed'),
          )
        }
        setFresh({
          status: d.status ?? '?',
          reason: d.reason ?? '',
          signal:
            typeof d.closure_signal === 'string' ? d.closure_signal : null,
        })
        // The verdict is recorded; without this the drawer header and the
        // ledger row keep the superseded status while the line below
        // reports the new one.
        onChanged?.()
      })
      .catch((e: Error) => setFresh({ status: 'error', reason: e.message }))
      .finally(() => setRechecking(false))
  }

  const newestInTimeline =
    timeline && timeline.length > 0
      ? timeline.reduce(
          (m, t) => (t.created_at > m ? t.created_at : m),
          timeline[0].created_at,
        )
      : null

  return (
    <div>
      <div className="mb-4">
        <TabRow
          tabs={tabs.map((t) => ({
            label: t.label,
            active: tab === t.id,
            onClick: () => setTab(t.id),
          }))}
        />
      </div>

      {tab === 'overview' && (
        <div className="space-y-4">
          {/* Absent fields are omitted, not rendered as dashes: a grid that
              is mostly em-dash noise buries the fields that exist. */}
          <FieldGrid cols={2}>
            {row.company && <Field label="Company" value={row.company} />}
            {row.job_title && <Field label="Job title" value={row.job_title} />}
            {row.model && <Field label="Model" value={row.model} />}
            {row.reasoning_effort && (
              <Field label="Reasoning effort" value={row.reasoning_effort} />
            )}
            {row.source && <Field label="Source" value={row.source} />}
            {row.check_type === 'custom' && row.filter_name && (
              <Field label="Filter" value={row.filter_name} />
            )}
            {row.config_name && (
              <Field label="Pipeline" value={row.config_name} />
            )}
            <Field label="When" value={fmtDateTime(row.created_at)} />
            {row.duration_ms != null && (
              <Field label="Duration" value={fmtDuration(row.duration_ms)} />
            )}
            {row.reason && <Field label="Reason" value={row.reason} />}
          </FieldGrid>
          {!hideUrl && row.url && (
            <div>
              <div className="text-xs text-[var(--x-slate)]">URL</div>
              <ExtLink
                href={row.url}
                className={`text-sm break-all text-[var(--x-ink)] ${quietLink}`}
              >
                {row.url}
              </ExtLink>
            </div>
          )}
          {row.total_tokens != null && (
            <FieldGrid cols={3}>
              <Field label="Prompt tokens" value={fmtInt(row.prompt_tokens)} />
              <Field label="Cached" value={fmtInt(row.cached_tokens)} />
              <Field label="Completion" value={fmtInt(row.completion_tokens)} />
              <Field label="Reasoning" value={fmtInt(row.reasoning_tokens)} />
              <Field label="Total" value={fmtInt(row.total_tokens)} />
            </FieldGrid>
          )}
          {row.error && <CodeBlock title="Error" text={row.error} />}
          {recheckable && (
            <DrawerSection className="flex flex-wrap items-center gap-2">
              <ConfirmBtn
                variant="outline"
                disabled={rechecking}
                title="Re-fetches the live posting (can take 10-20s) and records a fresh verdict; this can change board visibility."
                confirm="Run & record?"
                onConfirm={recheck}
              >
                {rechecking
                  ? 'Fetching the posting…'
                  : `Re-check ${checkLabel}`}
              </ConfirmBtn>
              {fresh &&
                (fresh.status === 'error' ? (
                  <span className="text-xs text-[var(--x-danger)]">
                    {fresh.reason}
                  </span>
                ) : fresh.signal ? (
                  <span className="flex min-w-0 items-center gap-1.5 text-xs text-[var(--x-slate)]">
                    <Tag tone="danger">
                      {fresh.signal === 'ats_gone'
                        ? 'gone (ATS)'
                        : 'posting gone'}
                    </Tag>
                    {/* The re-check reason is the most load-bearing
                        string here and it truncates, at a dead end (no
                        drawer behind it); Hint gives the full text a tap
                        path instead of a title attribute a phone cannot
                        reach (sources/page.tsx matches this shape). */}
                    <Hint className="min-w-0" text={fresh.reason}>
                      <span className="line-clamp-2 block">
                        re-fetched the live posting: {fresh.reason}
                      </span>
                    </Hint>
                  </span>
                ) : (
                  <span className="flex min-w-0 items-center gap-1.5 text-xs text-[var(--x-slate)]">
                    <Tag tone={statusTone(fresh.status)}>{fresh.status}</Tag>
                    <Hint
                      className="min-w-0"
                      text={fresh.reason || 'recorded as the latest verdict'}
                    >
                      <span className="line-clamp-2 block">
                        {fresh.reason || 'recorded as the latest verdict'}
                      </span>
                    </Hint>
                  </span>
                ))}
            </DrawerSection>
          )}
        </div>
      )}

      {tab === 'prompt' && (
        <CodeBlock title="Instructions sent to model" text={row.instructions} />
      )}
      {tab === 'input' && (
        <CodeBlock
          title="Input content sent to model"
          text={row.input_content}
        />
      )}
      {tab === 'output' && (
        <CodeBlock title="Parsed structured output" text={row.parsed_json} />
      )}

      {tab === 'timeline' && timeline && (
        // The kit's Timeline, not a hand-placed copy: the pane's two
        // histories used to disagree on dot size and offset.
        <Timeline>
          {timeline.map((t) => (
            // `current` marks the verdict in force (the kit's one
            // sanctioned distinction); ordering is the server's, so the
            // newest is found by timestamp rather than position.
            <TimelineEntry
              key={t.id}
              current={t.created_at === newestInTimeline}
            >
              <div className="flex flex-wrap items-center gap-1.5">
                <Tag tone="quiet">{t.check_type}</Tag>
                <Tag tone={statusTone(t.status)}>{t.status}</Tag>
              </div>
              <div className="mt-1 text-xs text-[var(--x-slate)]">
                {fmtDateTime(t.created_at)} · {fmtDuration(t.duration_ms)}
              </div>
              {t.reason && (
                <div className="mt-1 text-sm text-[var(--x-ink)]">
                  {t.reason}
                </div>
              )}
            </TimelineEntry>
          ))}
        </Timeline>
      )}
    </div>
  )
}
