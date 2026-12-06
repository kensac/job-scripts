'use client'

import { useCallback, useMemo, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { toast } from 'sonner'
import {
  errorMessage,
  fmtDateTime,
  fmtInt,
  humanize,
} from '@/app/admin/lib/format'
import type {
  JobListFeedbackInbox,
  JobListFeedbackNote,
} from '@/app/admin/lib/api'
import {
  ActiveFilters,
  Btn,
  ConnectionFooter,
  ConnectionRows,
  Drawer,
  ExtLink,
  fetchListJson,
  Input,
  Ledger,
  LedgerHead,
  Notice,
  PageHeader,
  Panel,
  quietLink,
  RowChevron,
  SectionLabel,
  TabRow,
  Tag,
  Td,
  Th,
  Tr,
  useConnection,
} from '@/app/admin/ui/kit'
import { BASE_PATH } from '@/lib/base-path'

const STATUSES = ['open', 'resolved', 'dismissed', 'all'] as const

/**
 * What visitors to the public job lists said about a list as a whole:
 * what is missing, what is wrong, what would help them. Anonymous unless
 * they left an address, which is then the way to answer.
 *
 * A visitor's report about one posting is a posting report and reads on
 * the reports page, where the posting's own tools are.
 */
export default function ListFeedbackPage() {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const [status, setStatus] = useState<(typeof STATUSES)[number]>('open')
  // ?list=<slug> narrows to one board's notes: the managed boards list
  // links each board's open count here.
  const lists = useMemo(
    () =>
      (searchParams.get('list') ?? '')
        .split(',')
        .map((slug) => slug.trim())
        .filter(Boolean),
    [searchParams],
  )
  const [busy, setBusy] = useState<number | null>(null)

  const list = useConnection<JobListFeedbackNote, JobListFeedbackInbox>({
    query: JSON.stringify([status, lists]),
    nodeKey: (r) => r.id,
    fetchPage: (after, first, signal) => {
      const qs = new URLSearchParams({ status, first: String(first) })
      if (after) qs.set('after', after)
      if (lists.length > 0) qs.set('list', lists.join(','))
      return fetchListJson(
        `${BASE_PATH}/admin/api/job-list-feedback?${qs}`,
        signal,
      )
    },
  })
  const rows = list.nodes

  const rawId = searchParams.get('id')
  const openId = rawId !== null && /^\d+$/.test(rawId) ? Number(rawId) : null
  const setOpenId = useCallback(
    (id: number | null) => {
      const p = new URLSearchParams(searchParams.toString())
      if (id === null) p.delete('id')
      else p.set('id', String(id))
      router.replace(`${pathname}${p.size ? `?${p}` : ''}`, { scroll: false })
    },
    [router, pathname, searchParams],
  )

  const resolve = useCallback(
    (id: number, action: 'resolved' | 'dismissed', note: string) => {
      setBusy(id)
      fetch(`${BASE_PATH}/admin/api/job-list-feedback`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ id, action, note }),
      })
        .then(async (r) => {
          if (r.ok) {
            toast.success(action === 'resolved' ? 'Resolved.' : 'Dismissed.')
            setOpenId(null)
            list.refresh()
            return
          }
          const why = errorMessage(await r.json().catch(() => null))
          toast.error(why ?? `could not update the feedback (${r.status})`)
          // Already answered elsewhere: show what it is now.
          if (r.status === 409) list.refresh()
        })
        .catch(() => toast.error('could not reach the server'))
        .finally(() => setBusy(null))
    },
    [list, setOpenId],
  )

  const open = useMemo(
    () => rows.find((r) => r.id === openId) ?? null,
    [rows, openId],
  )
  const openUnresolved =
    openId !== null && list.status === 'ready' && open === null

  return (
    <div>
      <PageHeader
        title="List feedback"
        count={list.total !== null ? fmtInt(list.total) : undefined}
        description="What visitors to the public job lists said about a list as a whole."
      />

      <TabRow
        tabs={STATUSES.map((s) => ({
          label: humanize(s),
          active: status === s,
          onClick: () => setStatus(s),
        }))}
      />

      {openUnresolved && (
        <Notice tone="quiet" className="mt-4">
          The linked note is not among the notes loaded in this tab. It may be
          further down, or under another status above.
        </Notice>
      )}

      <Panel flush className="mt-4">
        <ActiveFilters
          filters={lists.map((slug) => ({
            key: `list:${slug}`,
            label: `List: ${slug}`,
            onRemove: () => {
              const p = new URLSearchParams(searchParams.toString())
              const rest = lists.filter((l) => l !== slug)
              if (rest.length > 0) p.set('list', rest.join(','))
              else p.delete('list')
              router.replace(`${pathname}${p.size ? `?${p}` : ''}`, {
                scroll: false,
              })
            },
          }))}
        />
        {/* Nothing to read is one line, not an empty ledger under its
            column headers. */}
        {(rows.length > 0 || list.status !== 'ready') && (
          <Ledger minW={760} busy={list.switching}>
            <LedgerHead>
              <Th>When</Th>
              <Th>List</Th>
              <Th>Note</Th>
              <Th>From</Th>
              {status === 'all' && <Th>Status</Th>}
              <Th />
            </LedgerHead>
            <tbody>
              {rows.map((r) => (
                <Tr
                  key={r.id}
                  label={`Note on ${r.job_list_name}`}
                  onOpen={() => setOpenId(r.id)}
                  className="align-top"
                >
                  <Td
                    nowrap
                    className="py-2 text-[var(--x-slate)] tabular-nums"
                  >
                    {fmtDateTime(r.created_at)}
                  </Td>
                  <Td nowrap className="py-2 text-[var(--x-ink)]">
                    {r.job_list_name}
                  </Td>
                  <Td className="min-w-[18rem] py-2">
                    <span className="line-clamp-2 text-xs leading-relaxed text-[var(--x-slate)]">
                      {r.message}
                    </span>
                  </Td>
                  <Td nowrap className="py-2 text-xs text-[var(--x-slate)]">
                    {r.contact ?? 'anonymous'}
                  </Td>
                  {status === 'all' && (
                    <Td className="py-2">
                      <Tag
                        tone={
                          r.status === 'resolved'
                            ? 'good'
                            : r.status === 'open'
                              ? 'neutral'
                              : 'quiet'
                        }
                      >
                        {r.status}
                      </Tag>
                    </Td>
                  )}
                  <RowChevron />
                </Tr>
              ))}
              <ConnectionRows
                list={list}
                cells={[
                  'short',
                  'text',
                  'wide',
                  'text',
                  ...(status === 'all' ? (['tag'] as const) : []),
                  'chevron',
                ]}
              />
            </tbody>
          </Ledger>
        )}
        <ConnectionFooter
          list={list}
          noun="notes"
          empty={
            status === 'open'
              ? 'Nothing waiting. Notes visitors leave on the public lists land here.'
              : `No ${status === 'all' ? '' : `${status} `}notes.`
          }
        />
      </Panel>

      <Drawer
        open={open !== null}
        onClose={() => setOpenId(null)}
        title={open ? `Feedback on ${open.job_list_name}` : ''}
      >
        {open && (
          <NoteDetail
            key={open.id}
            note={open}
            busy={busy === open.id}
            onResolve={(action, note) => resolve(open.id, action, note)}
          />
        )}
      </Drawer>
    </div>
  )
}

