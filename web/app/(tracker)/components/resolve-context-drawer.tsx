'use client'

import { useEffect, useState } from 'react'
import {
  Btn,
  Drawer,
  DrawerSection,
  LoadState,
  PanelHead,
  Signal,
  Skeleton,
  Tag,
} from '@/app/admin/ui/kit'
import { humanize } from '@/app/admin/lib/format'
import { getFullMessage, readThread } from '@/lib/jobs/tracker/client'
import { JobDetailDrawer } from './job-detail-drawer'
import { MessageDocument } from './message-reader'
import { PipelineDetailView } from './pipeline-detail'
import { ImpliesSignal, ResolveAnswerBlock } from './resolve-item-card'
import { ThreadTimeline } from './thread-reader'
import type {
  FullMessage,
  ResolveChoice,
  ResolveItem,
  ThreadRead,
} from '@/lib/jobs/tracker/types'

/** The header line: who this decision is about. */
function titleFor(item: ResolveItem): string {
  const company =
    item.application?.company_name ?? item.message?.extracted_company
  const title = item.application?.title ?? item.message?.extracted_title
  if (company && title) return `${company} · ${title}`
  if (company) return company
  if (title) return title
  return humanize(item.kind)
}

/**
 * One fetch, four states. A failed load renders as a failure and never as
 * an empty result: "no messages" about a request that died claims
 * something about the mailbox that nobody verified.
 */
