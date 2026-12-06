'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { Btn, Input, Panel, PanelHead, Tag } from '@/app/admin/ui/kit'
import { humanize } from '@/app/admin/lib/format'
import {
  createSourceRequest,
  listSourceRequests,
} from '@/lib/jobs/tracker/client'
import type { JobSource, SourceRequest } from '@/lib/jobs/tracker/types'

/** Ask for a board the catalog lacks, and see what became of past asks. */
export function SourceRequestPanel({
  sources,
}: {
  sources: JobSource[] | null
}) {
  const [requests, setRequests] = useState<SourceRequest[]>([])
  const [requestUrl, setRequestUrl] = useState('')
  const [requestNote, setRequestNote] = useState('')

  useEffect(() => {
    listSourceRequests()
      .then(setRequests)
      .catch(() => {})
  }, [])

  const submitSourceRequest = useCallback(() => {
    const url = requestUrl.trim()
    if (!/^https?:\/\//.test(url)) {
      toast('Paste the full link to the job board, starting with https.')
      return
    }
    createSourceRequest(url, requestNote.trim() || undefined)
      .then((r) => {
        setRequests((prev) => [
          // Just filed: nothing has resolved it yet.
          { ...r, resolution_note: null, resolved_at: null },
          ...prev,
        ])
        setRequestUrl('')
        setRequestNote('')
        toast.success('Request sent. You will see the outcome here.')
      })
      .catch(() => toast.error('could not send the request'))
  }, [requestUrl, requestNote])

  const kindsSeen = useMemo(
    () =>
      [
        ...new Set((sources ?? []).map((s) => s.kind).filter(Boolean)),
      ].sort() as string[],
    [sources],
  )

  return (
    <Panel>
      <PanelHead
        title="Missing a job board?"
        description={
          // The formats we read come from the catalog itself (each
          // source carries its kind), so this sentence cannot go stale
          // the way the hand-written list of three did.
          <>
            Paste a link and we will try to add it for everyone.
            {kindsSeen.length > 0 &&
              ` Boards we read today: ${kindsSeen.map((k) => humanize(k)).join(', ')}.`}
          </>
        }
      />
      <div className="mt-2 space-y-2">
        <Input
          aria-label="Job board link"
          className="w-full font-mono text-xs"
          placeholder="https://github.com/…"
          value={requestUrl}
          onChange={(e) => setRequestUrl(e.target.value)}
        />
        <div className="flex gap-2">
          <Input
            aria-label="Anything we should know about this board"
            className="min-w-0 flex-1"
            placeholder="anything we should know (optional)"
            value={requestNote}
            onChange={(e) => setRequestNote(e.target.value)}
          />
          <Btn
            variant="primary"
            disabled={!requestUrl.trim()}
            onClick={submitSourceRequest}
          >
            Request
          </Btn>
        </div>
      </div>
      {requests.length > 0 && (
        <ul className="mt-3 space-y-2">
          {requests.map((r) => (
            <li
              key={r.id}
              className="rounded-md border border-[var(--x-hair)] p-2.5 text-xs"
            >
              <div className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate font-mono text-[var(--x-slate)]">
                  {r.url}
                </span>
                <Tag
                  tone={
                    r.status === 'added'
                      ? 'good'
                      : r.status === 'dismissed'
                        ? 'quiet'
                        : 'neutral'
                  }
                >
                  {r.status === 'open' ? 'requested' : r.status}
                </Tag>
              </div>
              {r.resolution_note && (
                <p className="mt-1 text-[var(--x-slate)]">
                  {r.resolution_note}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}
