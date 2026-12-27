'use client'

import { UserFilter } from '../ui/users'
import { useCallback, useMemo, useState } from 'react'
import Link from 'next/link'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { toast } from 'sonner'
import { fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import {
  Btn,
  ConfirmBtn,
  Drawer,
  ConnectionFooter,
  ConnectionRows,
  ExtLink,
  fetchListJson,
  Field,
  FieldGrid,
  Hint,
  Input,
  Ledger,
  LedgerHead,
  Notice,
  PageHeader,
  Panel,
  quietLink,
  RowChevron,
  SectionLabel,
  SubLine,
  TabRow,
  Tag,
  Td,
  Th,
  Tr,
  useConnection,
  type Connection,
} from '@/app/admin/ui/kit'
import { JobDrawer } from '../components/job-drawer'
import { BASE_PATH } from '@/lib/base-path'

interface AdminReport {
  id: number
  status: 'open' | 'resolved' | 'dismissed'
  kind: string
  message: string
  corrections: Record<string, string> | null
  job_id: string
  url: string | null
  company: string | null
  title: string | null
  reporter_email: string | null
  /** A visitor to a public list reports without an account: the list it
   *  came from and the address they chose to leave, if any. Absent on an
   *  API without anonymous reports. */
  job_list_name?: string | null
  contact?: string | null
  created_at: string
  /** Whether the posting already carries a closed verdict (job-scripts
   *  #361), by presence. */
  posting_closed?: boolean
}

/** `${BASE_PATH}/admin/api/reports`: a connection of reports, and beside it the
 *  vocabulary and capabilities the API serves by presence. */
interface ReportsConnection extends Connection<AdminReport> {
  report_kinds?: Array<{ kind: string; label: string }>
  can_close_posting?: boolean
  filterable?: string[]
}

/** Who filed it: a person's account, or a visitor to a public list and
 *  whatever address they left. */
function reporterOf(r: AdminReport): string {
  if (r.reporter_email) return r.reporter_email
  if (r.job_list_name) {
    const from = `visitor to ${r.job_list_name}`
    return r.contact ? `${r.contact} (${from})` : `anonymous ${from}`
  }
  return 'unknown reporter'
}

/** Fallback only: the served `report_kinds` replaces this by presence. */
const KIND_LABELS_FALLBACK: Record<string, string> = {
  stale: 'Posting is stale',
  wrong_data: 'Details are wrong',
  closed: 'Posting is closed',
  other: 'Something else',
}

const STATUSES = ['open', 'resolved', 'dismissed', 'all'] as const

function hostOf(url: string | null): string | null {
  if (!url) return null
  return url.match(/\/\/([^/]+)/)?.[1] ?? null
}

/**
 * User-filed data reports: what people flagged from their trackers.
 *
 * A ledger with the report's tooling in a drawer. The drawer opens the
 * job's own record, the AI decisions that let it through, beside the report,
 * because a report of a bad posting is usually a question about a filter
 * verdict rather than a typo in the company name.
 */
export default function ReportsPage() {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const [status, setStatus] = useState<(typeof STATUSES)[number]>('open')
  // User scoping (job-scripts #362), rendered by presence in filterable.
  const [user, setUser] = useState<string[]>([])
  const [busy, setBusy] = useState<number | null>(null)

  // Drawer state lives in the URL (?id=), like every drawer here, so a
  // report can be linked to and browser back closes it.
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

  const list = useConnection<AdminReport, ReportsConnection>({
    query: JSON.stringify([status, user]),
    nodeKey: (r) => r.id,
    fetchPage: (after, first, signal) => {
      const qs = new URLSearchParams({ status, first: String(first) })
      if (after) qs.set('after', after)
      if (user.length > 0) qs.set('user', user.join(','))
      return fetchListJson(`${BASE_PATH}/admin/api/reports?${qs}`, signal)
    },
  })
  const rows = list.nodes
  const envelope = list.page
  // The close verb exists only when the API said so (by presence).
  const canClose = envelope?.can_close_posting === true
  const filterable = envelope?.filterable ?? null
  // The vocabulary is the server's when it serves one.
  const kindLabels = useMemo(
    () =>
      envelope?.report_kinds?.length
        ? Object.fromEntries(
            envelope.report_kinds.map((k) => [k.kind, k.label]),
          )
        : KIND_LABELS_FALLBACK,
    [envelope],
  )

  const resolve = useCallback(
    (id: number, action: 'resolved' | 'dismissed', note: string) => {
      setBusy(id)
      fetch(`${BASE_PATH}/admin/api/reports`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ id, action, note }),
      })
        .then((r) =>
          r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
        )
        .then(() => {
          toast.success(action === 'resolved' ? 'Resolved.' : 'Dismissed.')
          // In place, so answering one report does not send the reader
          // back to the top of a list they had scrolled.
          list.update((nodes) =>
            status === 'all'
              ? nodes.map((r) => (r.id === id ? { ...r, status: action } : r))
              : nodes.filter((r) => r.id !== id),
          )
          // Its row left this tab, so the drawer's link goes with it:
          // left in the URL it reads as a link to a report not found.
          if (status !== 'all' && id === openId) setOpenId(null)
        })
        .catch(() => toast.error('could not update the report'))
        .finally(() => setBusy(null))
    },
    [list, status, openId, setOpenId],
  )

  const open = useMemo(
    () => rows.find((r) => r.id === openId) ?? null,
    [rows, openId],
  )
  // A deep link whose report is not in the loaded rows must say so: the
  // drawer silently not opening reads as a dead link.
  const openUnresolved =
    openId !== null && list.status === 'ready' && open === null

  return (
    <div>
      <PageHeader
        title="Data reports"
        // The loaded slice is not the population; behind has_more a bare
        // number wears the corpus's clothes.
        count={
          list.status === 'ready'
            ? `${fmtInt(rows.length)}${list.hasNextPage ? '+' : ''}`
            : undefined
        }
        description="What people flagged from their trackers and visitors flagged on the public lists. Open one to see the posting's AI decisions beside it and to fix the listing for everyone."
      />

      <div className="flex flex-wrap items-end justify-between gap-2">
        <TabRow
          tabs={STATUSES.map((s) => ({
            label: humanize(s),
            active: status === s,
            onClick: () => setStatus(s),
          }))}
        />
        <UserFilter filterable={filterable} values={user} onChange={setUser} />
      </div>

      {openUnresolved && (
        <Notice tone="quiet" className="mt-4">
          The linked report is not in this tab; try another status above.
        </Notice>
      )}

      <Panel flush className="mt-4">
        <Ledger minW={900} busy={list.switching}>
          <LedgerHead>
            <Th>When</Th>
            <Th>What is wrong</Th>
            <Th>Posting</Th>
            <Th>Report</Th>
            <Th>From</Th>
            {status === 'all' && <Th>Status</Th>}
            <td className="w-44" />
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {rows.map((r) => (
              <Tr
                key={r.id}
                onOpen={() => setOpenId(r.id)}
                className="align-top"
              >
                <Td nowrap className="py-2 text-[var(--x-slate)] tabular-nums">
                  {r.created_at ? fmtDateTime(r.created_at) : ''}
                </Td>
                <Td className="py-2">
                  <Tag tone="neutral">{kindLabels[r.kind] ?? r.kind}</Tag>
                </Td>
                <Td className="py-2">
                  <span className="block text-[var(--x-ink)]">
                    {r.company ?? 'unknown company'}
                  </span>
                  <span className="block text-xs text-[var(--x-slate)]">
                    {r.title ?? 'unknown role'}
                    {hostOf(r.url) && (
                      <span className="text-[var(--x-ash)]">
                        {' · '}
                        {hostOf(r.url)}
                      </span>
                    )}
                  </span>
                  {/* A closed posting says so on the row: the report
                        is answered either way. */}
                  {r.posting_closed && (
                    <span className="mt-1 block">
                      <Tag tone="quiet">posting closed</Tag>
                    </span>
                  )}
                </Td>
                <Td className="min-w-[16rem] py-2">
                  {/* The reporter's words, clamped; the drawer has them
                        in full. Empty is empty, not a dash. */}
                  <span className="line-clamp-2 text-xs leading-relaxed text-[var(--x-slate)]">
                    {r.message}
                  </span>
                  {r.corrections && Object.keys(r.corrections).length > 0 && (
                    <SubLine>suggests a correction</SubLine>
                  )}
                </Td>
                <Td nowrap className="py-2 text-xs text-[var(--x-slate)]">
                  {reporterOf(r)}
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
                <Td className="py-2 text-right">
                  {r.status === 'open' && (
                    <span
                      className="inline-flex gap-1.5"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <Btn
                        size="sm"
                        variant="primary"
                        disabled={busy !== null}
                        onClick={() => resolve(r.id, 'resolved', '')}
                      >
                        Resolve
                      </Btn>
                      <Btn
                        size="sm"
                        disabled={busy !== null}
                        onClick={() => resolve(r.id, 'dismissed', '')}
                      >
                        Dismiss
                      </Btn>
                    </span>
                  )}
                </Td>
                <RowChevron />
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={[
                'short',
                'tag',
                'wide',
                'wide',
                'text',
                ...(status === 'all' ? (['tag'] as const) : []),
                'short',
                'chevron',
              ]}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="reports"
          empty={
            status === 'open' && user.length === 0 ? (
              // The usual state of this inbox, and good news: said as such,
              // with the way to the history rather than an empty ledger.
              <span className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1">
                <span className="text-[var(--x-good)]">
                  No open reports. Everything flagged has been answered.
                </span>
                <button
                  type="button"
                  className={quietLink}
                  onClick={() => setStatus('all')}
                >
                  See past reports
                </button>
              </span>
            ) : (
              'No reports in this state.'
            )
          }
        />
      </Panel>

      <ReportDrawer
        report={open}
        kindLabel={open ? (kindLabels[open.kind] ?? open.kind) : ''}
        busy={busy !== null}
        canClose={canClose}
        onClose={() => setOpenId(null)}
        onResolve={(action, note) => open && resolve(open.id, action, note)}
        onChanged={list.refresh}
      />
    </div>
  )
}

/**
 * One report with everything that can be done about it: the posting's own
 * AI record (why the filters let it through, re-check, re-parse) one
 * click away, the listing fix for the reports that are about the listing,
 * and the note back to the ticket.
 */
function ReportDrawer({
  report,
  kindLabel,
  busy,
  canClose,
  onClose,
  onResolve,
  onChanged,
}: {
  report: AdminReport | null
  kindLabel: string
  busy: boolean
  /** The API serves POST /admin/jobs/{id}/close. */
  canClose: boolean
  onClose: () => void
  onResolve: (action: 'resolved' | 'dismissed', note: string) => void
  /** The listing changed underneath the report (fix applied). */
  onChanged: () => void
}) {
  return (
    <Drawer
      open={report !== null}
      onClose={onClose}
      title={
        report && (
          <div className="min-w-0">
            <Hint
              text={`${report.company ?? 'unknown company'} / ${report.title ?? 'unknown role'}`}
              className="block truncate text-sm text-[var(--x-ink)]"
            >
              {report.company ?? 'unknown company'} /{' '}
              {report.title ?? 'unknown role'}
            </Hint>
            <SubLine className="truncate">
              report #{report.id} · {kindLabel}
            </SubLine>
          </div>
        )
      }
    >
      {/* Keyed by report so a half-typed fix never survives into the next
          one. */}
      {report && (
        <ReportBody
          key={report.id}
          report={report}
          busy={busy}
          canClose={canClose}
          onResolve={onResolve}
          onChanged={onChanged}
        />
      )}
    </Drawer>
  )
}

function ReportBody({
  report: r,
  busy,
  canClose,
  onResolve,
  onChanged,
}: {
  report: AdminReport
  busy: boolean
  canClose: boolean
  onResolve: (action: 'resolved' | 'dismissed', note: string) => void
  onChanged: () => void
}) {
  const [company, setCompany] = useState(r.corrections?.company ?? '')
  const [title, setTitle] = useState(r.corrections?.title ?? '')
  const [note, setNote] = useState('')
  const [jobOpen, setJobOpen] = useState(false)
  const [writing, setWriting] = useState(false)

  const applyFix = () => {
    const patch: Record<string, unknown> = { job_id: r.job_id }
    if (company.trim()) patch.company = company.trim()
    if (title.trim()) patch.title = title.trim()
    if (Object.keys(patch).length === 1) {
      toast('Nothing to apply; fill in a corrected value first.')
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
      .then(() => {
        toast.success('Listing updated for everyone.')
        // The row must show the corrected listing, not the pre-fix
        // company and title under a green toast.
        onChanged()
      })
      .catch(() => toast.error('could not update the listing'))
      .finally(() => setWriting(false))
  }

  // The fix that fits most reports: a posting that should never have
  // passed leaves every board. The API writes the same closed verdict the
  // closed check would, so this is an assertion about the posting, not a
  // flag on the catalog row.
  const closePosting = () => {
    setWriting(true)
    fetch(`${BASE_PATH}/admin/api/admin-jobs`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        job_id: r.job_id,
        action: 'close',
        reason: r.message ? `report #${r.id}: ${r.message}` : `report #${r.id}`,
      }),
    })
      .then((res) =>
        res.ok ? res.json() : Promise.reject(new Error(String(res.status))),
      )
      .then(() => {
        toast.success('Posting closed for everyone.')
        onChanged()
      })
      .catch(() => toast.error('could not close the posting'))
      .finally(() => setWriting(false))
  }

  const reparse = () => {
    setWriting(true)
    fetch(`${BASE_PATH}/admin/api/admin-jobs`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ job_id: r.job_id }),
    })
      .then((res) =>
        res.ok ? res.json() : Promise.reject(new Error(String(res.status))),
      )
      .then(() => toast.success('Re-scrape queued.'))
      .catch(() => toast.error('could not queue the re-scrape'))
      .finally(() => setWriting(false))
  }

  const locked = busy || writing

  return (
    <div className="space-y-4">
      <section className="space-y-2">
        <SectionLabel>The report</SectionLabel>
        {/* The reporter's words are quoted data, not interface copy. */}
        {r.message ? (
          <blockquote className="border-l-2 border-[var(--x-smoke)] pl-3 text-sm leading-relaxed text-[var(--x-ink)]">
            {r.message}
          </blockquote>
        ) : (
          <p className="text-sm text-[var(--x-ash)]">
            No message; only the kind was given.
          </p>
        )}
        {r.corrections && Object.keys(r.corrections).length > 0 && (
          <FieldGrid cols={2}>
            {Object.entries(r.corrections).map(([k, v]) => (
              <Field
                key={k}
                label={`Suggested ${humanize(k).toLowerCase()}`}
                value={v}
              />
            ))}
          </FieldGrid>
        )}
        <p className="text-xs text-[var(--x-ash)]">
          {reporterOf(r)}
          {r.created_at && <> · {fmtDateTime(r.created_at)}</>}
        </p>
      </section>

      <section className="space-y-2 border-t border-[var(--x-hair)] pt-4">
        <SectionLabel>The posting</SectionLabel>
        <p className="text-sm text-[var(--x-ink)]">
          {r.company ?? 'unknown company'} / {r.title ?? 'unknown role'}
        </p>
        {r.url && (
          <ExtLink
            href={r.url}
            className={`block truncate font-mono text-xs text-[var(--x-slate)] ${quietLink}`}
          >
            {r.url}
          </ExtLink>
        )}
        {r.posting_closed && (
          <Tag tone="quiet">
            posting closed: it no longer appears on any board
          </Tag>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {/* The tooling a report actually needs: the AI decisions that
              admitted this posting, with re-check and reparse on them,
              and the one verb that answers most reports. */}
          {r.url && (
            <Btn variant="outline" onClick={() => setJobOpen(true)}>
              Open its AI decisions
            </Btn>
          )}
          {canClose && !r.posting_closed && (
            <ConfirmBtn
              variant="outline"
              className="text-[var(--x-danger)]"
              confirm="Remove it from every board?"
              disabled={locked}
              onConfirm={closePosting}
            >
              Close the posting
            </ConfirmBtn>
          )}
          {r.url && (
            <Link
              href={`/admin/jobs?q=${encodeURIComponent(r.url)}`}
              className={`text-xs text-[var(--x-slate)] ${quietLink}`}
            >
              find it on Jobs
            </Link>
          )}
        </div>
      </section>

      {r.status === 'open' && (
        <section className="space-y-2 border-t border-[var(--x-hair)] pt-4">
          <SectionLabel>Fix the listing</SectionLabel>
          <div className="grid gap-2 sm:grid-cols-2">
            <Input
              aria-label="Corrected company"
              placeholder="corrected company"
              value={company}
              onChange={(e) => setCompany(e.target.value)}
            />
            <Input
              aria-label="Corrected title"
              placeholder="corrected title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {/* Two-step: both overwrite the listing for every user. */}
            <ConfirmBtn
              variant="outline"
              confirm="Overwrite for everyone?"
              disabled={locked}
              onConfirm={applyFix}
            >
              Apply fix globally
            </ConfirmBtn>
            <ConfirmBtn
              variant="outline"
              confirm="Re-scrape and overwrite details?"
              disabled={locked}
              onConfirm={reparse}
            >
              Re-scrape
            </ConfirmBtn>
          </div>
        </section>
      )}

      <section className="space-y-2 border-t border-[var(--x-hair)] pt-4">
        <SectionLabel>Close the report</SectionLabel>
        {r.status === 'open' ? (
          <>
            <Input
              aria-label="Resolution note"
              placeholder="note back to the ticket (optional)"
              className="w-full"
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
            <div className="flex flex-wrap items-center gap-2">
              <Btn
                variant="primary"
                disabled={locked}
                onClick={() => onResolve('resolved', note)}
              >
                Resolve
              </Btn>
              <Btn
                variant="outline"
                disabled={locked}
                onClick={() => onResolve('dismissed', note)}
              >
                Dismiss
              </Btn>
            </div>
          </>
        ) : (
          <Tag tone={r.status === 'resolved' ? 'good' : 'quiet'}>
            {r.status}
          </Tag>
        )}
      </section>

      {r.url && (
        <JobDrawer
          url={jobOpen ? r.url : null}
          onClose={() => setJobOpen(false)}
          boardUser={null}
        />
      )}
    </div>
  )
}
