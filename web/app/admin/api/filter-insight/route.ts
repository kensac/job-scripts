import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getFilterInsights } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { numberParam } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const p = req.nextUrl.searchParams
  const days = numberParam(p, 'days', 30, 1, 365)
  // The sufficiency floor is the server's to set; forward it only when the
  // client deliberately overrides, so the API's default stays the default.
  const minDecisions = p.has('min_decisions')
    ? numberParam(p, 'min_decisions', 1, 1)
    : undefined
  try {
    return NextResponse.json(
      await getFilterInsights(days, {
        minDecisions,
        user: p.get('user') ?? undefined,
      }),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
