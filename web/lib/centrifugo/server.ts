import 'server-only'

import { SignJWT } from 'jose'

/**
 * Server-side Centrifugo helpers. Centrifugo is the self-hosted realtime
 * (WebSocket) server. The web app may run on a serverless host, which
 * can't hold long-lived sockets, so browsers connect their WS straight to
 * Centrifugo while these helpers (running in serverless functions) mint connection
 * tokens and publish messages over plain HTTP.
 *
 * Two secrets, both server-only (never sent to the browser):
 *   CENTRIFUGO_TOKEN_HMAC_SECRET, signs the per-user connection JWT
 *   CENTRIFUGO_API_KEY          , authorises server API calls (publish, etc.)
 *
 * CENTRIFUGO_API_URL is the server base, e.g. https://centrifugo.example.com
 */

const HMAC_SECRET = process.env.CENTRIFUGO_TOKEN_HMAC_SECRET
const API_KEY = process.env.CENTRIFUGO_API_KEY
const API_URL = process.env.CENTRIFUGO_API_URL

/** An HS256 JWT over `claims`, the form Centrifugo accepts for both token kinds. */
function signToken(
  claims: Record<string, string>,
  ttlSeconds: number,
): Promise<string> {
  if (!HMAC_SECRET) {
    throw new Error('CENTRIFUGO_TOKEN_HMAC_SECRET is not set')
  }
  return new SignJWT(claims)
    .setProtectedHeader({ alg: 'HS256', typ: 'JWT' })
    .setIssuedAt()
    .setExpirationTime(`${ttlSeconds}s`)
    .sign(new TextEncoder().encode(HMAC_SECRET))
}

/**
 * Mint a Centrifugo connection JWT (HS256) for a given subject. `sub` is the
 * user identity Centrifugo associates with the connection, pass the
 * authenticated user id, or an empty string for an anonymous connection.
 */
export function issueConnectionToken(
  sub: string,
  ttlSeconds = 60 * 60,
): Promise<string> {
  return signToken({ sub }, ttlSeconds)
}

/**
 * Mint a Centrifugo subscription JWT for one channel. Used for channels that
 * must not be client-subscribable (the jobtracker namespace): the server
 * checks authorisation first, then signs {sub, channel}; Centrifugo accepts
 * the subscribe only with this token.
 */
export function issueSubscriptionToken(
  sub: string,
  channel: string,
  ttlSeconds = 60 * 60,
): Promise<string> {
  return signToken({ sub, channel }, ttlSeconds)
}

/**
 * Call the Centrifugo server HTTP API. Generic over the documented methods
 * (publish, broadcast, presence, history, ...). Throws on transport or API
 * error so callers can surface failures.
 */
export async function centrifugoApi<T = unknown>(
  method: string,
  params: Record<string, unknown>,
): Promise<T> {
  if (!API_KEY || !API_URL) {
    throw new Error('CENTRIFUGO_API_KEY or CENTRIFUGO_API_URL is not set')
  }
  const res = await fetch(`${API_URL}/api/${method}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `apikey ${API_KEY}`,
    },
    body: JSON.stringify(params),
    // Realtime fan-out must never be served from a cache.
    cache: 'no-store',
  })
  if (!res.ok) {
    throw new Error(`Centrifugo ${method} failed: HTTP ${res.status}`)
  }
  const json = (await res.json()) as { error?: { message: string }; result?: T }
  if (json.error) {
    throw new Error(`Centrifugo ${method} error: ${json.error.message}`)
  }
  return json.result as T
}

/** Publish a message to a channel. Subscribers receive it in real time. */
export function publish(channel: string, data: unknown): Promise<unknown> {
  return centrifugoApi('publish', { channel, data })
}
