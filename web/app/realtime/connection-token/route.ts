import { NextResponse } from 'next/server'
import { issueConnectionToken } from '@/lib/centrifugo/server'
import { subject, tokenHolder } from '@/lib/realtime/tokens'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/** A short-lived connection token for the signed-in person, minted on each
 *  connect and refresh (lib/centrifugo/client.ts). */
export async function GET() {
  const holder = await tokenHolder()
  if ('refusal' in holder) return holder.refusal
  const token = await issueConnectionToken(subject(holder.user))
  return NextResponse.json({ token })
}
