import 'server-only'
import { devIdentityHeaders } from './dev-identity'
import { sessionCookie } from './upstream'

/** Request headers the API may read. Everything else (other cookies, the
 *  browser's encodings, hop-by-hop headers) stays here. */
const REQUEST_HEADERS = [
  'accept',
  'accept-language',
  'authorization',
  'content-type',
  'if-match',
  'if-none-match',
  'if-modified-since',
  // The API refuses a cookie-authenticated write unless its Origin is the
  // instance's or it carries the session's CSRF token (#1839), so both
  // travel as the browser sent them.
  'origin',
  'range',
  'user-agent',
  'x-csrf-token',
] as const

/** Response headers the browser may read. content-encoding and
 *  content-length are dropped because fetch has already decoded the body. */
const RESPONSE_HEADERS = [
  'accept-ranges',
  'cache-control',
  'content-disposition',
  'content-range',
  'content-type',
  'etag',
  'last-modified',
  'location',
  'retry-after',
  'vary',
  'www-authenticate',
] as const

export function isPublicPath(apiPath: string): boolean {
  return apiPath.startsWith('/v1/public/')
}

export function upstreamRequestHeaders(
  incoming: Headers,
  apiPath: string,
  origin: URL,
): Headers {
  const out = new Headers()
  for (const name of REQUEST_HEADERS) {
    const v = incoming.get(name)
    if (v !== null) out.set(name, v)
  }
  if (!isPublicPath(apiPath)) {
    const cookie = sessionCookie(incoming.get('cookie'))
    if (cookie) out.set('cookie', cookie)
    for (const [k, v] of Object.entries(devIdentityHeaders())) out.set(k, v)
  } else {
    out.delete('authorization')
  }
  // What the proxy in front of this app said about the client; this app
  // is not the edge and cannot add to it.
  const forwarded = incoming.get('x-forwarded-for')
  if (forwarded) out.set('x-forwarded-for', forwarded)
  out.set('x-forwarded-host', incoming.get('host') ?? origin.host)
  out.set('x-forwarded-proto', origin.protocol.replace(/:$/, ''))
  return out
}

export function downstreamHeaders(upstream: Headers): Headers {
  const out = new Headers()
  for (const name of RESPONSE_HEADERS) {
    const v = upstream.get(name)
    if (v !== null) out.set(name, v)
  }
  for (const cookie of upstream.getSetCookie()) out.append('set-cookie', cookie)
  if (!out.has('cache-control')) out.set('cache-control', 'no-store')
  return out
}
