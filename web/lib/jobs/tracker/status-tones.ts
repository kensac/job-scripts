/**
 * The status palette for the tracker board, on the shared kit tokens
 * (resolved inside the .rampx scope). Mapping, per DESIGN.md: Not Applied =
 * neutral outline; the active pipeline (Applied through Follow-up) = indigo
 * tint (in motion, worth attention); Accepted = green (the one win state);
 * Rejected* = crimson; No Longer Interested = quiet muted (a decision, not
 * an outcome).
 */

import { isTerminalStatus, statusOutcome } from './status-meta'

const TONE = {
  notApplied:
    'border border-[var(--x-hair)] bg-[var(--x-card)] text-[var(--x-slate)]',
  pipeline:
    'border border-[var(--x-accent-line)] bg-[var(--x-accent-wash)] text-[var(--x-accent)]',
  positive:
    'border border-[var(--x-good-line)] bg-[var(--x-good-wash)] text-[var(--x-good)]',
  negative:
    'border border-[var(--x-danger-line)] bg-[var(--x-danger-wash)] text-[var(--x-danger)]',
  muted: 'border border-[var(--x-hair)] bg-[var(--x-wash)] text-[var(--x-ash)]',
} as const

/**
 * Tag classes for a job status ('' / null = Not Applied). The meaning of
 * a name comes from the served registry (status-meta), with the name
 * rules as the fallback: a terminal status the server calls "won" is the
 * green one, "lost" crimson, "withdrawn" quiet, and a terminal status
 * with no outcome is quiet too (over, and not a win).
 */
export function jobStatusTone(status: string | null | undefined): string {
  if (!status) return TONE.notApplied
  const outcome = statusOutcome(status)
  if (outcome === 'won') return TONE.positive
  if (outcome === 'lost') return TONE.negative
  if (outcome === 'withdrawn') return TONE.muted
  if (isTerminalStatus(status)) return TONE.muted
  return TONE.pipeline
}
