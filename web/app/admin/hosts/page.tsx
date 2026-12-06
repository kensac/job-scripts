'use client'

import { Hint, PageHeader } from '@/app/admin/ui/kit'
import { HostsTab } from './hosts-tab'

/**
 * Host pacing, one of the Diagnostics pages: the pace kept against each
 * board host, per egress address. It explains why a board pulls slowly and
 * needs no attention while pulls succeed, so it sits apart from Sources.
 */
export default function AdminHostsPage() {
  return (
    <div>
      <PageHeader
        title="Host budgets"
        description={
          <>
            The pace kept against each board host, per egress address.{' '}
            <Hint text="Learned from refusals: which host is refusing which address, whether pulls are already backing off, and the floor they never go under.">
              how pace is learned
            </Hint>
          </>
        }
      />
      <HostsTab />
    </div>
  )
}
