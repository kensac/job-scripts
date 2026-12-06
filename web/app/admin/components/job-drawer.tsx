'use client'

import { useState } from 'react'
import { toast } from 'sonner'
import {
  ConfirmBtn,
  Drawer,
  DrawerSection,
  ExtLink,
  Input,
  ConnectionFooter,
  Notice,
  Skeleton,
  TableSkeleton,
  Tag,
  Timeline,
  TimelineEntry,
  quietLink,
  statusTone,
  useListWindow,
} from '@/app/admin/ui/kit'
import { ResponseDetail } from './response-detail'
import { DecisionPath } from './decision-path'
import type { PathStep } from '../lib/decision-path'
import type { QueryRow } from '@/app/admin/lib/types'
import { errorMessage, fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import { useJsonResource } from '../lib/use-json-resource'
import { BASE_PATH } from '@/lib/base-path'

function parseResponses(payload: unknown): QueryRow[] {
  const data = payload as { responses?: QueryRow[] } | null
  if (!Array.isArray(data?.responses)) throw new Error('bad shape')
  return data.responses
}

export function JobDrawer({
  url,
  onClose,
  boardUser,
}: {
  url: string | null
  onClose: () => void
  /** A user id: the path shows that person's filters and personal board
   * instead of every board and filter. */
  boardUser: string | null
}) {
  const {
    data: responses,
    loading,
    error,
  } = useJsonResource(
    url === null
      ? null
      : `${BASE_PATH}/admin/api/jobs/responses?url=${encodeURIComponent(url)}`,
    parseResponses,
    0,
  )
  // A re-check from the path records a new verdict; the path reads it again.
  const [pathRevision, setPathRevision] = useState(0)
  const [expanded, setExpanded] = useState<{
    url: string | null
    id: number | null
  } | null>(null)
  const openId =
    expanded?.url === url ? expanded.id : (responses?.[0]?.id ?? null)

  const head = responses?.find((r) => r.company || r.job_title)
  const totalTokens =
    responses?.reduce((s, r) => s + (r.total_tokens ?? 0), 0) ?? 0
  // A URL rechecked hundreds of times has hundreds of responses; the list
  // window is the same one the list pages use, so a heavily-rechecked
  // posting does not render every row at once.
  const responsesWindow = useListWindow(responses ?? [])
  // `current` marks the verdict in force (the kit's one sanctioned
  // distinction), found by timestamp since the order the API returns is
  // not a contract here.
  const newestResponseAt =
    responses && responses.length > 0
      ? responses.reduce(
          (m, r) => (r.created_at > m ? r.created_at : m),
          responses[0].created_at,
        )
      : null

  return (
    <Drawer
      open={url !== null}
      onClose={onClose}
      title={<span className="text-sm text-[var(--x-ink)]">Job detail</span>}
    >
      {loading && <JobDrawerSkeleton />}
      {error && (
        <Notice tone="danger">
          Could not load this job&apos;s responses. Close the panel and try
          again; if it keeps happening, the tracker API may be down.
        </Notice>
      )}
      {url && (
        <DrawerSection label="How it got here">
          <DecisionPath
            endpoint={`${BASE_PATH}/admin/api/jobs/path?url=${encodeURIComponent(url)}${
              boardUser ? `&board_user=${encodeURIComponent(boardUser)}` : ''
            }`}
            revision={pathRevision}
            actions={(step, _consumer, path) => (
              <PathRecheck
                jobId={path.job_id}
                step={step}
                onDone={() => setPathRevision((value) => value + 1)}
              />
            )}
          />
        </DrawerSection>
      )}
      {responses && (
        <div className="space-y-4">
          <div className="space-y-1">
            <div className="text-[var(--x-ink)]">
              {head?.job_title || 'Untitled role'}
            </div>
            <div className="text-sm text-[var(--x-slate)]">
              {head?.company || 'Unknown company'}
            </div>
            {url && (
              <ExtLink
                href={url}
                className={`block text-xs break-all text-[var(--x-slate)] ${quietLink}`}
              >
                {url}
              </ExtLink>
            )}
            <div className="flex flex-wrap gap-1.5 pt-1">
              <Tag tone="quiet">{responses.length} responses</Tag>
              <Tag tone="quiet">{fmtInt(totalTokens)} tokens</Tag>
            </div>
          </div>

          {/* The admin's manual overrides on the posting itself, in the one
              place every surface reaches it from (Jobs, Responses, Reports):
              close it for everyone, fetch it again, or fix its listing.
              Needs the catalog job id, which the responses carry when the
              url is still in the catalog. */}
          {head?.job_id != null && (
            <Overrides
              key={head.job_id}
              jobId={String(head.job_id)}
              company={head.company ?? ''}
              title={head.job_title ?? ''}
            />
          )}

          <Timeline>
            {responsesWindow.rows.map((r) => {
              const expanded = openId === r.id
              return (
                <TimelineEntry
                  key={r.id}
                  current={r.created_at === newestResponseAt}
                >
                  <button
                    onClick={() =>
                      setExpanded({ url, id: expanded ? null : r.id })
                    }
                    className="flex w-full flex-wrap items-center gap-2 text-left"
                  >
                    <Tag tone="quiet">{r.check_type}</Tag>
                    <Tag tone={statusTone(r.status)}>{r.status}</Tag>
                    <span className="text-xs text-[var(--x-slate)]">
                      {fmtDateTime(r.created_at)}
                    </span>
                  </button>
                  {expanded && (
                    <div className="mt-2">
                      <ResponseDetail row={r} hideUrl />
                    </div>
                  )}
                </TimelineEntry>
              )
            })}
          </Timeline>
          <ConnectionFooter
            list={responsesWindow}
            noun="responses"
            empty="No responses recorded for this posting."
            className="px-0"
          />
        </div>
      )}
    </Drawer>
  )
}

/** Layout-matched loading state: a header block plus a few list rows, so
 *  the drawer does not shift once the responses land. */
function JobDrawerSkeleton() {
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Skeleton className="h-4 w-56" />
        <Skeleton className="h-3.5 w-36" />
        <Skeleton className="h-3 w-full max-w-sm" />
        <div className="flex gap-1.5 pt-1">
          <Skeleton className="h-5 w-28 rounded" />
          <Skeleton className="h-5 w-20 rounded" />
        </div>
      </div>
      <TableSkeleton rows={4} cols={3} />
    </div>
  )
}

