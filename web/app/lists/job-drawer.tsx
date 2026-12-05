'use client'

import { useEffect, useState } from 'react'
import {
  Btn,
  Drawer,
  ExtLink,
  Field,
  FieldGrid,
  LoadState,
  SectionLabel,
  Skeleton,
} from '@/app/admin/ui/kit'
import { fmtDateTime } from '@/app/admin/lib/format'
import type {
  JobListProblem,
  PublicJobCard,
  PublicJobDetail,
} from '@/lib/jobs/lists/types'
import type { FeedbackTarget } from './feedback'
import { formatCompensation } from './format'
import { ListingBadge } from './job-rows'
import { BASE_PATH } from '@/lib/base-path'

/**
 * The posting as a record, with its cached text fetched when the drawer
 * opens. Same shape as the internal board's drawer, minus everything
 * that belongs to a person: no status, no notes, no application.
 *
 * The text is a bounded scroll box with the browser's own resize handle,
 * not a disclosure. Long text does not need permission to exist.
 */
export function JobDrawer({
  slug,
  job,
  onClose,
  onReport,
}: {
  slug: string
  job: PublicJobCard | null
  onClose: () => void
  /** Opens the report form above the drawer. Offered only once the
   *  detail has served `report_kinds`, which is the proof the API takes
   *  anonymous reports. */
  onReport: (target: FeedbackTarget) => void
}) {
  const [detail, setDetail] = useState<PublicJobDetail | null>(null)
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle')
  const jobId = job?.job_id ?? null // absent on the pre-expansion API

  useEffect(() => {
    if (jobId === null) {
      setDetail(null)
      setState('idle')
      return
    }
    // A response for a posting the reader has already moved off must not
    // land on the one they are looking at now.
    let stale = false
    setState('loading')
    setDetail(null)
    fetch(`${BASE_PATH}/api/v1/public/job-lists/${slug}/jobs/${jobId}`)
      .then(async (res) => {
        if (!res.ok) {
          const body = (await res.json().catch(() => null)) as {
            detail?: JobListProblem
          } | null
          throw new Error(body?.detail?.message ?? `HTTP ${res.status}`)
        }
        return (await res.json()) as PublicJobDetail
      })
      .then((d) => {
        if (stale) return
        setDetail(d)
        setState('idle')
      })
      .catch(() => {
        if (!stale) setState('error')
      })
    return () => {
      stale = true
    }
  }, [jobId, slug])

  const comp = job?.compensation
  const quoted =
    comp && [comp.currency, comp.period, comp.basis].filter(Boolean).join(' · ')

  return (
    <Drawer
      open={job !== null}
      onClose={onClose}
      title={
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-sm text-[var(--x-ink)]">
              {job?.title ?? 'Untitled role'}
            </span>
            {job && <ListingBadge job={job} />}
          </div>
          {job?.company && (
            <div className="truncate text-xs text-[var(--x-slate)]">
              {job.company}
            </div>
          )}
        </div>
      }
    >
      {job && (
        <div className="space-y-4">
          <FieldGrid>
            <Field
              label="Posted"
              value={job.date_posted ? fmtDateTime(job.date_posted) : ''}
            />
            <Field
              label="Added to this list"
              value={fmtDateTime(job.added_at)}
            />
            <Field
              label="Pay"
              value={formatCompensation(job.compensation) ?? ''}
            />
            <Field label="Quoted as" value={quoted || ''} />
            <Field label="Terms" value={job.terms?.join(', ') ?? ''} />
            <Field label="Via" value={job.ats || job.source || ''} />
          </FieldGrid>

          {job.locations.length > 0 && (
            <div>
              <SectionLabel>Locations</SectionLabel>
              <ul className="mt-1 space-y-0.5">
                {job.locations.map((l) => (
                  <li key={l} className="text-sm text-[var(--x-ink)]">
                    {l}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* The per-posting endpoint arrived with `job_id`; without one
              there is nothing to fetch, so the section is absent rather
              than empty. */}
          {jobId !== null && (
            <div>
              <div className="flex items-baseline justify-between gap-2">
                <SectionLabel>Posting text</SectionLabel>
                {detail?.content_fetched_at && (
                  <span className="text-xs text-[var(--x-ash)] tabular-nums">
                    cached {fmtDateTime(detail.content_fetched_at)}
                  </span>
                )}
              </div>
              {state === 'loading' && <Skeleton className="mt-2 h-64 w-full" />}
              {state === 'error' && (
                <div className="mt-2">
                  <LoadState state="error" noun="this posting" />
                </div>
              )}
              {state === 'idle' && detail && detail.content && (
                <pre className="mt-2 h-72 resize-y overflow-auto rounded border border-[var(--x-hair)] bg-[var(--x-wash)] p-3 text-xs whitespace-pre-wrap text-[var(--x-ink)]">
                  {detail.content}
                </pre>
              )}
              {state === 'idle' && detail && !detail.content && (
                <p className="mt-2 text-sm text-[var(--x-ash)]">
                  No cached text for this posting.
                </p>
              )}
            </div>
          )}

          <div>
            <SectionLabel>Apply</SectionLabel>
            <p className="mt-1">
              <ExtLink
                href={job.url}
                className="text-sm text-[var(--x-accent)] hover:underline"
              >
                Open the posting
              </ExtLink>
            </p>
            <p className="mt-1 text-xs break-all text-[var(--x-ash)]">
              {job.url}
            </p>
          </div>

          {jobId !== null &&
            detail?.report_kinds &&
            detail.report_kinds.length > 0 && (
              <div className="border-t border-[var(--x-hair)] pt-3">
                <Btn
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    onReport({
                      kind: 'job',
                      slug,
                      jobId,
                      label:
                        [job.company, job.title].filter(Boolean).join(', ') ||
                        'this posting',
                      reportKinds: detail.report_kinds ?? [],
                    })
                  }
                >
                  Report a problem with this posting
                </Btn>
              </div>
            )}
        </div>
      )}
    </Drawer>
  )
}
