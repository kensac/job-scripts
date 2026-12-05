'use client'

// Browser client for the job tracker. Every call goes through the Next.js
// proxy at /job-tracker/api/* (which adds the service token and user identity
// server-side). There is deliberately NO mock fallback: an unconfigured API
// surfaces as the error it is (the proxy's API_UNCONFIGURED message reaches
// the page's error state). A fixture cannot falsify the assumption it was
// built from: the last mock produced five defects it could not catch and
// three it invented in one night.

import posthog from 'posthog-js'
import { TrackerApiError } from '../types'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Normalise a list field from the API: a missing or null array (e.g. an
 * empty board serialised as `jobs: null`) must never reach a component as
 * undefined, because the pages map over these without re-checking.
 */
export function toArray<T>(v: unknown): T[] {
  return Array.isArray(v) ? (v as T[]) : []
}

/**
 * Client-side failure telemetry, as EVENTS rather than exceptions: pages
 * deliberately catch TrackerApiError and degrade honestly, which meant
 * no failure ever reached error tracking. Server-side capture (the
 * instrumentation hook) owns exception-grade reporting; this event covers
 * the one vantage the server cannot see, the browser failing to reach or
 * parse the proxy at all, plus the client's view of 5xx for correlation.
 */
function reportApiFailure(props: Record<string, unknown>): void {
  try {
    // Query values can contain private notes, names and saved criteria.
    // Failure aggregation needs the endpoint, never the person's search.
    posthog.capture('tracker_api_failure', {
      ...props,
      ...(typeof props.path === 'string'
        ? { path: props.path.split('?')[0] }
        : {}),
    })
  } catch {
    // Telemetry never breaks the call path.
  }
}

export async function call<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  let res: Response
  try {
    const binary = body instanceof Blob
    res = await fetch(`${BASE_PATH}/api/v1${path}`, {
      method,
      headers:
        body !== undefined
          ? {
              'content-type': binary
                ? 'application/octet-stream'
                : 'application/json',
            }
          : undefined,
      body: binary
        ? body
        : body !== undefined
          ? JSON.stringify(body)
          : undefined,
      cache: 'no-store',
    })
  } catch {
    reportApiFailure({ method, path, kind: 'network' })
    throw new TrackerApiError('NETWORK', 'could not reach the tracker API', 0)
  }
  // A non-JSON body never came from the API: either the gate bounced the
  // call to the sign-in page (HTML, 200 or 401), or something in front of
  // the API (an edge, a proxy, a firewall) answered in its own words. One
  // 'session expired' verdict for both would send people to reload for a
  // blip that was not theirs. Keep the sign-in reading for
  // the statuses sign-in produces; name the rest for what they are, and
  // report them: the API's own log never sees these.
  const contentType = res.headers.get('content-type') ?? ''
  if (!contentType.includes('json')) {
    if (res.status === 401 || res.status === 200 || res.redirected) {
      throw new TrackerApiError(
        'UNAUTHENTICATED',
        'your session expired; reload to sign in again',
        res.status,
      )
    }
    const bare = path.split('?')[0]
    reportApiFailure({
      method,
      path: bare,
      kind: 'non_json',
      status: res.status,
    })
    console.warn(
      `tracker api: ${method} ${bare} answered ${res.status} without JSON (something in front of the API)`,
    )
    throw new TrackerApiError(
      `BLOCKED_${res.status}`,
      `the tracker API was unreachable for a moment (${res.status})`,
      res.status,
    )
  }
  if (!res.ok) {
    if (res.status >= 500) {
      reportApiFailure({ method, path, kind: 'server', status: res.status })
    }
    // Two error shapes reach here: the proxy's own errors are
    // {error: {code, message}}, while upstream Python API errors pass
    // through as FastAPI's {detail: {code, message}} (or a bare string).
    const payload = (await res.json().catch(() => null)) as {
      error?: { code?: string; message?: string }
      detail?: { code?: string; message?: string } | string
    } | null
    const detail =
      payload?.detail !== null && typeof payload?.detail === 'object'
        ? payload.detail
        : undefined
    const code = detail?.code ?? payload?.error?.code ?? `HTTP_${res.status}`
    throw new TrackerApiError(
      code,
      detail?.message ??
        payload?.error?.message ??
        (typeof payload?.detail === 'string' ? payload.detail : undefined) ??
        `request failed (${res.status})`,
      res.status,
      detail as Record<string, unknown> | undefined,
    )
  }
  return res.json() as Promise<T>
}

/**
 * In-flight coalescing for the two reads every board mount doubles (the
 * grid and the onboarding checklist each ask for settings and options on
 * first paint). Only a CONCURRENT duplicate shares the promise; a later
 * call always refetches, so read-fresh-then-write flows stay fresh.
 */
export function coalesce<T>(
  inflight: { p: Promise<T> | null },
  run: () => Promise<T>,
): Promise<T> {
  if (inflight.p) return inflight.p
  const p = run().finally(() => {
    inflight.p = null
  })
  inflight.p = p
  return p
}