/**
 * Close, re-scrape, or correct one posting for every user. The same
 * proxy calls the report drawer makes; the two surfaces must not drift.
 */
function Overrides({
  jobId,
  company: company0,
  title: title0,
}: {
  jobId: string
  company: string
  title: string
}) {
  const [company, setCompany] = useState(company0)
  const [title, setTitle] = useState(title0)
  const [writing, setWriting] = useState(false)
  const [closed, setClosed] = useState(false)

  const post = (body: Record<string, unknown>, ok: string, fail: string) => {
    setWriting(true)
    return fetch(`${BASE_PATH}/admin/api/admin-jobs`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ job_id: jobId, ...body }),
    })
      .then(async (res) => {
        if (res.ok) return res.json()
        const d = (await res.json().catch(() => null)) as {
          code?: string
          error?: unknown
        } | null
        throw Object.assign(new Error(errorMessage(d) ?? String(res.status)), {
          code: d?.code,
          status: res.status,
        })
      })
      .then(() => {
        toast.success(ok)
        return true
      })
      .catch((e: { code?: string }) => {
        // Already running: not a failure, the result lands on its own.
        if (e.code === 'IN_PROGRESS')
          toast('Already queued for this posting; it finishes on its own.')
        else toast.error(fail)
        return false
      })
      .finally(() => setWriting(false))
  }

  const applyFix = () => {
    const patch: Record<string, unknown> = { job_id: jobId }
    if (company.trim() && company.trim() !== company0)
      patch.company = company.trim()
    if (title.trim() && title.trim() !== title0) patch.title = title.trim()
    if (Object.keys(patch).length === 1) {
      toast('Nothing changed; edit the company or the title first.')
      return
    }
    setWriting(true)
    fetch(`${BASE_PATH}/admin/api/admin-jobs`, {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(patch),
    })
      .then((res) =>
        res.ok ? res.json() : Promise.reject(new Error(String(res.status))),
      )
      .then(() => toast.success('Listing updated for everyone.'))
      .catch(() => toast.error('could not update the listing'))
      .finally(() => setWriting(false))
  }

  return (
    <DrawerSection label="Overrides" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {closed ? (
          <Tag tone="quiet">
            posting closed: it no longer appears on any board
          </Tag>
        ) : (
          <ConfirmBtn
            variant="outline"
            className="text-[var(--x-danger)]"
            confirm="Remove it from every board?"
            disabled={writing}
            onConfirm={() =>
              void post(
                {
                  action: 'close',
                  reason: 'closed by admin from the job drawer',
                },
                'Posting closed for everyone.',
                'could not close the posting',
              ).then((succeeded) => {
                if (succeeded) setClosed(true)
              })
            }
          >
            Close the posting
          </ConfirmBtn>
        )}
        <ConfirmBtn
          variant="outline"
          confirm="Re-scrape and overwrite details?"
          disabled={writing}
          onConfirm={() =>
            void post({}, 'Re-scrape queued.', 'could not queue the re-scrape')
          }
        >
          Re-scrape
        </ConfirmBtn>
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        <Input
          aria-label="Company"
          placeholder="company"
          value={company}
          onChange={(e) => setCompany(e.target.value)}
        />
        <Input
          aria-label="Title"
          placeholder="title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </div>
      <ConfirmBtn
        variant="primary"
        confirm="Overwrite for everyone?"
        disabled={writing}
        onConfirm={applyFix}
      >
        Apply fix globally
      </ConfirmBtn>
    </DrawerSection>
  )
}

/** Re-run the check behind one step of a posting's path: closed or clearance
 * by type, a board's or filter's question by its prompt hash (the verdict
 * cache key, as the response view re-runs it). */
function PathRecheck({
  jobId,
  step,
  onDone,
}: {
  jobId: number
  step: PathStep
  onDone: () => void
}) {
  const [running, setRunning] = useState(false)
  const check =
    step.check === 'closed' || step.check === 'clearance'
      ? step.check
      : step.stage === 'verdict' && step.prompt_hash
        ? `hash:${step.prompt_hash}`
        : null
  if (
    check === null ||
    (step.outcome !== 'passed' && step.outcome !== 'failed')
  )
    return null
  return (
    <ConfirmBtn
      className="h-6 shrink-0 px-1.5 text-xs"
      title="Re-fetches the live posting and records a fresh verdict; this can change who sees it."
      disabled={running}
      confirm="Record a new verdict?"
      onConfirm={() => {
        setRunning(true)
        fetch(`${BASE_PATH}/admin/api/checks/run`, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ job_id: jobId, check }),
        })
          .then(async (r) => {
            const d = (await r.json()) as {
              status?: string
              error?: { code?: string; message?: string }
            }
            if (!r.ok)
              throw new Error(d.error?.message ?? 'the re-check failed')
            toast.success(`Re-checked: ${d.status ?? 'recorded'}`)
            onDone()
          })
          .catch((e: Error) => toast.error(e.message))
          .finally(() => setRunning(false))
      }}
    >
      {running ? 'Fetching…' : 'Re-check'}
    </ConfirmBtn>
  )
}
