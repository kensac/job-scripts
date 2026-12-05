'use client'

import { useEffect, useState } from 'react'
import {
  LoadState,
  Drawer,
  Signal,
  Skeleton,
  Tag,
  Timeline,
  TimelineEntry,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import { readThread } from '@/lib/jobs/tracker/client'
import { MailBody } from './html-mail-body'
import type { ThreadRead, ThreadMessage } from '@/lib/jobs/tracker/types'

/** First line of a body, for a collapsed message. The CSS `truncate` class
 *  on its container clamps it to one line, so this only needs to find that
 *  line, not also cut it short itself (a JS slice cut mid-word, on top of
 *  a CSS truncation already doing the same job). */
function firstLine(body: string | null): string {
  if (!body) return ''
  const line = body.split('\n').find((l) => l.trim().length > 0) ?? ''
  return line.trim()
}

/**
 * The exchange itself, oldest first, with the latest message open.
 *
 * Shared between the ThreadReader drawer and the resolve context drawer's
 * Conversation section, so the body lives outside any Drawer: nesting one
 * drawer inside another was the alternative, and it dims twice.
 */
export function ThreadTimeline({ data }: { data: ThreadRead }) {
  const [expanded, setExpanded] = useState<Set<number>>(() => {
    const last = data.messages[data.messages.length - 1]
    return new Set(last ? [last.id] : [])
  })

  // The latest is open; everything before it is context. Reset when the
  // caller loads a different thread into the same mounted component.
  useEffect(() => {
    const last = data.messages[data.messages.length - 1]
    setExpanded(new Set(last ? [last.id] : []))
  }, [data])

  const toggle = (id: number) =>
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  return (
    <div className="space-y-4">
      {/* Said before the messages, because a reader who does not know
          they are seeing a slice will read the slice as the whole. */}
      {data.truncated && (
        <Signal>
          Showing {fmtInt(data.messages.length)} of {fmtInt(data.total)}{' '}
          messages. This thread id is reused by a mailing list, so it is not one
          conversation so much as one label.
        </Signal>
      )}

      <Timeline>
        {data.messages.map((m: ThreadMessage) => {
          const open = expanded.has(m.id)
          const last = m.id === data.messages[data.messages.length - 1]?.id
          return (
            <TimelineEntry key={m.id} current={last}>
              <button
                type="button"
                onClick={() => toggle(m.id)}
                className="block w-full text-left"
              >
                <div className="flex flex-wrap items-baseline gap-x-2 text-sm">
                  <span className="min-w-0 flex-1 truncate text-[var(--x-ink)]">
                    {m.from_name || m.from_email || 'unknown sender'}
                  </span>
                  {m.kind && <Tag tone="neutral">{humanize(m.kind)}</Tag>}
                </div>
                <div className="text-[11px] text-[var(--x-ash)]">
                  {fmtDateTime(m.sent_at)}
                  {m.application_id && m.company_name && (
                    <> · matched to {m.company_name}</>
                  )}
                </div>
                {!open && firstLine(m.body_text) && (
                  <div className="mt-1 truncate text-xs text-[var(--x-ash)]">
                    {firstLine(m.body_text)}
                  </div>
                )}
              </button>
              {/* The same renderer as the reader, so a thread entry and
                  the message it is do not look like two products. */}
              {open && (
                <div className="mt-2">
                  <MailBody
                    html={m.body_html}
                    text={m.body_text}
                    blockedCount={m.blocked_remote_content ?? 0}
                    compact
                  />
                </div>
              )}
            </TimelineEntry>
          )
        })}
      </Timeline>
    </div>
  )
}

/**
 * The exchange, in a drawer of its own.
 *
 * A third of this mail has been read out of context: 19,995 messages sit
 * in 4,141 conversations, and a rejection means something different when
 * you can see the two messages before it. Prior messages collapse to
 * sender and first line so the shape of the exchange is legible at a
 * glance, and the one that prompted the visit is expanded.
 */
export function ThreadReader({
  messageId,
  onClose,
}: {
  messageId: number | null
  onClose: () => void
}) {
  const [data, setData] = useState<ThreadRead | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')

  useEffect(() => {
    if (messageId === null) return
    // Opening another conversation races two reads; a slow early response
    // must not land over the one now on screen.
    let stale = false
    setState('loading')
    setData(null)
    readThread(messageId)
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
  }, [messageId])

  return (
    <Drawer
      open={messageId !== null}
      onClose={onClose}
      title={
        <div className="min-w-0 truncate text-sm text-[var(--x-ink)]">
          {data?.messages[0]?.subject || 'Conversation'}
        </div>
      }
    >
      {state === 'loading' && <Skeleton className="h-80 w-full rounded" />}
      {state === 'error' && (
        <LoadState state="error" noun="this conversation" />
      )}
      {state === 'ok' && data && <ThreadTimeline data={data} />}
    </Drawer>
  )
}
