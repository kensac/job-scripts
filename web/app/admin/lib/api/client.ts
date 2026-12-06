import { createApiClient, type ApiClient } from '@jobtracker/api-client'
import { NextResponse } from 'next/server'
import { apiBase, identityHeaders } from '@/lib/identity/upstream'
import {
  captureUpstreamFailure,
  UPSTREAM_TIMEOUT_MS,
} from '@/lib/server-telemetry'

/**
 * Data layer for the audit dashboard, backed by the Python jobtracker
 * service's /v1/admin endpoints. Each sibling module covers one backend
 * domain; index.ts re-exports them.
 *
 * These run server-side only (route handlers) and carry the caller's own
 * session to the API, which answers 403 FORBIDDEN to anyone it does not
 * hold to be an administrator.
 */

import type { Connection } from '../connection'

/**
 * Every admin list endpoint wraps its list in an envelope ({rows}, {groups},
 * {presets}, ...). Normalise defensively: a missing or null list must reach
 * the UI as [], never as the envelope object (that is exactly the
 * ".find/.map is not a function" crash class).
 */
export function toArray<T>(v: unknown): T[] {
  return Array.isArray(v) ? (v as T[]) : []
}

/** A connection's page_info, read defensively: a missing one ends the list
 * rather than inviting a request for a cursor nobody served. */
export function pageInfo(v: unknown): Connection<never>['page_info'] {
  const p = (v ?? {}) as Partial<Connection<never>['page_info']>
  return {
    end_cursor: typeof p.end_cursor === 'string' ? p.end_cursor : null,
    has_next_page: p.has_next_page === true,
  }
}

/** The `filterable` echo (the params a list endpoint accepts as filters,
 * job-scripts #362), by presence: an older API omits it and so does the
 * result. */
export function filterableEcho(v: unknown): { filterable?: string[] } {
  return Array.isArray(v)
    ? { filterable: v.filter((x): x is string => typeof x === 'string') }
    : {}
}

export class AdminApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    /** The full error payload, for callers that need more than code+message
     * (e.g. the attached counts on a 409 SOURCE_IN_USE). */
    readonly detail?: unknown,
  ) {
    super(message)
    this.name = 'AdminApiError'
  }
}

/** A route handler's answer for a failed admin call: the API's code,
 * message and status as `{error: {code, message}}`. Anything that is not
 * an AdminApiError is rethrown. */
export function adminErrorResponse(e: unknown): NextResponse {
  if (e instanceof AdminApiError) {
    return NextResponse.json(
      { error: { code: e.code, message: e.message } },
      { status: e.status },
    )
  }
  throw e
}

/**
 * The typed client for the admin's calls, generated from the API's
 * contract (packages/api-client): the API's own origin, the caller's
 * session from the incoming request, the upstream timeout. Built per call
 * because the API's address is read per call.
 */
export function adminApi(): ApiClient {
  const base = apiBase()
  if (!base) {
    throw new AdminApiError(
      'API_UNCONFIGURED',
      'JOBTRACKER_API_URL is not configured',
      503,
    )
  }
  return createApiClient({
    baseUrl: base,
    credentials: { kind: 'none' },
    headers: identityHeaders,
    fetch: (input, init) => {
      const request = new Request(input, init)
      const url = new URL(request.url)
      return send(
        request.method,
        url.pathname.slice('/v1'.length) + url.search,
        () =>
          fetch(
            new Request(request, {
              cache: 'no-store',
              signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
            }),
          ),
      )
    },
  })
}

/**
 * A typed call's body. `send` has already thrown an AdminApiError for any
 * failure, so the body is the operation's declared response.
 */
export async function data<T>(
  call: Promise<{ data?: T; response: Response }>,
): Promise<T> {
  return (await call).data as T
}

/** An untyped call, for the modules not yet on the generated client. */
export async function adminFetch<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const base = apiBase()
  if (!base) {
    throw new AdminApiError(
      'API_UNCONFIGURED',
      'JOBTRACKER_API_URL is not configured',
      503,
    )
  }
  const identity = await identityHeaders()
  const res = await send(method, path, () =>
    fetch(`${base}/v1${path}`, {
      method,
      headers: { 'content-type': 'application/json', ...identity },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      cache: 'no-store',
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    }),
  )
  return res.json() as Promise<T>
}

/** One call to the API, read the same way whichever client made it. */
async function send(
  method: string,
  path: string,
  run: () => Promise<Response>,
): Promise<Response> {
  let res: Response
  try {
    res = await run()
  } catch (e) {
    const timedOut = e instanceof Error && e.name === 'TimeoutError'
    captureUpstreamFailure({
      service: 'jobtracker',
      surface: 'job-scripts-admin',
      path,
      method,
      status: 0,
      ...(timedOut ? { kind: 'timeout' as const } : {}),
    })
    if (timedOut) {
      throw new AdminApiError(
        'UPSTREAM_TIMEOUT',
        'the tracker API did not answer in time',
        504,
      )
    }
    throw e
  }
  if (res.status >= 500) {
    // Queryable, where a console line in function logs was not.
    captureUpstreamFailure({
      service: 'jobtracker',
      surface: 'job-scripts-admin',
      path,
      method,
      status: res.status,
    })
  }
  if (res.status === 404) {
    throw new AdminApiError('NOT_FOUND', 'not found', 404)
  }
  if (!res.ok) {
    // The API uses FastAPI's envelope: {detail: {code, message, ...}} (or
    // detail as a bare string). Accept {error: {...}} and flat shapes too.
    const payload = (await res.json().catch(() => null)) as {
      error?: { code?: string; message?: string }
      detail?: { code?: string; message?: string } | string
      code?: string
      message?: string
    } | null
    const detail =
      payload?.detail !== null && typeof payload?.detail === 'object'
        ? payload.detail
        : undefined
    throw new AdminApiError(
      detail?.code ??
        payload?.error?.code ??
        payload?.code ??
        `HTTP_${res.status}`,
      detail?.message ??
        payload?.error?.message ??
        payload?.message ??
        (typeof payload?.detail === 'string' ? payload.detail : undefined) ??
        `admin api request failed (${res.status})`,
      res.status,
      payload,
    )
  }
  return res
}
/** Absent stays absent: a missing count must not arrive as a zero, which
 *  would render as a measurement nobody made. */
export function optNum(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

export function num(v: unknown): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : 0
}
