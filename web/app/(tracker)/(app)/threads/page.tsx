'use client'

import { useState } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import {
  ConnectionFooter,
  ConnectionRows,
  Ledger,
  LedgerHead,
  PageHeader,
  Panel,
  RefreshButton,
  RowChevron,
  SubLine,
  TabRow,
  Tag,
  Td,
  Th,
  Toolbar,
  Tr,
  quietLink,
  useConnection,
} from '@/app/admin/ui/kit'
import { ViewBar } from '@/app/admin/ui/views'
import { fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import { useDebouncedValue } from '@/app/admin/lib/use-debounced-value'
import { listThreads } from '@/lib/jobs/tracker/client'
import type { MailThread, MailThreadList } from '@/lib/jobs/tracker/types'
import { trackerViewStore } from '@/lib/jobs/tracker/views'
import { ThreadReader } from '@/app/(tracker)/components/thread-reader'
import { asListError } from '@/app/(tracker)/components/list-error'

/** true/false/either, from a param that only ever means "needs attention". */
function triFrom(v: string | null | undefined): boolean | null {
  return v === 'true' ? true : v === 'false' ? false : null
}

/**
 * Mail as conversations, because that is the unit a person thinks in.
 *
 * 19,995 messages sit in 4,141 exchanges, so roughly two thirds of the
 * rows on a message list were context for some other row. The threading
 * is the API's, not a grouping of the page: grouping client-side gives
 * partial threads at every page boundary, and a thread that looks two
 * messages long because the third is on page two is worse than no
 * threading.
 *
 * "Needs attention" is job-related mail that reached no application. It is
 * deliberately NOT unread: nothing in this system tracks reading, and
 * inventing it would create a second inbox to keep.
 */
export default function ThreadsPage() {
  // useSearchParams (not window.location in an initializer): the server
  // render sees the same values as the client's first render, so a deep
  // link hydrates without a mismatch.
  const initial = useSearchParams()
  const [needsAttention, setNeedsAttention] = useState<boolean | null>(() =>
    triFrom(initial.get('needs_attention')),
  )
  const [search, setSearch] = useState(() => initial.get('q') ?? '')
  const [deepLinked] = useState(() =>
    ['needs_attention', 'q'].some((k) => initial.has(k)),
  )
  const debouncedSearch = useDebouncedValue(search, 300)
  const [reading, setReading] = useState<number | null>(null)

  const list = useConnection<MailThread, MailThreadList>({
    query: JSON.stringify([needsAttention, debouncedSearch]),
    nodeKey: (t) => t.thread_id,
    rememberAs: 'job-tracker:threads',
    fetchPage: (after, first) =>
      listThreads({
        needs_attention: needsAttention ?? undefined,
        q: debouncedSearch || undefined,
        first,
        after,
      }).catch((e: unknown) => {
        throw asListError(e)
      }),
  })

  return (
    <div>
      <PageHeader
        title="Conversations"
        count={list.total !== null ? fmtInt(list.total) : undefined}
        description="Your mail as exchanges rather than as messages."
        actions={
          <RefreshButton onClick={list.refresh} loading={list.refreshing} />
        }
      />

      <Panel flush>
        <div className="px-4 pt-3">
          <TabRow
            tabs={[
              {
                label: 'All',
                active: needsAttention === null,
                onClick: () => setNeedsAttention(null),
              },
              {
                label: 'Needs attention',
                active: needsAttention === true,
                onClick: () =>
                  setNeedsAttention(needsAttention === true ? null : true),
              },
            ]}
          />
        </div>
        <Toolbar
          search={search}
          onSearch={setSearch}
          placeholder="Search subject, participants…"
        />
        <ViewBar
          surface="threads"
          store={trackerViewStore}
          pristine={!deepLinked}
          current={{
            needs_attention:
              needsAttention === null ? '' : String(needsAttention),
            q: search,
          }}
          onApply={(p) => {
            setNeedsAttention(triFrom(p.needs_attention))
            setSearch(p.q ?? '')
          }}
        />

        <Ledger minW={720} busy={list.switching}>
          <LedgerHead>
            <Th>Conversation</Th>
            <Th>Last activity</Th>
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {list.nodes.map((t) => (
              // A row with no readable message must not wear the
              // open-a-drawer costume: Tr only supplies the pointer,
              // wash and keyboard handling when it is given an onOpen,
              // so a thread with nothing to read gets none of it (the
              // affordance law mirrored).
              <Tr
                key={t.thread_id}
                onOpen={
                  t.latest_message_id
                    ? () => setReading(t.latest_message_id)
                    : undefined
                }
                label={
                  t.latest_message_id
                    ? `Open conversation: ${t.subject || '(no subject)'}`
                    : undefined
                }
              >
                <Td>
                  {/* The subject is the subject; everything else on the
                      row is a label-register fact about it. */}
                  <span className="flex flex-wrap items-baseline gap-x-2">
                    <span className="min-w-0 flex-1 truncate text-[var(--x-ink)]">
                      {t.subject || '(no subject)'}
                    </span>
                    {t.message_count > 1 && (
                      <span className="shrink-0 text-[11px] text-[var(--x-ash)] tabular-nums">
                        {fmtInt(t.message_count)} messages
                      </span>
                    )}
                    {t.needs_attention && (
                      <Tag tone="neutral">reached nothing</Tag>
                    )}
                  </span>
                  <SubLine className="mt-1 truncate">
                    {t.participants.join(', ')}
                    {t.kinds.length > 0 && (
                      <> · {t.kinds.map(humanize).join(', ')}</>
                    )}
                    {t.application_id !== null && (
                      <>
                        {' · '}
                        <Link
                          href={`/pipeline?id=${t.application_id}`}
                          onClick={(e) => e.stopPropagation()}
                          className={`text-[var(--x-ink)] ${quietLink}`}
                        >
                          in your pipeline
                        </Link>
                      </>
                    )}
                  </SubLine>
                </Td>
                <Td nowrap className="tabular-nums">
                  {fmtDateTime(t.last_activity_at)}
                </Td>
                {t.latest_message_id ? (
                  <RowChevron />
                ) : (
                  <td className="w-8 px-2" />
                )}
              </Tr>
            ))}
            <ConnectionRows list={list} cells={['wide', 'text', 'chevron']} />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="conversations"
          empty={
            // Filter VALUES, not the key's string shape (see mail).
            needsAttention === null && !debouncedSearch
              ? 'No conversations yet. Connect Gmail under Preferences and they arrive here.'
              : 'No conversations match these filters.'
          }
        />
      </Panel>

      <ThreadReader messageId={reading} onClose={() => setReading(null)} />
    </div>
  )
}
