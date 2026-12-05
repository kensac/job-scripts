import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getFailures } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { numberParam } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const sp = req.nextUrl.searchParams
    const hours = numberParam(sp, 'hours', 24, 1, 24 * 90)
    return NextResponse.json(
      await getFailures(
        hours,
        sp.get('worker') ?? undefined,
        sp.get('host') ?? undefined,
      ),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