function useLoad<T>(key: number, load: (key: number) => Promise<T>) {
  const [data, setData] = useState<T | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')
  useEffect(() => {
    let stale = false
    setState('loading')
    setData(null)
    load(key)
      .then((d) => {
        if (stale) return
        setData(d)
        setState('ok')
      })
      .catch(() => !stale && setState('error'))
    // The drawer can move to another item while a fetch is in flight;
    // a late response for the old item must not land on the new one.
    return () => {
      stale = true
    }
    // `load` is a module-level API function on every call site.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return { data, state }
}

/**
 * The message that produced this item, as the document it is.
 *
 * This deliberately still fetches even when the conversation below it has
 * already read the same message, which is about 99% of opens (1,149 of
 * 1,159 conversations hold one message). Reusing the thread's copy was
 * tried and reverted: `ThreadMessage` has no `to_emails`, `source`,
 * `prefilter_hit` or `prefilter_reason`, so building a `FullMessage` from
 * it means putting nulls in four slots that often have values, and the
 * "to ..." line, the "via ..." line and the prefilter footnote silently
 * stop appearing. A round trip is cheap; quietly dropping information the
 * reader was shown a moment ago is not, and a payload field that is not
 * in the response type is not a field we may assume exists.
 *
 * The fix is server-side: carry those fields on the thread read, then
 * this becomes lossless and the duplicate fetch can go.
 */
function MessageSection({ messageId }: { messageId: number }) {
  const { data, state } = useLoad<FullMessage>(messageId, getFullMessage)
  return (
    <DrawerSection>
      <PanelHead title="This message" className="mb-2" />
      {state === 'loading' && <Skeleton className="h-40 w-full rounded" />}
      {state === 'error' && <LoadState state="error" noun="this message" />}
      {state === 'ok' && data && <MessageDocument msg={data} />}
    </DrawerSection>
  )
}

/** The provider thread around that message. */
function ConversationSection({ messageId }: { messageId: number }) {
  const { data, state } = useLoad<ThreadRead>(messageId, readThread)
  return (
    <DrawerSection>
      <PanelHead title="Conversation" className="mb-2" />
      {state === 'loading' && <Skeleton className="h-24 w-full rounded" />}
      {state === 'error' && (
        <LoadState state="error" noun="this conversation" />
      )}
      {state === 'ok' &&
        data &&
        /* Almost every provider thread here is the message alone (1,149 of
           1,159 measured), so a one-entry timeline would dress the message
           just shown as new information. The application section below is
           where the real history lives. */
        (data.messages.length <= 1 ? (
          <p className="text-sm text-[var(--x-ash)]">
            No other messages in this conversation.
          </p>
        ) : (
          <ThreadTimeline data={data} />
        ))}
    </DrawerSection>
  )
}

/**
 * Everything the app already knows about one queue item, beside the verbs
 * that answer it.
 *
 * Composed by PRESENCE, exactly like the card: an item with a message gets
 * the message and its thread, one with an application gets the
 * application's whole pipeline record, and a kind this build has never
 * heard of still gets whatever its payload carries. No section is gated on
 * `kind`, so a fifth decision type costs this drawer nothing.
 */
export function ResolveContextDrawer({
  item,
  busy,
  error,
  onClose,
  onChoose,
  onChanged,
}: {
  item: ResolveItem | null
  busy: boolean
  /** The open item's own last answer failing, same as the card's. */
  error?: string
  onClose: () => void
  onChoose: (choice: ResolveChoice, target?: number) => void
  /** A correction inside PipelineDetailView changed data this queue was
   *  built from, so the list behind the drawer may now be stale. */
  onChanged: () => void
}) {
  return (
    <Drawer
      open={item !== null}
      onClose={onClose}
      title={
        <div className="min-w-0 truncate text-sm text-[var(--x-ink)]">
          {item ? titleFor(item) : ''}
        </div>
      }
    >
      {/* Keyed by item so section state (fetches, the posting drawer,
          a half-picked target) never survives into a different item. */}
      {item && (
        <ContextBody
          key={item.id}
          item={item}
          busy={busy}
          error={error}
          onChoose={onChoose}
          onChanged={onChanged}
        />
      )}
    </Drawer>
  )
}

function ContextBody({
  item,
  busy,
  error,
  onChoose,
  onChanged,
}: {
  item: ResolveItem
  busy: boolean
  error?: string
  onChoose: (choice: ResolveChoice, target?: number) => void
  onChanged: () => void
}) {
  const [postingOpen, setPostingOpen] = useState(false)
  const jobId = item.application?.job_id

  return (
    <div className="space-y-4">
      <section>
        {item.application?.stage && (
          <div className="mb-2">
            <Tag tone="neutral">{humanize(item.application.stage)}</Tag>
          </div>
        )}
        {/* The same sentence the card shows, because the claim about what
            answering does must not change between the two surfaces. */}
        {item.implies && <ImpliesSignal implies={item.implies} />}
      </section>

      {item.message && <MessageSection messageId={item.message.id} />}
      {item.message && <ConversationSection messageId={item.message.id} />}

      {item.application && (
        <DrawerSection>
          <PanelHead title="Application" className="mb-2" />
          {/* The full pipeline record, corrections included: a wrong match
              is often WHY a proposal is wrong, and fixing it here beats
              answering a question built on it. */}
          <PipelineDetailView id={item.application.id} onChanged={onChanged} />
        </DrawerSection>
      )}

      {item.application && jobId !== undefined && (
        <DrawerSection>
          <PanelHead title="Posting" className="mb-2" />
          <Btn variant="outline" onClick={() => setPostingOpen(true)}>
            Open the posting on your board
          </Btn>
        </DrawerSection>
      )}
      {/* No posting and no `implies` block: state the consequence once.
          When `implies` is present its reason already carries this exact
          fact in the header, and twice in one drawer reads as nagging. */}
      {item.application && jobId === undefined && !item.implies && (
        <DrawerSection>
          <Signal>
            This application has no posting on your board, so accepting records
            the answer and moves nothing.
          </Signal>
        </DrawerSection>
      )}

      <DrawerSection>
        {error && (
          <p className="mb-2 text-xs text-[var(--x-danger)]">{error}</p>
        )}
        {/* The same verbs, wired to the same handler as the card: success
            removes the row and closes this drawer through the one path. */}
        <ResolveAnswerBlock item={item} busy={busy} onChoose={onChoose} />
      </DrawerSection>

      {jobId !== undefined && (
        <JobDetailDrawer
          jobId={postingOpen ? String(jobId) : null}
          onClose={() => setPostingOpen(false)}
        />
      )}
    </div>
  )
}
