import { fmtCompYearly, fmtDate, fmtDateTime } from '@/app/admin/lib/format'
import {
  DrawerSection,
  EmptyText,
  ExtLink,
  Hint,
  Tag,
  quietLink,
} from '@/app/admin/ui/kit'
import { postingState } from '@/lib/jobs/tracker/posting-state'
import type { JobDetail } from '@/lib/jobs/tracker/types'

/** The one-line facts under the title: source, ATS, place, date, pay,
 *  listing state, the posting link, and the matched search terms. */
export function PostingFacts({ job }: { job: JobDetail['job'] }) {
  const listing = postingState(job)
  // 'USD' is this surface's stated assumption, matching the board. The
  // yearly equivalent leads (comp_min and comp_max are always yearly; the
  // extractor normalised the advertised figure), and the advertised wording
  // follows it, so "$45/hr" is seen but never mistaken for the number's unit.
  const compYearly =
    fmtCompYearly(job.comp_min, job.comp_max, job.comp_currency ?? 'USD') ||
    null
  const comp = compYearly ?? job.comp_text ?? null
  const compAdvertised =
    compYearly && job.comp_text && job.comp_text !== compYearly
      ? job.comp_text
      : null

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[var(--x-slate)]">
        <span className="font-mono">{job.source}</span>
        {/* Named systems only: the API folds every bare employer host
          into "other", and a chip saying so beside the source name
          adds nothing. The ATS column and filter still carry it. */}
        {job.ats && job.ats !== 'other' && (
          <span
            className="rounded border border-[var(--x-hair)] px-1.5 py-px font-mono text-[11px]"
            title="The applicant tracking system behind the posting"
          >
            {job.ats}
          </span>
        )}
        {job.locations.length > 0 && <span>{job.locations.join('; ')}</span>}
        {job.date_posted && (
          <span className="tabular-nums">
            posted {fmtDate(job.date_posted)}
          </span>
        )}
        {comp && (
          <span className="text-[var(--x-good)] tabular-nums">
            {comp}
            {compAdvertised && (
              <span
                className="text-[var(--x-ash)]"
                title="What the posting advertised; the figure before it is the yearly equivalent."
              >
                {' '}
                (advertised as {compAdvertised})
              </span>
            )}
          </span>
        )}
        {/* Decided by postingState so this and the board badge cannot
          disagree: only the closed check, which observes the posting
          rather than the feed, earns the danger tone. */}
        {/* The closed/unlisted distinction is the dead-posting
          glossary's whole point; on a phone two coloured tags with
          title attributes are just two colours, so the meaning gets
          a tap path. */}
        {listing === 'closed' ? (
          <Hint text="A re-check of the posting itself found it closed.">
            <Tag tone="danger">closed</Tag>
          </Hint>
        ) : listing === 'unlisted' ? (
          <Hint text="This board no longer lists this posting; the posting itself has not been re-checked.">
            <Tag tone="quiet">unlisted</Tag>
          </Hint>
        ) : null}
        <ExtLink href={job.url} className={quietLink}>
          open posting
        </ExtLink>
      </div>
      {job.terms.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {job.terms.map((t) => (
            <Tag key={t} tone="quiet" wrap>
              {t}
            </Tag>
          ))}
        </div>
      )}
    </>
  )
}

/** The full cached posting text, in a resizable scroll box. */
export function PostingText({
  content,
  fetchedAt,
}: {
  content: JobDetail['content']
  fetchedAt: JobDetail['content_fetched_at']
}) {
  return (
    <DrawerSection
      label="Posting text"
      actions={
        fetchedAt && (
          <span className="text-xs text-[var(--x-ash)] tabular-nums">
            cached {fmtDateTime(fetchedAt)}
          </span>
        )
      }
    >
      {content ? (
        // A scroll box with the browser's own resize handle, not a
        // disclosure. Long text does not need permission to exist:
        // it needs somewhere bounded to sit and a handle to make
        // that bigger. The toggle cost a click to read past 48px of
        // a posting, threw the reader back to the top each time it
        // collapsed, and did not remember anything.
        <pre
          tabIndex={0}
          className="h-64 resize-y overflow-auto rounded border border-[var(--x-hair)] bg-[var(--x-wash)] p-3 text-xs whitespace-pre-wrap text-[var(--x-ink)]"
        >
          {content}
        </pre>
      ) : (
        <EmptyText>No cached posting text for this job yet.</EmptyText>
      )}
    </DrawerSection>
  )
}
