import 'server-only'
import { NextResponse } from 'next/server'
import { currentSession } from '@/lib/identity/session'

/**
 * Per-request admin check for the `app/admin/api/*` route handlers.
 * The segment layout gates the pages, but layouts do not run for route
 * handlers, and these routes mutate budgets, signups, and the catalog, so
 * every handler starts with:
 *
 *   const denied = await requireJobScriptsAdmin()
 *   if (denied) return denied
 *
 * The admin flag is the API's answer for this session; the API checks it
 * again on every admin route, so this only spares a doomed round trip.
 */
export async function requireJobScriptsAdmin(): Promise<NextResponse | null> {
  const session = await currentSession()
  if (session.kind === 'unavailable') {
    return NextResponse.json(
      { error: { code: session.code, message: session.message } },
      { status: 503 },
    )
  }
  if (session.kind === 'signed-out') {
    return NextResponse.json(
      { error: { code: 'UNAUTHENTICATED', message: 'sign in required' } },
      { status: 401 },
    )
  }
  if (!session.user.is_admin) {
    return NextResponse.json(
      { error: { code: 'FORBIDDEN', message: 'administrators only' } },
      { status: 403 },
    )
  }
  return null
}
