import { TrackerApiError } from '@/lib/jobs/tracker/types'

/** A 404 or 405 means this API deployment does not serve the route yet. */
export function isMissing(e: unknown): boolean {
  return e instanceof TrackerApiError && (e.status === 404 || e.status === 405)
}
