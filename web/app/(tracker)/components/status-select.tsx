'use client'

import { ChevronDown } from 'lucide-react'
import { jobStatusTone } from '@/lib/jobs/tracker/status-tones'
import { JOB_STATUSES, type JobStatus } from '@/lib/jobs/tracker/types'

// The predicate reads the served status registry (lib/jobs/tracker/
// status-meta); re-exported here because every board surface imports it
// from the status control.
export { isTerminalStatus } from '@/lib/jobs/tracker/status-meta'

/**
 * The one status control, shared by the board's status column and the job
 * drawer's header: a native select styled as the status tag, one click to
 * open, width hugging the current value. Wherever a status is READ, it
 * should also be writable with this.
 */
export function StatusSelect({
  value,
  statuses,
  onChange,
  className,
}: {
  value: string | null
  /** Options beyond the canon (server adds anything already in use). */
  statuses?: string[]
  onChange: (next: JobStatus | null) => void
  className?: string
}) {
  const opts = statuses ?? [...JOB_STATUSES]
  // The width calc reserves 1.6em precisely so this chevron has a home:
  // a menu with no indicator reads as a plain tag, and the maintainer could
  // not tell it was clickable.
  return (
    <span className="relative inline-flex">
      <ChevronDown
        className="pointer-events-none absolute top-1/2 right-1 h-3 w-3 -translate-y-1/2 opacity-60"
        strokeWidth={1.5}
      />
      <select
        aria-label="Status"
        value={value ?? ''}
        // Capture phase: AG Grid's native row-selection handler runs
        // before React's bubbled events, so a bubble-phase stop was too
        // late and opening the menu also selected the row.
        onClickCapture={(e) => e.stopPropagation()}
        onChange={(e) => onChange((e.target.value || null) as JobStatus | null)}
        className={`max-w-full cursor-pointer appearance-none truncate rounded px-1.5 py-px text-xs outline-none ${jobStatusTone(value)} ${className ?? ''}`}
        style={{ width: `calc(${(value ?? 'Not Applied').length}ch + 1.6em)` }}
      >
        <option value="">Not Applied</option>
        {opts.map((st) => (
          <option key={st} value={st}>
            {st}
          </option>
        ))}
      </select>
    </span>
  )
}
