import { NextResponse } from 'next/server'
import { adminErrorResponse, getMessageKinds } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json({ kinds: await getMessageKinds() })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
