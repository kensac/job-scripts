import { NextResponse, type NextRequest } from 'next/server'
import {
  downstreamHeaders,
  upstreamRequestHeaders,
  upstreamSignal,
} from '@/lib/identity/proxy'
import { apiBase } from '@/lib/identity/upstream'
import {
  captureUpstreamFailure,
  UPSTREAM_TIMEOUT_MS,
} from '@/lib/server-telemetry'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/**
 * The API, served from this app's own origin: /api/<path> is
 * JOBTRACKER_API_URL/<path>, so /api/v1/user/jobs is the API's
 * /v1/user/jobs. One origin means the API's session cookie belongs to the
 * site, and the browser, the extension and this server all reach the API
 * the same way (#1836, "Web app").
 *
 * This forwards; it decides nothing. The person's session cookie travels as
 * it came and the API answers who they are, what they may see, and whether
 * they are an administrator. There is no service token on this path.
 *
 * A request carrying a personal access token (`Authorization: Bearer`, the
 * paired browser extension's, which sends no cookies) goes with that token
 * unchanged and no other identity: the API checks the token
 * (lib/identity/proxy.ts).
 *
 * A live feed (/v1/events, /v1/admin/events) is a body that stays open:
 * it passes through as it is written, bounded by the browser staying
 * rather than by UPSTREAM_TIMEOUT_MS once the API has answered.
 *
 * A public route (/v1/public/*) gets no identity at all: an authenticated
 * request provisions a user, and a visitor reading a public list has not
 * signed up for anything (frontend.md, the public list feedback rule).
 */

/** An answer of the proxy's own, in the API's refusal shape. */
function refuse(status: number, code: string, message: string) {
  return NextResponse.json(
    { detail: { code, message } },
    { status, headers: { 'cache-control': 'no-store' } },
  )
}

async function proxy(
  req: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const base = apiBase()
  if (!base) {
    return refuse(
      503,
      'API_UNCONFIGURED',
      'JOBTRACKER_API_URL is not configured',
    )
  }
  const { path } = await params
  const apiPath = `/${path.map(encodeURIComponent).join('/')}`
  const target = `${base}${apiPath}${req.nextUrl.search}`
  const reportFailure = (
    status: number,
    kind?: 'timeout' | 'edge_empty_body',
  ) =>
    captureUpstreamFailure({
      service: 'jobtracker',
      surface: 'job-tracker-proxy',
      path: apiPath,
      method: req.method,
      status,
      ...(kind ? { kind } : {}),
    })

  const hasBody = req.method !== 'GET' && req.method !== 'HEAD'
  const { signal, answered } = upstreamSignal(
    apiPath,
    req.signal,
    UPSTREAM_TIMEOUT_MS,
  )
  let upstream: Response
  try {
    const init: RequestInit & { duplex?: 'half' } = {
      method: req.method,
      headers: upstreamRequestHeaders(req.headers, apiPath, req.nextUrl),
      cache: 'no-store',
      // A redirect is the API's answer to the browser (a sign-in handing
      // over to a provider), not something to follow here.
      redirect: 'manual',
      signal,
    }
    if (hasBody && req.body) {
      init.body = req.body
      init.duplex = 'half'
    }
    upstream = await fetch(target, init)
  } catch (e) {
    const timedOut = e instanceof Error && e.name === 'TimeoutError'
    reportFailure(0, timedOut ? 'timeout' : undefined)
    return timedOut
      ? refuse(
          504,
          'UPSTREAM_TIMEOUT',
          'the tracker API did not answer in time',
        )
      : refuse(502, 'UPSTREAM_UNREACHABLE', 'the tracker API is unreachable')
  } finally {
    answered()
  }

  if (upstream.status >= 500) reportFailure(upstream.status)
  const out = downstreamHeaders(upstream.headers)
  // The API always answers in JSON. An empty body with no content type is
  // something in front of it answering with a bare status; label it so
  // the client reads it as BLOCKED_<status>, and record it, because the
  // API's own log never shows it.
  const edgeReply =
    !upstream.headers.get('content-type') &&
    !upstream.ok &&
    upstream.status !== 304 &&
    (!upstream.body || upstream.headers.get('content-length') === '0')
  if (edgeReply) {
    reportFailure(upstream.status, 'edge_empty_body')
    out.set('content-type', 'text/plain')
  }
  const bodyless =
    req.method === 'HEAD' || upstream.status === 204 || upstream.status === 304
  return new NextResponse(bodyless ? null : upstream.body, {
    status: upstream.status,
    headers: out,
  })
}

export {
  proxy as GET,
  proxy as HEAD,
  proxy as POST,
  proxy as PUT,
  proxy as PATCH,
  proxy as DELETE,
  proxy as OPTIONS,
}
