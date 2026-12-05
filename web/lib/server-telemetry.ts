import { PostHog } from 'posthog-node'
import {
  posthogServerHost,
  posthogServerKey,
  RELEASE,
} from './telemetry/config'

/**
 * Server-side error capture, present only when PostHog is configured
 * (lib/telemetry/config.ts). The browser owns product analytics and
 * render exceptions; this side owns request errors (instrumentation.ts)
 * and upstream API failures the proxy observes.
 */
let client: PostHog | null = null

export function getPostHogServer(): PostHog | null {
  const key = posthogServerKey()
  if (!key) return null
  if (!client) {
    const host = posthogServerHost()
    client = new PostHog(key, {
      ...(host ? { host } : {}),
      // A long-running server, so batching would be safe; flushing each
      // event keeps an error from waiting on a batch that a restart loses.
      flushAt: 1,
      flushInterval: 0,
    })
  }
  return client
}

/** A thrown server error, exception-grade (groups in error tracking). */
export async function captureServerException(
  error: unknown,
  properties: Record<string, unknown>,
): Promise<void> {
  try {
    const ph = getPostHogServer()
    if (!ph) return
    ph.captureException(
      error instanceof Error ? error : new Error(String(error)),
      { properties: { release: RELEASE, ...properties } },
    )
    await ph.flush()
  } catch (sendError) {
    // Telemetry never breaks the request path, and a dead send path is
    // not silence either.
    console.error('telemetry send failed (captureServerException)', sendError)
  }
}

/**
 * How long the proxy waits on the API before answering 504. Some admin
 * reads are slow but finish: on 2026-11-01 GET /v1/analytics/sources took
 * 134 to 153 s and /v1/admin/filter-insights/rejection-reasons up to
 * 126 s. The bound leaves room for those and still ends a hung request.
 */
export const UPSTREAM_TIMEOUT_MS = 280_000

/**
 * An upstream API answering badly is a fact, not a crash: recorded as an
 * event so the proxy's view of the API is queryable without filling error
 * tracking with identical synthetic stacks.
 */
export function captureUpstreamFailure(props: {
  service: 'jobtracker'
  surface: 'job-tracker-proxy' | 'job-scripts-admin'
  path: string
  method: string
  status: number
  /** What answered: absent for the API's own 5xx; 'edge_empty_body' for a
   *  bare status with no body, which is a deny in front of the API;
   *  'timeout' when nothing answered within UPSTREAM_TIMEOUT_MS. */
  kind?: 'edge_empty_body' | 'timeout'
}): void {
  try {
    const ph = getPostHogServer()
    if (!ph) return
    ph.capture({
      distinctId: 'server',
      event: 'upstream_api_failure',
      properties: { release: RELEASE, ...props },
    })
    void ph
      .flush()
      .catch((e) => console.error('telemetry send failed (upstream)', e))
  } catch (sendError) {
    console.error('telemetry send failed (upstream)', sendError)
  }
}
