import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getAdminSpend } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { numberParam } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const days = numberParam(req.nextUrl.searchParams, 'days', 30, 1, 365)
  try {
    return NextResponse.json(await getAdminSpend(days))
  } catch (e) {
    return adminErrorResponse(e)
  }
}
