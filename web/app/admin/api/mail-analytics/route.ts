import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getMailAnalytics } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { numberParam } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  // 0 means the whole corpus and is the right default: this is an import
  // spanning 2018 to now, so a 30-day window describes the tail of an
  // eight-year backfill rather than the backfill.
  const days = numberParam(req.nextUrl.searchParams, 'days', 0, 0, 3650)
  try {
    return NextResponse.json(await getMailAnalytics(days))
  } catch (e) {
    return adminErrorResponse(e)
  }
}
