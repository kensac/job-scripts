import Link from 'next/link'
import { ExternalLink } from 'lucide-react'
import { DrawerSection, Tag, quietLink } from '@/app/admin/ui/kit'
import { fmtDate, humanize } from '@/app/admin/lib/format'
import type { JobDetail } from '@/lib/jobs/tracker/types'

/**
 * Where this posting stands in the search, and the next step from here:
 * not applied yet, so Apply (the posting, where the extension fills the
 * form and tracks it); or applied, at the stage its mail puts it, with the
 * way into the pipeline and the mail behind it. Renders nothing on an API
 * that does not say, rather than guessing "not applied".
 */
export function ApplicationStanding({
  detail,
}: {
  detail: Pick<JobDetail, 'application' | 'job'>
}) {
  if (detail.application === undefined) return null
  const app = detail.application
  if (app === null) {
    return (
      <DrawerSection label="Your application">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-[var(--x-slate)]">
            Not applied yet. The extension fills the form on the posting and
            puts it on your board.
          </p>
          <a
            href={detail.job.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex h-8 items-center gap-1.5 rounded border border-[var(--x-rule)] bg-[var(--x-card)] px-3 text-sm whitespace-nowrap text-[var(--x-ink)] transition-colors hover:border-[var(--x-ash)] hover:bg-[var(--x-wash)] [@media(hover:none)]:h-9"
          >
            Apply
            <ExternalLink
              className="h-3.5 w-3.5 text-[var(--x-ash)]"
              strokeWidth={1.5}
              aria-hidden
            />
            <span className="sr-only"> (opens the posting)</span>
          </a>
        </div>
      </DrawerSection>
    )
  }
  return (
    <DrawerSection label="Your application">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-[var(--x-slate)]">
          <Tag tone="neutral">{humanize(app.stage)}</Tag>
          <span>
            {app.event_count === 0
              ? 'No mail about it yet.'
              : `${app.event_count === 1 ? 'One message' : `${app.event_count} messages`}, the last on ${fmtDate(app.last_event_at)}.`}
          </span>
        </p>
        <Link
          href={`/pipeline?id=${app.application_id}`}
          className={`text-sm text-[var(--x-ink)] ${quietLink}`}
        >
          {app.event_count === 0 ? 'Open in pipeline' : 'See it and its mail'}
        </Link>
      </div>
    </DrawerSection>
  )
}
