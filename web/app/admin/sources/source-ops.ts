import type { AdminSource } from '@/app/admin/lib/api'
import { errorMessage } from '@/app/admin/lib/format'
import { BASE_PATH } from '@/lib/base-path'

/**
 * A pending category-off. One at a time: the confirm renders inline on the
 * row that asked, exactly like the single-source confirm in the drawer, and
 * always, even with zero subscriptions: stopping fleet-wide pulls deserves
 * the same ceremony either way.
 */
export interface PendingSwitchOff {
  /** Which row is asking: `kind:<kind>`, `group:<name>`, or `names`. */
  key: string
  selector: { kind?: string; group?: string; names?: string[] }
  /** Subscriptions on the currently ACTIVE sources in the selection; the
   *  already-off ones lose nothing by this write. */
  subscriptions: number
  label: string
}

/** The 409 payload when a delete is refused: what still hangs off it. */
export interface DeleteBlocked {
  jobs: number
  subscribers: number
  board_rows: number
}

export interface IngestProgress {
  source: string
  task_id: string
  status: string
  done: number
  total: number
  error?: string | null
}

export interface LastPull {
  status: string
  finished_at: string | null
  error?: string | null
}

/** The last finished pull per source, failure reason included, as the API computes
 *  it for every row of GET /admin/sources. */
export function lastPullOf(s: AdminSource): LastPull | undefined {
  if (!s.last_ingest_status && !s.last_ingest_at) return undefined
  return {
    status: s.last_ingest_status ?? 'unknown',
    finished_at: s.last_ingest_at ?? null,
    error: s.last_ingest_error ?? null,
  }
}

export const PULL_INFLIGHT = new Set([
  'pending',
  'queued',
  'running',
  'awaiting_batch',
  'waiting',
])

/** A failure older than this is history, not a live alert. */
export function isRecent(ts: string | null): boolean {
  return ts !== null && Date.now() - new Date(ts).getTime() < 48 * 3600_000
}

export async function op(body: Record<string, unknown>): Promise<unknown> {
  const res = await fetch(`${BASE_PATH}/admin/api/admin-sources`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) {
    const d = (await res.json().catch(() => null)) as unknown
    // The status rides along on the error so callers can tell a refusal
    // (400, the API's own reason) from unavailability (anything else)
    // without parsing the sentence back apart.
    throw Object.assign(
      new Error(
        errorMessage(d) ?? `the API answered ${res.status}; try a refresh`,
      ),
      { status: res.status, detail: d as Record<string, unknown> | null },
    )
  }
  return res.json()
}

/** True when an op() failure means the endpoint could not run at all (a
 * missing route, a 500, a network drop, which carries no status) rather
 * than a 400 refusal with the API's own reason. */
export function opUnavailable(e: Error): boolean {
  const status = (e as Error & { status?: number }).status
  return e.message.includes('not deployed') || status !== 400
}

/** What the drawer edits. Sent whole on save, so a cleared field clears. */
export type SourceFields = {
  description: string
  listings_url: string
  company: string
  title_pattern: string
  /** number when the input parsed, the raw string otherwise: garbage
   *  travels to the API and comes back as its refusal. Absent when the
   *  deployed API does not serve the field. */
  ingest_interval_hours?: number | string
  /** The cap where the API serves it; null clears it. */
  pull_cap_hours?: number | string | null
}

/** How often a source is pulled, in the words a person says. */
const INTERVAL_PRESETS = [1, 6, 12, 24, 48, 168]
export function intervalLabel(h: number): string {
  if (h === 1) return 'hourly'
  if (h === 24) return 'daily'
  if (h === 168) return 'weekly'
  return h % 24 === 0 ? `every ${h / 24} days` : `every ${h} hours`
}

/** Preset choices, plus the current value when it is not a preset, so a
 *  hand-set 36 shows as itself rather than as "varies". */
export function intervalOptions(current: number | null) {
  const vals = [
    ...new Set([...INTERVAL_PRESETS, ...(current !== null ? [current] : [])]),
  ].sort((a, b) => a - b)
  return vals.map((v) => ({ value: String(v), label: intervalLabel(v) }))
}

/** The one interval a whole selection shares, or null for "varies". */
export function uniformInterval(set: Set<number>): number | null {
  return set.size === 1 ? [...set][0] : null
}
