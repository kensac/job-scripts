import type { InflightTask, RunAdmission } from './common'

export interface JobFilter {
  /** Numeric on the live API; treat as opaque. */
  id: string | number
  name: string
  prompt: string
  enabled: boolean
  /** This filter's in-flight run, served by the list (job-scripts #402);
   *  absent on older APIs. */
  task?: InflightTask | null
  /** Whether this filter may be run now; absent on older APIs. */
  run_admission?: RunAdmission | null
  /** Which preset this filter was adopted from; null for a hand-written
   *  filter. Absent until the API ships it (feat/filter-preset-id); read
   *  by presence, with name matching as the fallback. */
  preset_id?: number | null
}

/** Why a save did not enqueue a re-run. DEFERRED is not a fault: the
 *  person's group is not rejudged on every change, so the filter waits
 *  for the next scheduled pass unless they run it now. */
export type RunBlocked =
  null | 'NO_API_KEY' | 'NO_MODEL' | 'BUDGET_EXCEEDED' | 'DEFERRED'

export interface FilterSaveResponse extends JobFilter {
  /** Set when saving auto-enqueued a re-evaluation run. */
  task_id: string | null
  run_blocked: RunBlocked
  /** The server's sentence for a blocked re-run: the numbers, and the way
   *  past it (the person's own key). Absent on an older deploy. */
  run_blocked_message?: string | null
}

export interface FilterPreset {
  /** The live API issues numeric ids; treat as opaque. */
  id: string | number
  name: string
  description: string
  prompt: string
  on_ambiguous: string
  fail_closed: boolean
}
