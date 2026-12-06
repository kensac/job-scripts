'use client'

import { useEffect, useState } from 'react'
import { Drawer, Skeleton, LoadState } from '@/app/admin/ui/kit'
import { fmtDateTime } from '@/app/admin/lib/format'
import { getFullMessage } from '@/lib/jobs/tracker/client'
import { MailBody } from './html-mail-body'
import type { FullMessage } from '@/lib/jobs/tracker/types'

/**
 * A loaded message, rendered as the document it is, not as a panel of our
 * fields. We are displaying someone else's email, the way a PDF viewer
 * displays a PDF: a mail-client header, then the body as content. A
 * definition list of From/Sent/To made it look like our record of a
 * message rather than the message.
 *
 * Shared between the MessageReader drawer and the resolve context drawer's
 * "This message" section, which is why it takes the message rather than
 * fetching one: the two callers own their own load states.
 */
export function MessageDocument({ msg }: { msg: FullMessage }) {
  return (
    <article className="space-y-4">
      <header className="space-y-1 border-b border-[var(--x-hair)] pb-4">
        {/* h2, not h1: this renders inside a Drawer on top of the page's
            own h1 (mail/page.tsx, mail/unmatched/page.tsx), and a second
            h1 duplicated the document outline. */}
        <h2 className="text-base leading-snug text-[var(--x-ink)]">
          {msg.subject || '(no subject)'}
        </h2>
        <div className="text-sm text-[var(--x-slate)]">
          {msg.from_name ? (
            <>
              {msg.from_name}{' '}
              <span className="break-all text-[var(--x-ash)]">
                &lt;{msg.from_email}&gt;
              </span>
            </>
          ) : (
            <span className="break-all">{msg.from_email}</span>
          )}
        </div>
        <div className="text-xs text-[var(--x-ash)]">
          {fmtDateTime(msg.sent_at)}
          {msg.to_emails.length > 0 && <> · to {msg.to_emails.join(', ')}</>}
          {msg.source && <> · via {msg.source}</>}
        </div>
      </header>

      {/* The one body renderer (rendered by default, text on request);
          sandboxing and the read-receipt gate live inside it. */}
      <MailBody
        html={msg.body_html}
        text={msg.body_text}
        blockedCount={msg.blocked_remote_content}
      />

      {/* Ours, not the sender's, so it sits after the document rather
          than inside it. The prefilter gates nothing; a hit only says
          it matched. */}
      {msg.prefilter_hit && (
        <p className="border-t border-[var(--x-hair)] pt-3 text-xs text-[var(--x-ash)]">
          Our prefilter matched this message
          {msg.prefilter_reason ? `: ${msg.prefilter_reason}` : ''}. It gates
          nothing; nothing was dropped.
        </p>
      )}
    </article>
  )
}

/**
 * The message itself.
 *
 * Your own mail, without the admin view (cross-user, for administrators
 * only). This is the message and nothing else:
 * no classification history, no match attempts, no evidence block. Where
 * it went is already on the row that opened this, and why it went there is
 * the admin view's question rather than this one's.
 */
export function MessageReader({
  messageId,
  onClose,
}: {
  messageId: number | null
  onClose: () => void
}) {
  const [msg, setMsg] = useState<FullMessage | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')

  useEffect(() => {
    if (messageId === null) return
    // Opening another message races two reads; a slow early response
    // must not land over the one now on screen.
    let stale = false
    setState('loading')
    setMsg(null)
    getFullMessage(messageId)
      .then((m) => {
        if (stale) return
        setMsg(m)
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
          {msg?.subject || 'Message'}
        </div>
      }
    >
      {state === 'loading' && <Skeleton className="h-80 w-full rounded" />}
      {state === 'error' && <LoadState state="error" noun="this message" />}
      {state === 'ok' && msg && <MessageDocument msg={msg} />}
    </Drawer>
  )
}
