'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import {
  Th,
  Btn,
  ConnectionFooter,
  ConnectionRows,
  Ledger,
  LedgerHead,
  MultiMenu,
  PageHeader,
  Panel,
  quietLink,
  RefreshButton,
  RowChevron,
  SubLine,
  TabRow,
  Tag,
  Td,
  Toolbar,
  Tr,
  useConnection,
  type SortState,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import { useDebouncedValue } from '@/app/admin/lib/use-debounced-value'
import { ViewBar } from '@/app/admin/ui/views'
import { trackerViewStore } from '@/lib/jobs/tracker/views'
import { listUserMail, listMessageKinds } from '@/lib/jobs/tracker/client'
import { sameCompanyish } from '@/lib/jobs/tracker/company-name'
import { MESSAGE_KINDS_FALLBACK } from '@/lib/jobs/tracker/kinds'
import type { UserMailList, UserMailRow } from '@/lib/jobs/tracker/types'
import { MessageAssignModal } from '@/app/(tracker)/components/message-assign-modal'
import { MessageReader } from '@/app/(tracker)/components/message-reader'
import { asListError } from '@/app/(tracker)/components/list-error'

/**
 * Your mail, and where each message went.
 *
 * This is not the admin debug view with different auth. That one answers
 * why the classifier decided something and needs the message body to do
 * it; this answers what arrived and where it landed, so there is no
 * evidence block, no snippet and no body here, and reading your own inbox
 * needs no permission to read everyone's.
 *
 * Unmatched is the pile a correction starts from, so it is a tab. But
 * `not_an_application` is NOT part of that pile: a recruiter approach
 * belongs to no application by design, so it is already right and is
 * offered no way to be "fixed". Only a genuine miss gets the action.
 */
