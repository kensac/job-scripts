/**
 * What a board status MEANS, served by the API and remembered here.
 *
 * `GET /user/jobs/options` carries `status_meta` (job-scripts #360): for
 * every status name, whether it ends an application and which outcome it
 * is. Before that shipped the two facts were decided client-side by
 * name (Accepted / Rejected* / No Longer Interested), so a status added
 * on the server rendered as "in motion" and counted as in play. The
 * name-based rules survive here only as the fallback for an API that has
 * not sent the registry yet, or a name it did not list (the column is
 * free text, so a sheet-imported "Rejected - Phone screen" can exist that
 * the canon never named; startsWith covers those).
 *
 * Module-level on purpose: every surface that reads a status (the board,
 * the drawer, the stats page) calls the same options endpoint, and the
 * first answer teaches all of them.
 */

export type StatusOutcome = 'won' | 'lost' | 'withdrawn' | null

export interface StatusMeta {
  name: string
  terminal: boolean
  outcome: StatusOutcome
}

let served: Map<string, StatusMeta> | null = null

/** Remember the served registry; an empty list is not a registry. */
export function rememberStatusMeta(meta: readonly StatusMeta[]): void {
  if (meta.length === 0) return
  served = new Map(meta.map((m) => [m.name, m]))
}

/** Test seam. */
export function forgetStatusMeta(): void {
  served = null
}

function fallbackOutcome(name: string): StatusOutcome {
  if (name === 'Accepted') return 'won'
  if (name.startsWith('Rejected')) return 'lost'
  if (name === 'No Longer Interested' || name === 'Withdrawn')
    return 'withdrawn'
  return null
}

/**
 * Whether a status ends an application (nothing further will happen).
 * Everything else with a status is "in play"; no status at all is intake.
 */
export function isTerminalStatus(name: string): boolean {
  const m = served?.get(name)
  if (m) return m.terminal
  return fallbackOutcome(name) !== null
}

/** The outcome a terminal status records; null for a status still in play. */
export function statusOutcome(name: string): StatusOutcome {
  const m = served?.get(name)
  if (m) return m.terminal ? m.outcome : null
  return fallbackOutcome(name)
}
