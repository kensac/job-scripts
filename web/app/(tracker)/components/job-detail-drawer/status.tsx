'use client'

import {
  Btn,
  DrawerSection,
  EmptyText,
  Timeline,
  TimelineEntry,
} from '@/app/admin/ui/kit'
import { fmtDateTime } from '@/app/admin/lib/format'
import { jobStatusTone } from '@/lib/jobs/tracker/status-tones'
import type { JobDetail, JobPatch } from '@/lib/jobs/tracker/types'
import { isTerminalStatus } from '../status-select'
import type { SaveResult } from './your-row'

/** Every status change on this application, oldest first. */
export function StatusTimeline({ history }: { history: JobDetail['history'] }) {
  return (
    <DrawerSection label="Status timeline">
      {history.length === 0 ? (
        <EmptyText>
          No status changes recorded yet; history builds from here as you move
          this application along.
        </EmptyText>
      ) : (
        <Timeline>
          {history.map((h, i) => (
            <TimelineEntry key={i} current={i === history.length - 1}>
              <span
                className={`rounded px-1.5 py-px text-xs ${jobStatusTone(h.new_status)}`}
              >
                {h.new_status ?? 'Not Applied'}
              </span>
              {h.old_status && (
                <span className="ml-1.5 text-xs text-[var(--x-ash)]">
                  from {h.old_status}
                </span>
              )}
              <span className="ml-1.5 text-xs text-[var(--x-slate)] tabular-nums">
                {fmtDateTime(h.created_at)}
              </span>
            </TimelineEntry>
          ))}
        </Timeline>
      )}
    </DrawerSection>
  )
}

/** The decision moment gets a control: reading the posting ends in an
 *  outcome, recorded here rather than back on the board. */
export function NextStepAction({
  row,
  savePatch,
}: {
  row: JobDetail['row']
  savePatch: (patch: JobPatch) => Promise<SaveResult>
}) {
  if (!row || (row.status && isTerminalStatus(row.status))) return null
  return (
    <DrawerSection className="flex flex-wrap items-center gap-2">
      {!row.status ? (
        <Btn
          variant="primary"
          onClick={() =>
            savePatch({
              status: 'Application Submitted',
              ...(row.date_applied
                ? {}
                : {
                    date_applied: new Date().toISOString().slice(0, 10),
                  }),
            })
          }
        >
          Mark applied
        </Btn>
      ) : (
        <Btn
          variant="primary"
          onClick={() => savePatch({ status: 'Follow-up' })}
        >
          Log a follow-up
        </Btn>
      )}
      <span className="text-xs text-[var(--x-slate)]">
        {!row.status
          ? 'Stamps today as the applied date and starts the timeline.'
          : 'Records that you nudged them; the timeline keeps the date.'}
      </span>
    </DrawerSection>
  )
}
