'use client'

import { PageHeader } from '@/app/admin/ui/kit'
import { FilterInsightTab } from '../components/filter-insight-tab'

/**
 * What each filter rejected, one of the Diagnostics pages. `?hash=` opens a
 * specific filter version's drawer; the Filters page's old insight tab
 * redirects here with it.
 */
export default function FilterInsightPage() {
  return (
    <div>
      <PageHeader
        title="Filter insight"
        description="What each filter does with what it sees: how much it rejects, for what, and the postings it dropped."
      />
      <FilterInsightTab />
    </div>
  )
}
