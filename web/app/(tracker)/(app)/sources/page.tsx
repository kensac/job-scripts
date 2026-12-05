'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { PageHeader, quietLink } from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import { getSettings } from '@/lib/jobs/tracker/client'
import type { JobCriteria } from '@/lib/jobs/tracker/types'
import { SourceCatalog } from './catalog'
import { SourceRequestPanel } from './requests'
import { useSubscriptions } from './use-subscriptions'

/**
 * Where jobs come from, organised the way the catalog is organised: the
 * sources (~751 as of 2026-09) arrive in bundles (quant, sp500,
 * startups…), so bundles are the page's structure rather than a side
 * panel beside a flat list. Sections collapse because hundreds of rows
 * open by default is the wall this page had; search cuts across all of
 * them and opens what it finds.
 */
export default function SourcesPage() {
  const subscriptions = useSubscriptions()
  const { sources } = subscriptions
  const [criteria, setCriteria] = useState<JobCriteria | null>(null)

  useEffect(() => {
    getSettings()
      .then((st) => setCriteria(st.criteria ?? {}))
      .catch(() => {})
  }, [])

  const enabledCount = sources?.filter((s) => s.enabled).length ?? 0

  return (
    <div>
      <PageHeader
        title="Sources"
        count={
          sources !== null
            ? `${fmtInt(enabledCount)} of ${fmtInt(sources.length)} on`
            : undefined
        }
        description="Places the tracker collects job postings from. Turn a source off and new postings from it stop appearing; nothing already in your tracker is touched."
      />
      {criteria !== null &&
        ((criteria.excluded_locations?.length ?? 0) > 0 ||
          criteria.date_posted_after) && (
          <p className="-mt-2 mb-4 text-xs text-[var(--x-slate)]">
            Your criteria also apply on top:
            {criteria.date_posted_after &&
              ` posted after ${criteria.date_posted_after};`}
            {(criteria.excluded_locations?.length ?? 0) > 0 &&
              ` excluding ${criteria.excluded_locations!.join(', ')};`}{' '}
            <Link href="/filters" className={quietLink}>
              edit on Filters
            </Link>
            .
          </p>
        )}

      {/* One column: the request panel is short and the catalog is long,
          and side by side the request column was mostly blank page. */}
      <div className="space-y-4">
        <SourceCatalog {...subscriptions} enabledCount={enabledCount} />
        <SourceRequestPanel sources={sources} />
      </div>
    </div>
  )
}
