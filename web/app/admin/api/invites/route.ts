import { NextRequest, NextResponse } from 'next/server'
import {
  adminErrorResponse,
  createInvite,
  listInvites,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  return NextResponse.json(await listInvites())
}

export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  let body: unknown
  try {
    body = await req.json()
  } catch {
    return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 })
  }
  const email = String((body as { email?: unknown })?.email ?? '').trim()
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
    return NextResponse.json(
      { error: { code: 'BAD_EMAIL', message: 'a valid email is required' } },
      { status: 400 },
    )
  }
  try {
    return NextResponse.json(await createInvite(email))
  } catch (e) {
    return adminErrorResponse(e)
  }
}
