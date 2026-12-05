import 'server-only'
import { NextResponse } from 'next/server'
import { currentSession, type SessionUser } from '@/lib/identity/session'

/**
 * The realtime feed (Centrifugo) is optional: with no signing secret the
 * token routes say so and the pages run without live updates.
 */
export function realtimeConfigured(): boolean {
  return Boolean(process.env.CENTRIFUGO_TOKEN_HMAC_SECRET)
}

/** The signed-in person a token is for, or the answer that refuses one. */
export async function tokenHolder(): Promise<
  { user: SessionUser } | { refusal: NextResponse }
> {
  if (!realtimeConfigured()) {
    return {
      refusal: NextResponse.json(
        {
          error: {
            code: 'REALTIME_UNCONFIGURED',
            message: 'live updates are not configured on this instance',
          },
        },
        { status: 503 },
      ),
    }
  }
  const session = await currentSession()
  if (session.kind !== 'signed-in') {
    return {
      refusal: NextResponse.json(
        {
          error:
            session.kind === 'signed-out'
              ? { code: 'UNAUTHENTICATED', message: 'sign in required' }
              : { code: session.code, message: session.message },
        },
        { status: session.kind === 'signed-out' ? 401 : 503 },
      ),
    }
  }
  return { user: session.user }
}

/** The subject every token names: the API's user id, so the connection and
 *  its subscriptions agree. */
export function subject(user: SessionUser): string {
  return String(user.id)
}
