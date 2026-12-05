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
  let res: Response
  try {
    res = await fetch(`${base}/v1${path}`, {
      method,
      headers: { 'content-type': 'application/json', ...identity },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      cache: 'no-store',
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    })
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
  return res.json() as Promise<T>
}
/** Absent stays absent: a missing count must not arrive as a zero, which
 *  would render as a measurement nobody made. */
export function optNum(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

export function num(v: unknown): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : 0
}
