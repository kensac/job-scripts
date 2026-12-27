'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Drawer, DrawerSection, Notice, Skeleton } from '@/app/admin/ui/kit'
import { PostingSignals } from '../posting-signals'
import { ApplicationPanel } from '../application-panel'
import { StatusSelect } from '../status-select'
import { getJobDetail, patchJob } from '@/lib/jobs/tracker/client'
import type { JobDetail, JobPatch } from '@/lib/jobs/tracker/types'
import { ApplicationStanding } from './standing'
import { DecisionPathSection } from './decision-path-section'
import { PostingFacts, PostingText } from './posting'
import { NextStepAction, StatusTimeline } from './status'
import { YourRowSection, type SaveResult } from './your-row'

/** Keys of the your-row PATCH body. `row` itself is `{...} | null`, and
 *  `keyof` of a nullable union collapses to `never` (it distributes and
 *  intersects with `keyof null`), so every per-field key type below goes
 *  through `NonNullable<JobDetail['row']>` instead of `JobDetail['row']`. */
type RowKey = keyof NonNullable<JobDetail['row']>

/**
 * Everything behind one board row: why the AI let it through (the trust
 * surface), the cached posting text, the user's own row, and the status
 * timeline. Opened from the board's company cell.
 */
export function JobDetailDrawer({
  jobId,
  onClose,
  onRowPatched,
}: {
  jobId: string | null
  onClose: () => void
  /** Lets the grid reflect notes/recruiter edits without a refetch. */
  onRowPatched?: (jobId: string, patch: JobPatch) => void
}) {
  const [detail, setDetail] = useState<JobDetail | null>(null)
  const [failed, setFailed] = useState(false)
  const [modelChoice, setModelChoice] = useState<Record<string, string>>({})

  useEffect(() => {
    if (jobId === null) {
      setDetail(null)
      return
    }
    setDetail(null)
    setFailed(false)
    // The drawer stays mounted across jobs; a slow response
    // for a previously-viewed job must not land on the job now open.
    let stale = false
    getJobDetail(jobId)
      .then((d) => {
        if (!stale) setDetail(d)
      })
      .catch(() => {
        if (!stale) setFailed(true)
      })
    return () => {
      stale = true
    }
  }, [jobId])

  // Per-field write tokens: a failed write's rollback (below) must only
  // apply to a field no NEWER write has since touched, so a stale
  // failure landing after a later write already succeeded cannot regress
  // it back to the old value.
  const fieldToken = useRef(0)
  const currentFieldToken = useRef<Map<RowKey, number>>(new Map())
  const savePatch = useCallback(
    (patch: JobPatch): Promise<SaveResult> => {
      if (jobId === null)
        return Promise.resolve({ ok: false, message: 'no job is open' })
      const prevRow = detail?.row
      const touched = Object.keys(patch) as RowKey[]
      const myToken = new Map<RowKey, number>()
      for (const k of touched) {
        const t = ++fieldToken.current
        currentFieldToken.current.set(k, t)
        myToken.set(k, t)
      }
      setDetail((prev) =>
        prev && prev.row ? { ...prev, row: { ...prev.row, ...patch } } : prev,
      )
      return patchJob(jobId, patch)
        .then((res): SaveResult => {
          onRowPatched?.(jobId, { ...patch, ...res.autofilled })
          // A status can create the application (an applied status does),
          // so its standing is read again; the rest of the panel is
          // already what was just written. A failed re-read keeps the
          // standing it showed, which the next open reads afresh.
          if (patch.status !== undefined) {
            getJobDetail(jobId)
              .then((d) =>
                setDetail((prev) =>
                  prev && prev.job.id === d.job.id
                    ? { ...prev, application: d.application }
                    : prev,
                ),
              )
              .catch(() => {})
          }
          return { ok: true }
        })
        .catch((e: unknown): SaveResult => {
          // A failed write must not leave the field looking saved: put
          // back only the keys this patch touched, so a different
          // field's optimistic update (already layered on top of this
          // snapshot) is not clobbered by reverting the whole row. And
          // only the keys whose token this write still owns: a newer
          // write to the same field (already in flight, or already
          // succeeded) owns a higher token by now, so this older
          // failure must not revert what it just wrote.
          if (prevRow) {
            const revert = Object.fromEntries(
              touched
                .filter(
                  (k) => currentFieldToken.current.get(k) === myToken.get(k),
                )
                .map((k) => [k, prevRow[k]]),
            ) as Partial<NonNullable<JobDetail['row']>>
            if (Object.keys(revert).length > 0) {
              setDetail((prev) =>
                prev && prev.row
                  ? { ...prev, row: { ...prev.row, ...revert } }
                  : prev,
              )
            }
          }
          const message =
            e instanceof Error && e.message
              ? e.message
              : 'that change did not save'
          toast.error(message)
          return { ok: false, message }
        })
    },
    [jobId, onRowPatched, detail],
  )
  const saveField = useCallback(
    (field: keyof JobPatch, value: string | null): Promise<SaveResult> =>
      savePatch({ [field]: value } as JobPatch),
    [savePatch],
  )

  const job = detail?.job

  return (
    <Drawer
      open={jobId !== null}
      onClose={onClose}
      title={
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate text-sm text-[var(--x-ink)]">
            {job
              ? `${job.company || 'Unknown company'} · ${job.title ?? ''}`
              : 'Job detail'}
          </span>
          {detail?.row?.status !== undefined && (
            <StatusSelect
              value={detail?.row?.status ?? null}
              onChange={(next) => savePatch({ status: next })}
              className="shrink-0"
            />
          )}
        </span>
      }
    >
      {failed && (
        <Notice tone="danger">
          Could not load this job&apos;s detail. Close the panel and try again.
        </Notice>
      )}
      {!failed && detail === null && (
        <div className="space-y-4">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      )}
      {detail !== null && job && (
        <div className="space-y-4">
          <PostingFacts job={job} />

          <PostingSignals signals={detail.signals} />
          <ApplicationStanding detail={detail} />
          {/* Every reason this posting is, or is not, on the board, in one
              place: the shared checks, then each of the person's filters and
              their board, stage by stage (GET /user/jobs/{id}/path). */}
          <DecisionPathSection
            jobId={job.id}
            // A re-check can finish after the drawer moved to another job;
            // its verdict belongs to the job it was started for, so it
            // lands only while that job is still the one shown.
            onClosedVerdict={(verdict) => {
              setDetail((prev) =>
                prev && prev.job.id === job.id
                  ? { ...prev, job: { ...prev.job, closed_verdict: verdict } }
                  : prev,
              )
            }}
            modelChoice={modelChoice}
            setModelChoice={setModelChoice}
          />

          <YourRowSection row={detail.row} saveField={saveField} />

          {/* The form's free-response questions, drafted here (by
              presence: the panel renders nothing on an older API). */}
          <DrawerSection label="Application answers">
            {jobId !== null && <ApplicationPanel jobId={jobId} />}
          </DrawerSection>

          <StatusTimeline history={detail.history} />
          <NextStepAction row={detail.row} savePatch={savePatch} />
          <PostingText
            content={detail.content}
            fetchedAt={detail.content_fetched_at}
          />
        </div>
      )}
    </Drawer>
  )
}
