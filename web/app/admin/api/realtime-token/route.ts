import { NextResponse } from 'next/server'
import { issueSubscriptionToken } from '@/lib/centrifugo/server'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { subject, tokenHolder } from '@/lib/realtime/tokens'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/**
 * Subscription token for the admin task feed (jobtracker:tasks). The
 * channel carries every user's task events, so it is admin-only; the
 * jobtracker namespace requires subscription tokens, making this route the
 * authorisation gate.
 */
export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const holder = await tokenHolder()
  if ('refusal' in holder) return holder.refusal
  const channel = 'jobtracker:tasks'
  const token = await issueSubscriptionToken(subject(holder.user), channel)
  return NextResponse.json({ token, channel })
}
