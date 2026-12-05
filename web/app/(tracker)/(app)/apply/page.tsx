'use client'

import { useCallback } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { Hint, PageHeader, TabRow } from '@/app/admin/ui/kit'
import { AnswersTab } from './answers-tab'
import { FillsTab } from './fills-tab'
import { ProblemReportsTab } from './problem-reports-tab'
import { ReportTab } from './report-tab'

/**
 * What the assisted-apply extension did and learned (job-scripts #427):
 * the fill report (how the ladder of profile, answer bank, drafts, AI and
 * resume did on submitted forms, and the labels most often left blank or
 * corrected, which are the backlog), the bank of answers it remembered
 * from submits (inline edit, forget), the fills themselves, and the
 * problem reports a person sent from a form that would not fill, with
 * the captured page for triage. By presence: a 404 shows not-served.
 */

type Tab = 'report' | 'answers' | 'fills' | 'reports'

export default function ApplyPage() {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const tabParam = searchParams.get('tab')
  const tab: Tab =
    tabParam === 'answers' || tabParam === 'fills' || tabParam === 'reports'
      ? tabParam
      : 'report'
  const reportId = searchParams.get('report')
  const setParams = useCallback(
    (next: Record<string, string | null>) => {
      const p = new URLSearchParams(searchParams.toString())
      for (const [k, v] of Object.entries(next)) {
        if (v === null || v === '') p.delete(k)
        else p.set(k, v)
      }
      const qs = p.toString()
      router.push(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [searchParams, pathname, router],
  )

  return (
    <div>
      <PageHeader
        title="Applying"
        description="What the assisted-apply extension filled and what it learned."
      />
      <p className="mb-4 text-xs text-[var(--x-ash)]">
        <Hint text="It fills; you read the form and press submit. The blank and corrected labels below are the backlog: each is a fact the profile is missing or a wording it did not recognise.">
          How this works
        </Hint>
      </p>
      <div className="mb-4">
        <TabRow
          tabs={[
            {
              label: 'Report',
              active: tab === 'report',
              onClick: () => setParams({ tab: null, report: null }),
            },
            {
              label: 'Answers',
              active: tab === 'answers',
              onClick: () => setParams({ tab: 'answers', report: null }),
            },
            {
              label: 'Fills',
              active: tab === 'fills',
              onClick: () => setParams({ tab: 'fills', report: null }),
            },
            {
              label: 'Problem reports',
              active: tab === 'reports',
              onClick: () => setParams({ tab: 'reports', report: null }),
            },
          ]}
        />
      </div>
      {tab === 'report' && <ReportTab />}
      {tab === 'answers' && <AnswersTab />}
      {tab === 'fills' && <FillsTab />}
      {tab === 'reports' && (
        <ProblemReportsTab
          selected={reportId}
          onSelect={(id) => setParams({ tab: 'reports', report: id })}
        />
      )}
    </div>
  )
}
