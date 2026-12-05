import { NextResponse } from 'next/server'
import { adminErrorResponse, getReasonGroups } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/** The rejection-reason taxonomy with its labels: one definition, served. */
export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json({ groups: await getReasonGroups() })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
