'use client'

import { useEffect, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import {
  Btn,
  ConnectionFooter,
  ConnectionRows,
  Ledger,
  LedgerHead,
  Menu,
  MultiMenu,
  PageHeader,
  Panel,
  RefreshButton,
  RowChevron,
  SubLine,
  Tag,
  Td,
  Th,
  Toolbar,
  Tr,
  useConnection,
} from '@/app/admin/ui/kit'
import { ViewBar } from '@/app/admin/ui/views'
import { fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import { useDebouncedValue } from '@/app/admin/lib/use-debounced-value'
import { listUserMail, listMessageKinds } from '@/lib/jobs/tracker/client'
import { MESSAGE_KINDS_FALLBACK } from '@/lib/jobs/tracker/kinds'
import { trackerViewStore } from '@/lib/jobs/tracker/views'
import type { UserMailList, UserMailRow } from '@/lib/jobs/tracker/types'
import { MessageAssignModal } from '@/app/(tracker)/components/message-assign-modal'
import { MessageReader } from '@/app/(tracker)/components/message-reader'
import { asListError } from '@/app/(tracker)/components/list-error'

/** Comma list to a trimmed, empty-filtered set: shared by init and by
 *  ViewBar's onApply, which hands params back in the same shape. */
function asSet(v: string | null | undefined): string[] {
  return (v ?? '')
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean)
}

/**
 * A queue for working through mail that reached no application.
 *
 * Not the mail list with a filter. That page answers "what arrived and
 * where did it go"; this one exists to be emptied, so it defaults to
 * oldest first (a backlog is worked from the bottom, not skimmed from the
 * top) and puts the correction where the reader's eye already is.
 *
 * `matched=false` excludes deliberate refusals since API #237, so what is
 * left is genuine failures rather than 1,374 recruiter approaches that
 * belong to no application by design. Without that fix this queue would
 * have been mostly correct answers waiting to be "fixed".
 *
 * It filters and sorts through the same Toolbar/Menu the mail and pipeline
 * pages use. It had neither, and was the one page in this section still
 * boxed at `max-w-3xl` while its siblings ran full width - a queue of
 * thousands is not workable without a way to cut it down, and two pages
 * that filter differently teach two different products.
 */
export default function UnmatchedQueuePage() {
  // Served rather than copied: a client-side vocabulary stops offering a
  // kind the backend added and still looks correct. The fallback covers the
  // request being in flight or failing.
  const [kinds, setKinds] = useState<readonly string[]>(MESSAGE_KINDS_FALLBACK)
  useEffect(() => {
    listMessageKinds()
      .then((k) => k.length && setKinds(k))
      .catch(() => {})
  }, [])

  const [assigning, setAssigning] = useState<number | null>(null)
  const [reading, setReading] = useState<number | null>(null)

  // useSearchParams (not window.location in an initializer): the server
  // render sees the same values as the client's first render, so a deep
  // link hydrates without a mismatch.
  const initial = useSearchParams()
  const [kindFilter, setKindFilter] = useState<string[]>(() =>
    asSet(initial.get('kind')),
  )
  const [dir, setDir] = useState<'asc' | 'desc'>(() =>
    initial.get('dir') === 'desc' ? 'desc' : 'asc',
  )
  const [search, setSearch] = useState(() => initial.get('q') ?? '')
  const [deepLinked] = useState(() =>
    ['kind', 'dir', 'q'].some((k) => initial.has(k)),
  )
  const debouncedSearch = useDebouncedValue(search, 300)

  // The offset travels with the filters it belongs to, so changing one
  // cannot append a later page of the new filter to the old list.
  const list = useConnection<UserMailRow, UserMailList>({
    query: JSON.stringify([kindFilter, dir, debouncedSearch]),
    nodeKey: (r) => r.id,
    rememberAs: 'job-tracker:mail-unmatched',
    fetchPage: (after, first) =>
      listUserMail({
        matched: false,
        kind: kindFilter.length > 0 ? kindFilter.join(',') : undefined,
        q: debouncedSearch || undefined,
        sort: 'sent_at',
        dir,
        first,
        after,
      }).catch((e: unknown) => {
        throw asListError(e)
      }),
  })
  // Messages placed this visit: they leave the queue at once, and the
  // served total counts them until the next read.
  const [placed, setPlaced] = useState(0)
  const total = list.total === null ? null : Math.max(0, list.total - placed)

  const filtered = kindFilter.length > 0 || debouncedSearch !== ''

  return (
    <div>
      <PageHeader
        title="Unmatched mail"
        count={total !== null ? fmtInt(total) : undefined}
        description="Job mail that reached no application, oldest first. Say where each belongs, or that it belongs nowhere. Recruiter approaches the matcher declined on purpose are not here."
        actions={
          <RefreshButton
            onClick={() => {
              setPlaced(0)
              list.refresh()
            }}
            loading={list.refreshing}
          />
        }
      />

      <Panel flush>
        <Toolbar
          search={search}
          onSearch={setSearch}
          placeholder="Search subject, sender…"
        >
          <MultiMenu
            values={kindFilter}
            onChange={setKindFilter}
            placeholder="All job mail"
            label="Kinds"
            options={kinds.map((k) => ({
              value: k,
              label: humanize(k),
            }))}
          />
          <Menu
            value={dir}
            onChange={(v) => setDir(v === 'desc' ? 'desc' : 'asc')}
            label="Order"
            required
            options={[
              { value: 'asc', label: 'Oldest first' },
              { value: 'desc', label: 'Newest first' },
            ]}
          />
        </Toolbar>
        <ViewBar
          surface="mail-unmatched"
          store={trackerViewStore}
          pristine={!deepLinked}
          current={{
            kind: kindFilter.join(','),
            dir,
            q: search,
          }}
          onApply={(p) => {
            setKindFilter(asSet(p.kind))
            setDir(p.dir === 'desc' ? 'desc' : 'asc')
            setSearch(p.q ?? '')
          }}
        />

        {/* The same ledger as All mail, so one gesture means one thing on
            both: the row opens the reader, the action sits in the cell
            before the chevron. This was a stack of cards with a primary
            button per row, the one list in the section that looked like a
            different product. */}
        <Ledger minW={760} busy={list.switching}>
          <LedgerHead>
            <Th>Arrived</Th>
            <Th>Message</Th>
            <Th>Read as</Th>
            <td className="w-28" />
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {list.nodes.map((r) => (
              <Tr
                key={r.id}
                onOpen={() => setReading(r.id)}
                label={`Open message ${r.subject || 'no subject'}`}
              >
                <Td nowrap className="py-2 tabular-nums">
                  {fmtDateTime(r.sent_at)}
                </Td>
                <Td className="py-2">
                  <span className="block max-w-[28rem] truncate text-[var(--x-ink)]">
                    {r.subject || '(no subject)'}
                  </span>
                  <SubLine className="max-w-[28rem] truncate">
                    {r.from_email}
                    {/* What the classifier read is the strongest hint about
                        where this belongs, so it sits with the message. */}
                    {r.extracted_company && (
                      <> · read as {r.extracted_company}</>
                    )}
                  </SubLine>
                </Td>
                <Td className="py-2">
                  {r.kind && <Tag tone="neutral">{humanize(r.kind)}</Tag>}
                </Td>
                <Td className="py-2 text-right">
                  <span onClick={(e) => e.stopPropagation()}>
                    <Btn size="sm" onClick={() => setAssigning(r.id)}>
                      Say where
                    </Btn>
                  </span>
                </Td>
                <RowChevron />
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={['short', 'wide', 'tag', 'short', 'chevron']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="messages"
          empty={
            filtered
              ? 'Nothing in the queue matches this filter.'
              : 'Nothing is unmatched. Every message the matcher tried to place has one.'
          }
        />
      </Panel>

      <MessageReader messageId={reading} onClose={() => setReading(null)} />

      {assigning !== null && (
        <MessageAssignModal
          messageId={assigning}
          open
          onClose={() => setAssigning(null)}
          onAssigned={() => {
            const messageId = assigning
            setAssigning(null)
            // Placed, so it leaves the queue; the pages already read stay.
            list.update((rows) => rows.filter((r) => r.id !== messageId))
            setPlaced((n) => n + 1)
          }}
        />
      )}
    </div>
  )
}
