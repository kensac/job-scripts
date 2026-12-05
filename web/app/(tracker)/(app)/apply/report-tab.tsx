import { useEffect, useState } from 'react'
import {
  Band,
  BandSkeleton,
  LoadState,
  Metric,
  Panel,
  PanelHead,
} from '@/app/admin/ui/kit'
import { fmtInt, humanize } from '@/app/admin/lib/format'
import { getApplyReport } from '@/lib/jobs/tracker/client'
import type { ApplyReport } from '@/lib/jobs/tracker/types'
import { isMissing } from './is-missing'

/** The ladder's rungs in the words a person uses; anything new the API
 *  adds falls through to humanize. */
const RUNG_LABEL: Record<string, string> = {
  profile: 'Profile',
  bank: 'Answer bank',
  draft: 'Drafted answer',
  ai: 'AI',
  resume: 'Resume file',
  blank: 'Blank',
}

export function ReportTab() {
  const [data, setData] = useState<ApplyReport | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  useEffect(() => {
    getApplyReport()
      .then((d) => {
        setData(d)
        setState('ok')
      })
      .catch((e: unknown) => setState(isMissing(e) ? 'missing' : 'error'))
  }, [])
  // The band is the first thing the report draws: hold its shape.
  if (state === 'loading') return <BandSkeleton caption />
  if (state === 'missing')
    return <LoadState state="missing" noun="the fill report" />
  if (state === 'error' || !data)
    return <LoadState state="error" noun="the fill report" />

  const rungs = Object.entries(data.by_rung).sort((a, b) => b[1] - a[1])
  const filledRate =
    data.fields > 0
      ? Math.round(
          ((data.fields - (data.by_rung.blank ?? 0)) / data.fields) * 100,
        )
      : null
  return (
    <div className="space-y-4">
      <Band>
        <Metric
          label="Forms submitted"
          value={fmtInt(data.forms_submitted)}
          caption="through the extension"
        />
        <Metric
          label="Fields filled"
          value={filledRate !== null ? `${filledRate}%` : ''}
          caption={`of ${fmtInt(data.fields)} fields on submitted forms`}
        />
        <Metric
          label="Kept as filled"
          value={
            data.fields > 0
              ? `${Math.round((data.filled_unchanged / data.fields) * 100)}%`
              : ''
          }
          caption="submitted without a change by you"
        />
        <Metric
          label="Left blank"
          value={fmtInt(data.by_rung.blank ?? 0)}
          danger={(data.by_rung.blank ?? 0) > 0}
          caption="fields nothing on the ladder could answer"
        />
      </Band>

      {rungs.length > 0 && (
        <Panel>
          <PanelHead
            title="Where answers came from"
            description="The ladder, in order: your profile, the answers it remembered, a drafted answer, the model, the resume file, and blank when none applied."
          />
          <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-2 text-xs">
            {rungs.map(([rung, n]) => (
              <li key={rung} className="tabular-nums">
                <span className="text-[var(--x-slate)]">
                  {RUNG_LABEL[rung] ?? humanize(rung)}
                </span>{' '}
                <span className="text-[var(--x-ink)]">{fmtInt(n)}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <LabelList
          title="Most often left blank"
          hint="Each is a fact the profile does not hold, or a label the ladder did not recognise; answer it once and the bank remembers."
          rows={data.most_often_blank}
        />
        <LabelList
          title="Most often corrected"
          hint="Filled, then changed by you before submit: the value or the wording the ladder picks is wrong for this label."
          rows={data.most_often_corrected}
        />
      </div>
    </div>
  )
}

function LabelList({
  title,
  hint,
  rows,
}: {
  title: string
  hint: string
  rows: Array<{ label: string; count: number }>
}) {
  return (
    <Panel>
      <PanelHead title={title} description={hint} />
      {rows.length === 0 ? (
        <p className="mt-3 text-xs text-[var(--x-ash)]">Nothing yet.</p>
      ) : (
        <ul className="mt-3 divide-y divide-[var(--x-hair)]">
          {rows.map((r) => (
            <li
              key={r.label}
              className="flex items-baseline justify-between gap-3 py-1.5 text-xs"
            >
              <span className="text-[var(--x-ink)]">{r.label}</span>
              <span className="text-[var(--x-slate)] tabular-nums">
                {fmtInt(r.count)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}
