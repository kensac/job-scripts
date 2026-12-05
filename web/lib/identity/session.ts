import 'server-only'
import { connection } from 'next/server'
import { cache } from 'react'
import { devIdentityActive } from './dev-identity'
import { apiBase, identityHeaders } from './upstream'

const SESSION_TIMEOUT_MS = 10_000

/** The signed-in person, as the API states it. */
export type SessionUser = {
  id: number
  email: string
  name: string | null
  /** The API's own answer; it still enforces every admin route itself. */
  is_admin: boolean
}

/** Why there is no session to show: the person is signed out, or the API
 *  could not say. The two render differently (frontend.md, the four
 *  states): only the first sends someone to sign in. */
export type SessionResult =
  | { kind: 'signed-in'; user: SessionUser }
  | { kind: 'signed-out' }
  | { kind: 'unavailable'; code: string; message: string }

export function readSessionUser(body: unknown): SessionUser | null {
  const user = (body as { user?: Record<string, unknown> } | null)?.user
  if (!user || typeof user.id !== 'number' || typeof user.email !== 'string') {
    return null
  }
  return {
    id: user.id,
    email: user.email,
    name: typeof user.name === 'string' ? user.name : null,
    is_admin: user.is_admin === true,
  }
}

/**
 * The current request's session, read once per request from
 * GET /v1/auth/session with the request's own session cookie.
 */
export const currentSession = cache(async (): Promise<SessionResult> => {
  // A session belongs to a request, never to a build: without this, a build
  // with no API configured prerenders the "unavailable" answer as a static
  // page and serves it forever.
  await connection()
  const base = apiBase()
  if (!base) {
    return {
      kind: 'unavailable',
      code: 'API_UNCONFIGURED',
      message: 'JOBTRACKER_API_URL is not configured',
    }
  }
  const headers = { accept: 'application/json', ...(await identityHeaders()) }
  let res: Response
  try {
    res = await fetch(`${base}/v1/auth/session`, {
      headers,
      cache: 'no-store',
      // Every gated page waits on this; a hung API shows as unavailable in
      // seconds rather than holding the page for undici's five minutes.
      signal: AbortSignal.timeout(SESSION_TIMEOUT_MS),
    })
    if (res.status === 404 && devIdentityActive()) {
      res = await devSession(base, headers)
    }
  } catch {
    return {
      kind: 'unavailable',
      code: 'UPSTREAM_UNREACHABLE',
      message: 'the tracker API is unreachable',
    }
  }
  if (res.status === 401) return { kind: 'signed-out' }
  if (!res.ok) {
    return {
      kind: 'unavailable',
      code: `HTTP_${res.status}`,
      message: `the tracker API answered ${res.status}`,
    }
  }
  const user = readSessionUser(await res.json().catch(() => null))
  return user
    ? { kind: 'signed-in', user }
    : {
        kind: 'unavailable',
        code: 'BAD_SESSION',
        message: 'the tracker API answered with no user',
      }
})

/**
 * An API without /v1/auth/session, reached through the dev identity: the
 * bootstrap route names the user, and its age limit is lifted exactly for
 * administrators (api.routers.users_routes.account._grants), which is the
 * API's own admin test. Goes with dev-identity.ts.
 */
async function devSession(
  base: string,
  headers: Record<string, string>,
): Promise<Response> {
  const res = await fetch(`${base}/v1/users/bootstrap`, {
    method: 'POST',
    headers,
    cache: 'no-store',
  })
  if (!res.ok) return res
  const body = (await res.json()) as {
    user?: Record<string, unknown>
    grants?: { limits?: { max_age_days?: number | null } }
  }
  return Response.json({
    user: {
      ...body.user,
      is_admin: body.grants?.limits?.max_age_days === null,
    },
  })
}
