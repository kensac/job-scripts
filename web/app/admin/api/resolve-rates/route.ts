import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getResolveRates } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  // A layout does not guard a route handler, so the group check is repeated
  // per request here as it is on every other admin route.
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const raw = req.nextUrl.searchParams.get('user_id')
  const userId = raw && /^\d+$/.test(raw) ? Number(raw) : undefined
  try {
    return NextResponse.json(await getResolveRates(userId))
  } catch (e) {
    return adminErrorResponse(e)
  }
}
