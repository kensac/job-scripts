import { NextResponse } from 'next/server'
import { issueSubscriptionToken } from '@/lib/centrifugo/server'
import { subject, tokenHolder } from '@/lib/realtime/tokens'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/**
 * A subscription token for the caller's own task feed
 * (jobtracker:user.<id>). The id is the API's answer for this request's
 * session, so a person can only ever get a token for their own channel.
 */
export async function GET() {
  const holder = await tokenHolder()
  if ('refusal' in holder) return holder.refusal
  const channel = `jobtracker:user.${holder.user.id}`
  const token = await issueSubscriptionToken(subject(holder.user), channel)
  return NextResponse.json({ token, channel })
}
