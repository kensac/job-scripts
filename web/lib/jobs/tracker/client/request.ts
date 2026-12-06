'use client'

// Browser client for the job tracker. Every call goes through the Next.js
// proxy at /job-tracker/api/* (which adds the service token and user identity
// server-side). There is deliberately NO mock fallback: an unconfigured API
// surfaces as the error it is (the proxy's API_UNCONFIGURED message reaches
// the page's error state). A fixture cannot falsify the assumption it was
// built from: the last mock produced five defects it could not catch and
// three it invented in one night.

import { createApiClient, type ApiClient } from '@jobtracker/api-client'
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

/**
 * The browser's fetch for every tracker call: the proxy's URL is the
 * request's own, and a failure leaves here as a TrackerApiError, so a
 * response this returns is always a 2xx JSON one.
 */
async function trackerFetch(
  input: RequestInfo | URL,
  init?: RequestInit,
): Promise<Response> {
  const request = new Request(input, init)
  const url = new URL(request.url)
  return send(
    request.method,
    url.pathname.slice(`${BASE_PATH}/api/v1`.length) + url.search,
    () => fetch(new Request(request, { cache: 'no-store' })),
  )
}

/** One call to the proxy, read the same way whichever client made it. */
async function send(
  method: string,
  path: string,
  run: () => Promise<Response>,
): Promise<Response> {
  let res: Response
  try {
    res = await run()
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
  return res
}

/**
 * The typed client for the tracker's calls, generated from the API's
 * contract (packages/api-client), through this origin's proxy with the
 * browser's own session cookie. A request or response that disagrees with
 * the contract fails to compile.
 */
export const api: ApiClient = createApiClient({
  // Absolute, from the page's own origin: a Request takes no relative URL
  // outside a document. Only a browser calls this client ('use client').
  baseUrl: `${typeof window === 'undefined' ? '' : window.location.origin}${BASE_PATH}/api`,
  credentials: { kind: 'cookie' },
  fetch: trackerFetch,
})

/**
 * A typed call's body. trackerFetch has already thrown for anything but a
 * 2xx JSON answer, so the body is the operation's declared response.
 */
export async function data<T>(
  call: Promise<{ data?: T; response: Response }>,
): Promise<T> {
  return (await call).data as T
}

/** An untyped call, for the modules not yet on the generated client. */
export async function call<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const binary = body instanceof Blob
  const res = await send(method, path, () =>
    fetch(`${BASE_PATH}/api/v1${path}`, {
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
    }),
  )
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
