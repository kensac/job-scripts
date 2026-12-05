'use client'

import { useEffect, useState } from 'react'
import {
  Btn,
  DrawerSection,
  EmptyText,
  ExtLink,
  Field,
  FieldGrid,
  Skeleton,
  SubLine,
  Tag,
  Timeline,
  TimelineEntry,
  quietLink,
  LoadState,
} from '../ui/kit'
import { fmtDateTime, fmtInt, humanize } from '../lib/format'
import { AdminCorrect } from './admin-correct'
import type { MailDetail, MailEvent, MailMatch } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/** A model's confidence, which is its own number and not a probability of
 *  being right. Rendered as given rather than dressed up as a percentage. */
/**
 * Confidence arrives as a NUMBER from the matchers and as a LABEL ('high')
 * from the classifier. Typed as a number alone it crashed the analytics
 * page on .toFixed; guarded with typeof === 'number' it rendered nothing at
 * all, which is quieter and no more correct. Both shapes render as
 * themselves.
 */
function conf(v: number | string | null | undefined): string | null {
  if (typeof v === 'number') return v.toFixed(2)
  if (typeof v === 'string' && v.trim()) return v
  return null
}

/**
 * An append-only log rendered as a log: oldest first, every entry kept, the
 * newest marked as the one in force. Collapsing to the current value is
 * what every other surface already does, and it hides the two cases worth
 * opening this drawer for: a classification corrected on a later pass, and
 * a match that changed once the posting reached the board.
 *
 * The shape is the kit's Timeline; this wrapper holds only the section
 * heading, the empty state, and the oldest-first-so-last-is-current rule.
 */
function History({
  title,
  entries,
  empty,
  render,
}: {
  title: string
  entries: Array<MailEvent | MailMatch>
  empty: string
  render: (e: never, isCurrent: boolean) => React.ReactNode
}) {
  return (
    <DrawerSection label={title}>
      {entries.length === 0 ? (
        <EmptyText>{empty}</EmptyText>
      ) : (
        <Timeline className="mt-2">
          {entries.map((e, i) => (
            /* Oldest first, so the entry in force is the LAST one. */
            <TimelineEntry
              key={(e.id as number) ?? i}
              current={i === entries.length - 1}
            >
              {render(e as never, i === entries.length - 1)}
            </TimelineEntry>
          ))}
        </Timeline>
      )}
    </DrawerSection>
  )
}

/**
 * One message: what arrived, what the model made of it, and every attempt
 * to attach it to an application.
 *
 * These are real personal emails, so the drawer shows only what the API
 * returns (subject, sender, classification) and offers no way to copy,
 * export or forward any of it. Inspecting a decision needs none of that.
 */
