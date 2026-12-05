'use client'

import { ExtLink, Tag, Td, Tr } from '@/app/admin/ui/kit'
import { formatDate } from '@/lib/date'
import type { PublicJobCard } from '@/lib/jobs/lists/types'
import { formatCompensation } from './format'

/**
 * The columns, in the order and with the names the internal board uses,
 * minus every column that belongs to a person (Size, Recruiter,
 * Connection 1 and 2, Documents, Date Applied, Waiting, Status,
 * Comments/Notes all live on `user_jobs` and are nobody's business here)
 * and minus Requirements/Terms, which the API serves empty on most
 * postings, so it spent 170px saying nothing. The value still reaches a
 * reader through the drawer, where a blank line costs nothing.
 *
 * The widths are the internal board's own, so a reader who uses both sees
 * one spreadsheet with fewer columns rather than two different products.
 * Cells are single line and truncate, which is what makes a 40px row a
 * 40px row: the first version stacked title over company and every row
 * was twice as tall for no extra information.
 */
export type ColumnKey =
  | 'company'
  | 'location'
  | 'comp'
  | 'source'
  | 'ats'
  | 'url'
  | 'title'
  | 'added'
  | 'posted'

export const COLUMNS = [
  { key: 'company', name: 'Company', w: 160, sort: 'company' },
  { key: 'location', name: 'Location', w: 150 },
  { key: 'comp', name: 'Comp / yr', w: 130, sort: 'comp' },
  { key: 'source', name: 'Source', w: 120 },
  { key: 'ats', name: 'ATS', w: 130 },
  { key: 'url', name: 'App Link', w: 110 },
  { key: 'title', name: 'Role', w: 210, sort: 'title' },
  { key: 'added', name: 'Date Added', w: 130, sort: 'added' },
  { key: 'posted', name: 'Date Posted', w: 130, sort: 'posted' },
] as const

/** Total of the widths above, so the ledger scrolls rather than crushing
 *  a column to one character. */
export const COLUMNS_MIN_W = COLUMNS.reduce((n, c) => n + c.w, 0)

/**
 * The dead-posting glossary, exactly as the internal board uses it:
 * `closed` means a check OBSERVED the posting gone, `unlisted` means the
 * board stopped listing it, and the third value, null, means nobody has
 * looked, which renders nothing rather than a badge nobody earned.
 */
export function ListingBadge({ job }: { job: PublicJobCard }) {
  if (job.closed_verdict === 'closed') {
    return (
      <Tag
        tone="danger"
        className="ml-1.5 shrink-0"
        title="A check found this posting gone."
      >
        closed
      </Tag>
    )
  }
  if (job.active === false) {
    return (
      <Tag
        tone="quiet"
        className="ml-1.5 shrink-0"
        title="The board stopped listing this posting."
      >
        unlisted
      </Tag>
    )
  }
  return null
}

/** One cell's content, by column. The row renders whatever order the
 *  reader has chosen, so cell markup cannot be positional. */
function cellFor(key: ColumnKey, job: PublicJobCard) {
  switch (key) {
    case 'company':
      return (
        <span className="flex max-w-full items-center">
          <span className="min-w-0 truncate">{job.company ?? ''}</span>
          <ListingBadge job={job} />
        </span>
      )
    case 'location':
      return job.locations.join('; ')
    case 'comp':
      return formatCompensation(job.compensation) ?? ''
    case 'source':
      return job.source ?? ''
    case 'ats':
      return job.ats ?? ''
    case 'url':
      return (
        <ExtLink
          href={job.url}
          className="text-[var(--x-accent)] hover:underline"
          title={job.url}
        >
          Apply
        </ExtLink>
      )
    case 'title':
      return job.title ?? ''
    case 'added':
      return job.added_at ? formatDate(job.added_at) : ''
    case 'posted':
      return job.date_posted ? formatDate(job.date_posted) : ''
  }
}

/** Columns whose value only the expanded contract serves. */
export const EXPANDED_ONLY = new Set<ColumnKey>(['source', 'ats', 'added'])

const INK = new Set<ColumnKey>(['company', 'title'])

export function JobRow({
  job,
  onOpen,
  columns,
}: {
  job: PublicJobCard
  onOpen: () => void
  /** The columns to draw, already ordered and filtered by the reader's
   *  layout and by what this deployment serves. */
  columns: readonly (typeof COLUMNS)[number][]
}) {
  return (
    <Tr dense onOpen={onOpen} label={`Open ${job.title ?? 'posting'}`}>
      {columns.map((c) => (
        <Td
          key={c.key}
          className={`truncate px-4 text-[13px] ${
            INK.has(c.key) ? 'text-[var(--x-ink)]' : 'text-[var(--x-slate)]'
          }`}
          style={{ maxWidth: c.w }}
        >
          {cellFor(c.key, job)}
        </Td>
      ))}
    </Tr>
  )
}

/**
 * A posting as a phone reads it. Nine columns at 1,270px do not fit 375px,
 * and a sideways-scrolling spreadsheet on a phone shows a company and half
 * a location. The card puts the role first, then who, where, pay and when,
 * and keeps Apply as its own tap target beside the part that opens the
 * drawer.
 */
export function JobCard({
  job,
  onOpen,
}: {
  job: PublicJobCard
  onOpen: () => void
}) {
  const facts = [
    job.locations.join('; '),
    formatCompensation(job.compensation),
    job.date_posted && `Posted ${formatDate(job.date_posted)}`,
  ].filter(Boolean)
  return (
    <li className="flex items-start gap-3 border-b border-[var(--x-hair)] px-4 py-3">
      <button
        type="button"
        onClick={onOpen}
        className="min-w-0 flex-1 text-left"
      >
        <span className="block text-[15px] leading-snug text-[var(--x-ink)]">
          {job.title ?? 'Untitled role'}
        </span>
        <span className="mt-0.5 flex items-center text-[13px] text-[var(--x-slate)]">
          <span className="min-w-0 truncate">{job.company ?? ''}</span>
          <ListingBadge job={job} />
        </span>
        {facts.length > 0 && (
          <span className="mt-1 block text-xs break-words text-[var(--x-slate)]">
            {facts.join(' · ')}
          </span>
        )}
      </button>
      <ExtLink
        href={job.url}
        className="inline-flex min-h-11 shrink-0 items-center rounded border border-[var(--x-rule)] px-3 text-sm text-[var(--x-accent)]"
      >
        Apply
      </ExtLink>
    </li>
  )
}