export default function TrackerMailPage() {
  // Served rather than copied: a client-side vocabulary stops offering a
  // kind the backend added and still looks correct. The fallback covers the
  // request being in flight or failing.
  const [kinds, setKinds] = useState<readonly string[]>(MESSAGE_KINDS_FALLBACK)
  useEffect(() => {
    listMessageKinds()
      .then((k) => k.length && setKinds(k))
      .catch(() => {})
  }, [])

  const [sort, setSort] = useState<SortState | null>(null)
  const [assigning, setAssigning] = useState<number | null>(null)
  const [reading, setReading] = useState<number | null>(null)

  // A set: the endpoint takes a comma list, and a lens over "everything
  // that is an interview" is three kinds, not three searches.
  const [kindFilter, setKindFilter] = useState<string[]>([])
  const [matched, setMatched] = useState<boolean | null>(null)
  const [search, setSearch] = useState('')
  const debouncedSearch = useDebouncedValue(search, 300)

  const list = useConnection<UserMailRow, UserMailList>({
    query: JSON.stringify([
      kindFilter,
      matched,
      debouncedSearch,
      sort?.key ?? null,
      sort?.dir ?? null,
    ]),
    nodeKey: (r) => r.id,
    rememberAs: 'job-tracker:mail',
    fetchPage: (after, first) =>
      listUserMail({
        kind: kindFilter.length > 0 ? kindFilter.join(',') : undefined,
        matched: matched ?? undefined,
        q: debouncedSearch || undefined,
        sort: sort?.key,
        dir: sort?.dir,
        first,
        after,
      }).catch((e: unknown) => {
        throw asListError(e)
      }),
  })

  return (
    <div>
      <PageHeader
        title="Mail"
        count={list.total !== null ? fmtInt(list.total) : undefined}
        description="What arrived, what it was read as, and which application it reached."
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
                active: matched === null,
                onClick: () => setMatched(null),
              },
              {
                label: 'Reached nothing',
                active: matched === false,
                onClick: () => setMatched(matched === false ? null : false),
              },
              {
                label: 'Matched',
                active: matched === true,
                onClick: () => setMatched(matched === true ? null : true),
              },
            ]}
          />
        </div>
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
        </Toolbar>
        <ViewBar
          surface="mail"
          store={trackerViewStore}
          current={{
            kind: kindFilter.join(','),
            matched: matched === null ? '' : String(matched),
            q: search,
            sort: sort?.key ?? '',
            dir: sort?.dir ?? '',
          }}
          onApply={(p) => {
            setSort(
              p.sort
                ? { key: p.sort, dir: p.dir === 'asc' ? 'asc' : 'desc' }
                : null,
            )
            setKindFilter(
              (p.kind ?? '')
                .split(',')
                .map((x) => x.trim())
                .filter(Boolean),
            )
            setMatched(
              p.matched === 'true'
                ? true
                : p.matched === 'false'
                  ? false
                  : null,
            )
            setSearch(p.q ?? '')
          }}
        />

        <Ledger minW={900} busy={list.switching}>
          <LedgerHead>
            <Th
              sortKey="sent_at"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Arrived
            </Th>
            <Th>Message</Th>
            <Th>Read as</Th>
            <Th>Went to</Th>
            <td className="w-28" />
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {list.nodes.map((r) => {
              const refused = r.method === 'not_an_application'
              const missed = !r.application_id && !refused && Boolean(r.method)
              const companyDiffers =
                Boolean(r.extracted_company) &&
                Boolean(r.company_name) &&
                !sameCompanyish(r.extracted_company, r.company_name)
              return (
                <Tr
                  key={r.id}
                  onOpen={() => setReading(r.id)}
                  label={`Open message ${r.subject || 'no subject'}`}
                >
                  <Td nowrap className="py-2 tabular-nums">
                    {fmtDateTime(r.sent_at)}
                  </Td>
                  <Td className="py-2">
                    <span className="block max-w-[24rem] truncate text-[var(--x-ink)]">
                      {r.subject || 'no subject'}
                    </span>
                    <SubLine className="max-w-[24rem] truncate">
                      {r.from_email}
                    </SubLine>
                  </Td>
                  <Td className="py-2">
                    {r.kind && <Tag tone="neutral">{humanize(r.kind)}</Tag>}
                    {/* What the classifier read out of the mail. Printed
                          beside where it went only when the two disagree,
                          which is the whole story of a bad match at a
                          glance without labelling one. */}
                    {companyDiffers && (
                      <SubLine>read as {r.extracted_company}</SubLine>
                    )}
                  </Td>
                  <Td className="py-2">
                    {r.application_id ? (
                      <Link
                        href={`/pipeline?id=${r.application_id}`}
                        onClick={(e) => e.stopPropagation()}
                        className={`block max-w-[18rem] truncate ${quietLink}`}
                      >
                        {[r.company_name, r.title]
                          .filter(Boolean)
                          .join(' · ') || `application ${r.application_id}`}
                      </Link>
                    ) : refused ? (
                      /* Correct by design: a recruiter approach belongs
                           to no application, so this is an answer rather
                           than a gap and gets no corrective affordance. */
                      <span className="text-[var(--x-ash)]">
                        belongs to no application
                      </span>
                    ) : missed ? (
                      <span className="text-[var(--x-ash)]">
                        reached nothing
                      </span>
                    ) : (
                      /* Never a blank cell: a message with no recorded
                         method reads as a failure to load, so the state
                         gets a sentence (same convention as pipeline's
                         "nothing heard yet"). */
                      <span className="text-[var(--x-ash)]">
                        nothing recorded
                      </span>
                    )}
                  </Td>
                  <Td className="py-2 text-right">
                    {/* Only a genuine miss is offered a correction. The
                        row's own click opens the reader, so this control
                        stops propagation itself, like every control
                        inside a clickable row - one click was opening
                        the assign modal AND the reader underneath it. */}
                    {missed && (
                      <span onClick={(e) => e.stopPropagation()}>
                        <Btn size="sm" onClick={() => setAssigning(r.id)}>
                          Say where
                        </Btn>
                      </span>
                    )}
                  </Td>
                  <RowChevron />
                </Tr>
              )
            })}
            <ConnectionRows
              list={list}
              cells={['short', 'wide', 'tag', 'text', 'short', 'chevron']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="messages"
          empty={
            // Filter VALUES, not a key's string shape: a sorted empty
            // mailbox must not claim a filter was hiding mail.
            kindFilter.length === 0 && matched === null && !debouncedSearch
              ? 'No mail yet. Connect Gmail under Preferences and it arrives here.'
              : 'No mail matches these filters.'
          }
        />
      </Panel>

      <MessageReader messageId={reading} onClose={() => setReading(null)} />

      {assigning !== null && (
        <MessageAssignModal
          messageId={assigning}
          open
          onClose={() => setAssigning(null)}
          onAssigned={(applicationId) => {
            const messageId = assigning
            setAssigning(null)
            // Patch the row in place rather than refresh, which would drop
            // the pages already read. A refusal (applicationId null)
            // closes the question without attaching the message anywhere,
            // which is what "belongs to no application" already means.
            list.update((prev) =>
              prev.map((r) =>
                r.id === messageId
                  ? {
                      ...r,
                      application_id: applicationId,
                      method:
                        applicationId !== null
                          ? r.method
                          : 'not_an_application',
                    }
                  : r,
              ),
            )
          }}
        />
      )}
    </div>
  )
}