export function MailDetailView({
  id,
  onChanged,
}: {
  id: number
  onChanged: () => void
}) {
  const [data, setData] = useState<MailDetail | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')
  const [reloadKey, setReloadKey] = useState(0)
  const [correcting, setCorrecting] = useState(false)

  useEffect(() => {
    setState('loading')
    fetch(`${BASE_PATH}/admin/api/mail/${id}`, { cache: 'no-store' })
      .then((r) => (r.ok ? (r.json() as Promise<MailDetail>) : null))
      .then((d) => {
        if (!d) return setState('error')
        setData(d)
        setState('ok')
      })
      .catch(() => setState('error'))
  }, [id, reloadKey])

  if (state === 'loading') return <Skeleton className="h-96 w-full rounded" />
  if (state === 'error' || !data?.message) {
    return <LoadState state="error" noun="this message" />
  }

  const m = data.message
  // The message row carries no classification; the newest event is the one
  // in force, the same entry the history below marks.
  const current = data.events.at(-1)
  const deadline =
    typeof current?.deadline_at === 'string' ? current.deadline_at : null
  return (
    <div className="space-y-4">
      <section>
        <div className="text-sm text-[var(--x-ink)]">{m.subject || ''}</div>
        <div className="mt-1 text-xs text-[var(--x-ash)]">
          {m.from_email} · {fmtDateTime(m.sent_at)}
          {m.source && <> · {m.source}</>}
        </div>
      </section>

      <DrawerSection>
        <FieldGrid cols={2}>
          <Field
            label="Classified as"
            value={
              current?.kind ? (
                <span className="flex items-center gap-2">
                  <Tag tone="neutral">{humanize(current.kind)}</Tag>
                  {conf(current.confidence) && (
                    <span className="text-xs text-[var(--x-ash)] tabular-nums">
                      {conf(current.confidence)}
                    </span>
                  )}
                </span>
              ) : (
                'not classified yet'
              )
            }
          />
          {current?.model && <Field label="Model" value={current.model} />}
          {m.prefilter_hit && (
            <Field
              label="Prefilter"
              value={m.prefilter_reason || 'hit, no reason recorded'}
            />
          )}
          {deadline && (
            <Field
              label="Deadline"
              value={
                <span className="flex flex-wrap items-baseline gap-1.5">
                  <span>{fmtDateTime(deadline)}</span>
                  {current?.deadline_inferred === true && (
                    <span
                      className="text-xs text-[var(--x-ash)]"
                      title="The model derived this date from the message rather than reading one the sender stated."
                    >
                      inferred
                    </span>
                  )}
                </span>
              }
            />
          )}
        </FieldGrid>
      </DrawerSection>

      <History
        title="Classification history"
        entries={data.events}
        empty="No classification recorded."
        render={(e: MailEvent, isCurrent) => (
          <div>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-[var(--x-ink)]">
                {humanize((e.kind as string) ?? null)}
              </span>
              {conf(e.confidence) && (
                <span className="text-xs text-[var(--x-ash)] tabular-nums">
                  {conf(e.confidence)}
                </span>
              )}
              {isCurrent && <Tag tone="neutral">in force</Tag>}
            </div>
            <SubLine>
              {fmtDateTime((e.created_at as string) ?? null)}
              {e.model ? ` · ${String(e.model)}` : ''}
              {/* Present when this event supersedes an earlier one. Without
                  it the chain shows two verdicts and leaves the reader to
                  infer that the later retracted the former, and why. */}
              {e.detail?.reason ? ` · ${humanize(e.detail.reason)}` : ''}
            </SubLine>
          </div>
        )}
      />

      <History
        title="Match history"
        entries={data.matches}
        empty="The matcher has not recorded an attempt for this message."
        render={(e: MailMatch, isCurrent) => (
          <div>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-[var(--x-ink)]">
                {e.application_id
                  ? [e.company_name, e.title].filter(Boolean).join(' · ') ||
                    `application ${e.application_id}`
                  : 'no application'}
              </span>
              {e.method && (
                <Tag tone="neutral">{humanize(e.method as string)}</Tag>
              )}
              {conf(e.match_confidence) && (
                <span className="text-xs text-[var(--x-ash)] tabular-nums">
                  {conf(e.match_confidence)}
                </span>
              )}
              {isCurrent && <Tag tone="neutral">in force</Tag>}
            </div>
            <SubLine>
              {fmtDateTime((e.created_at as string) ?? null)}
              {e.job_id ? ` · job ${fmtInt(e.job_id as number)}` : ''}
            </SubLine>
            {e.rationale ? (
              <p className="mt-1 text-xs leading-relaxed text-[var(--x-ash)]">
                &ldquo;{String(e.rationale)}&rdquo;
              </p>
            ) : null}
          </div>
        )}
      />

      {/* Tier 1 compares links. Showing what it had is what makes a missed
          exact match diagnosable without re-running the matcher and
          guessing why it found nothing. */}
      <DrawerSection label="Links the matcher could see">
        {data.canonical_urls.length === 0 ? (
          <EmptyText>
            No canonical links in this message, so an exact-link match had
            nothing to compare and could not have fired.
          </EmptyText>
        ) : (
          <ul className="space-y-1">
            {data.canonical_urls.map((u) => (
              <li key={u} className="text-xs break-all">
                <ExtLink href={u} className={quietLink}>
                  {u}
                </ExtLink>
              </li>
            ))}
          </ul>
        )}
      </DrawerSection>

      <DrawerSection label="Correct this message">
        <Btn variant="primary" onClick={() => setCorrecting(true)}>
          Where does it belong?
        </Btn>
      </DrawerSection>

      {correcting && (
        <AdminCorrect
          messageId={id}
          open
          onClose={() => setCorrecting(false)}
          onDone={() => {
            setReloadKey((k) => k + 1)
            onChanged()
          }}
        />
      )}
    </div>
  )
}
