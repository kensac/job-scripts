'use client'

import { useState } from 'react'
import { Menu, PageHeader, RefreshButton } from '@/app/admin/ui/kit'
import { ReviewGateReport } from '../components/review-gate-report'

/**
 * The review gate funnel, one of the Diagnostics pages: how many postings
 * each gate held back from paid review and what that avoided. It explains
 * spend rather than controlling it, so it sits apart from AI spend.
 */
export default function AdminReviewGatesPage() {
  const [days, setDays] = useState(30)
  const [reloadKey, setReloadKey] = useState(0)
  return (
    <div>
      <PageHeader
        title="Review gates"
        description="What each gate held back from paid review, and the cost it avoided."
        actions={
          <>
            <Menu
              required
              value={String(days)}
              onChange={(v) => setDays(Number(v ?? '30'))}
              placeholder="30 days"
              label="Window"
              options={[
                { value: '7', label: '7 days' },
                { value: '30', label: '30 days' },
                { value: '90', label: '90 days' },
              ]}
            />
            <RefreshButton onClick={() => setReloadKey((k) => k + 1)} />
          </>
        }
      />
      <ReviewGateReport days={days} revision={reloadKey} />
    </div>
  )
}
