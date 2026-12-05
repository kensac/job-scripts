import 'server-only'
import { headers } from 'next/headers'
import { devIdentityHeaders } from './dev-identity'

/**
 * How this server reaches the API, and as whom.
 *
 * The web app holds no accounts and no credential of its own. A request it
 * makes on a person's behalf carries that person's session cookie, exactly
 * as the browser sent it, and the API decides who they are. The browser's
 * own API calls take the same path through app/api/[...path].
 */

/** The cookie the API issues a session in (the identity contract, #1836). */
export const SESSION_COOKIE = 'jt_session'

/** The API's base URL, read per call so a test or a late-bound environment
 *  sees the current value; null when unset. */
export function apiBase(): string | null {
  const url = process.env.JOBTRACKER_API_URL
  return url ? url.replace(/\/+$/, '') : null
}

/** The session cookie pair from a Cookie header, byte for byte, or null.
 *  Every other cookie on this origin (analytics, layout preferences) is
 *  the browser's business and does not travel to the API. */
export function sessionCookie(cookieHeader: string | null): string | null {
  if (!cookieHeader) return null
  for (const part of cookieHeader.split(';')) {
    const pair = part.trim()
    if (pair.startsWith(`${SESSION_COOKIE}=`)) return pair
  }
  return null
}

/** The identity a call to the API carries for the request with these
 *  headers: its session cookie. */
export function forwardedIdentity(incoming: Headers): Record<string, string> {
  const cookie = sessionCookie(incoming.get('cookie'))
  return { ...(cookie ? { cookie } : {}), ...devIdentityHeaders() }
}

/** The same, for a server component, action or route handler. */
export async function identityHeaders(): Promise<Record<string, string>> {
  return forwardedIdentity(await headers())
}