function NoteDetail({
  note,
  busy,
  onResolve,
}: {
  note: JobListFeedbackNote
  busy: boolean
  onResolve: (action: 'resolved' | 'dismissed', note: string) => void
}) {
  const [resolution, setResolution] = useState('')
  return (
    <div className="space-y-4">
      <section className="space-y-2">
        <SectionLabel>The note</SectionLabel>
        {/* The visitor's words are quoted data, not interface copy. */}
        <blockquote className="border-l-2 border-[var(--x-smoke)] pl-3 text-sm leading-relaxed whitespace-pre-wrap text-[var(--x-ink)]">
          {note.message}
        </blockquote>
        <p className="text-xs text-[var(--x-ash)]">
          {fmtDateTime(note.created_at)} ·{' '}
          <ExtLink
            href={`${BASE_PATH}/lists/${note.job_list_slug}`}
            className={quietLink}
          >
            {note.job_list_name}
          </ExtLink>
        </p>
      </section>

      <section className="space-y-2 border-t border-[var(--x-hair)] pt-4">
        <SectionLabel>Reply to</SectionLabel>
        {note.contact ? (
          <ExtLink
            href={`mailto:${encodeURIComponent(note.contact)}`}
            className={`text-sm text-[var(--x-accent)] ${quietLink}`}
          >
            {note.contact}
          </ExtLink>
        ) : (
          <p className="text-sm text-[var(--x-ash)]">
            No address left, so there is no one to reply to.
          </p>
        )}
      </section>

      <section className="space-y-2 border-t border-[var(--x-hair)] pt-4">
        <SectionLabel>Answer</SectionLabel>
        {note.status === 'open' ? (
          <>
            <Input
              aria-label="What was done"
              className="w-full"
              placeholder="What was done (optional)"
              value={resolution}
              onChange={(e) => setResolution(e.target.value)}
            />
            <div className="flex gap-2">
              <Btn
                variant="primary"
                disabled={busy}
                onClick={() => onResolve('resolved', resolution)}
              >
                Resolve
              </Btn>
              <Btn
                variant="ghost"
                disabled={busy}
                onClick={() => onResolve('dismissed', resolution)}
              >
                Dismiss
              </Btn>
            </div>
          </>
        ) : (
          <p className="text-sm text-[var(--x-slate)]">
            {humanize(note.status)}
            {note.resolved_at && <> {fmtDateTime(note.resolved_at)}</>}
            {note.resolution_note && <>: {note.resolution_note}</>}
          </p>
        )}
      </section>
    </div>
  )
}
