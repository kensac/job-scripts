'use client'

import { useCallback, useEffect, useState } from 'react'
import { Check, X } from 'lucide-react'
import { toast } from 'sonner'
import { fmtDateTime, humanize } from '@/app/admin/lib/format'
import { catalogOp as op } from '@/app/admin/lib/catalog-op'
import {
  Btn,
  ConnectionFooter,
  ExtLink,
  fetchListJson,
  quietLink,
  Input,
  Menu,
  Panel,
  Skeleton,
  Tag,
  useConnection,
} from '@/app/admin/ui/kit'
import { BASE_PATH } from '@/lib/base-path'

interface SourceRequest {
  id: string
  url: string
  note: string | null
  status: 'open' | 'added' | 'dismissed'
  resolution_note: string | null
  requester_email: string | null
  requester_name: string | null
  created_at: string
}

const STATUSES = ['open', 'added', 'dismissed', 'all'] as const

/**
 * Job boards users asked us to add. Resolving with a note reports back to
 * the requester's Sources page. Lives as the "Requests" tab of Sources.
 */
export function RequestsTab({
  onOpenCount,
}: {
  /** A string on purpose: without a served total the honest report for a
   *  full page is "50+", not the page length wearing a population's
   *  clothes. */
  onOpenCount?: (n: string) => void
}) {
  const [status, setStatus] = useState<(typeof STATUSES)[number]>('open')
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)

  const list = useConnection<SourceRequest>({
    query: status,
    nodeKey: (r) => r.id,
    fetchPage: (after, first, signal) => {
      const qs = new URLSearchParams({ status, first: String(first) })
      if (after) qs.set('after', after)
      return fetchListJson(
        `${BASE_PATH}/admin/api/source-requests?${qs}`,
        signal,
      )
    },
  })
  const requests = list.nodes
  // The open tab's total is the page header's count.
  useEffect(() => {
    if (status === 'open' && list.total !== null)
      onOpenCount?.(String(list.total))
  }, [status, list.total, onOpenCount])

  const resolve = useCallback(
    (id: string, action: 'added' | 'dismissed') => {
      setBusy(true)
      op({ op: 'request_resolve', id, action, note: notes[id] ?? '' })
        .then(() => {
          toast.success(action === 'added' ? 'Marked added.' : 'Dismissed.')
          list.refresh()
        })
        .catch(() => toast.error('could not resolve the request'))
        .finally(() => setBusy(false))
    },
    [notes, list],
  )

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 flex-1 text-[13px] text-[var(--x-slate)]">
          Boards users asked us to watch. Add the source on the Sources tab
          first, then mark the request added; your note shows up on the
          requester&apos;s page.
        </p>
        <Menu
          required
          value={status}
          onChange={(v) =>
            setStatus((v as (typeof STATUSES)[number]) ?? 'open')
          }
          placeholder="Open"
          label="Filter requests by status"
          options={STATUSES.map((s) => ({
            value: s,
            label: humanize(s),
          }))}
        />
      </div>

      {/* Placeholders sit in the cards' own grid, so the cards land where
          they stood. */}
      <div className="mt-4 grid items-start gap-4 lg:grid-cols-2">
        {list.status === 'loading' &&
          requests.length === 0 &&
          Array.from({ length: 2 }).map((_, i) => (
            <Skeleton key={i} className="h-28 rounded-lg" />
          ))}
        {requests.map((r) => (
          <Panel key={r.id}>
            <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
              <ExtLink
                href={r.url}
                className={`min-w-0 truncate font-mono text-sm text-[var(--x-ink)] ${quietLink}`}
              >
                {r.url}
              </ExtLink>
              <span className="text-xs text-[var(--x-ash)]">
                {r.requester_name || r.requester_email || 'unknown requester'} ·{' '}
                {r.created_at ? fmtDateTime(r.created_at) : ''}
              </span>
              {r.status !== 'open' && (
                <Tag tone={r.status === 'added' ? 'good' : 'quiet'}>
                  {r.status}
                </Tag>
              )}
            </div>
            {r.note && (
              <p className="mt-1 text-sm leading-relaxed text-[var(--x-slate)]">
                {r.note}
              </p>
            )}
            {r.resolution_note && (
              <p className="mt-1 text-xs leading-relaxed text-[var(--x-slate)]">
                Resolution: {r.resolution_note}
              </p>
            )}
            {r.status === 'open' && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <Input
                  aria-label="Note back to the requester"
                  placeholder="note back to the requester (optional)"
                  className="min-w-0 flex-1"
                  value={notes[r.id] ?? ''}
                  onChange={(e) =>
                    setNotes((prev) => ({ ...prev, [r.id]: e.target.value }))
                  }
                />
                <Btn
                  variant="outline"
                  disabled={busy}
                  onClick={() => resolve(r.id, 'added')}
                >
                  <Check className="h-3.5 w-3.5" strokeWidth={1.5} /> Added
                </Btn>
                <Btn
                  variant="ghost"
                  disabled={busy}
                  onClick={() => resolve(r.id, 'dismissed')}
                >
                  <X className="h-3.5 w-3.5" strokeWidth={1.5} /> Dismiss
                </Btn>
              </div>
            )}
          </Panel>
        ))}
      </div>
      <Panel flush className="mt-4">
        <ConnectionFooter
          list={list}
          noun="requests"
          empty="No requests in this state. People ask for new boards from their Sources page."
        />
      </Panel>
    </div>
  )
}
